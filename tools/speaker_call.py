"""Measure a phone agent from a call on speakerphone next to the Mac.

The Mac microphone hears both sides. The Mac speaks the questions itself
(macOS voice Ioana), so it knows exactly when each one ends; the next sound
the microphone hears is the agent. Usage: python3 speaker_call.py <label>
"""
import array, math, os, subprocess, sys, time, wave

LABEL = sys.argv[1]
HERE = os.path.dirname(os.path.abspath(__file__))
RATE, FRAME = 16000, 320            # 20 ms frames
QUESTIONS = [
    "Bună ziua. Care e programul dumneavoastră?",
    "Și ce prețuri aveți?",
    "Aveți loc liber mâine după-amiază?",
    "Mulțumesc, mă mai gândesc și revin. La revedere.",
]
DRY = os.environ.get("DRY") == "1"   # no call: just play and detect our own questions

def rms(buf):
    a = array.array("h", buf)
    return math.sqrt(sum(x * x for x in a) / len(a)) if a else 0.0

def speech_span(raw):
    """Start and end (s) of the audible part of a rendered question."""
    loud = [i for i in range(0, len(raw) // 2 - FRAME, FRAME) if rms(raw[2 * i:2 * (i + FRAME)]) > 300]
    return (loud[0] / RATE, (loud[-1] + FRAME) / RATE) if loud else (0.0, len(raw) / 2 / RATE)

# Render the questions once.
qs = []
for i, text in enumerate(QUESTIONS):
    aiff, raw = f"{HERE}/q{i}.aiff", f"{HERE}/q{i}.raw"
    if not os.path.exists(raw):
        subprocess.run(["say", "-v", "Ioana", "-o", aiff, text], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", aiff, "-ac", "1", "-ar", str(RATE), "-f", "s16le", raw], check=True)
    data = open(raw, "rb").read()
    s, e = speech_span(data)
    qs.append((text, aiff, s, e))

# The MacBook microphone, by name, so a phone microphone over Continuity is never picked.
devs = subprocess.run(["ffmpeg", "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
                      capture_output=True, text=True).stderr
mic = next(l.split("]")[-1].strip() for l in devs.splitlines() if "MacBook" in l and "Microphone" in l)
rec_path = f"{HERE}/{LABEL}.raw"
open(rec_path, "wb").close()
ff = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "avfoundation", "-i", f":{mic}", "-ac", "1", "-ar", str(RATE),
                       "-f", "s16le", "-flush_packets", "1", rec_path], stdin=subprocess.DEVNULL)
levels = []                          # one RMS per 20 ms frame, on the recording's clock
fh = open(rec_path, "rb"); pending = b""

def pump():
    global pending
    pending += fh.read()
    while len(pending) >= 2 * FRAME:
        levels.append(rms(pending[:2 * FRAME])); pending = pending[2 * FRAME:]

def now():
    return len(levels) * FRAME / RATE

def wait(sec):
    end = time.monotonic() + sec
    while time.monotonic() < end:
        pump(); time.sleep(0.02)

def say(msg):
    print(f"[{now():7.2f}] {msg}", flush=True)

wait(1.5)
live = sorted(v for v in levels if v > 0)
quiet_floor = live[len(live) // 10] if live else 20
LOUD = max(quiet_floor * 5.6, 120)   # ~15 dB above the room
say(f"microfon: {mic}; liniște {quiet_floor:.0f}, prag {LOUD:.0f}")

def loud_at(i):
    return levels[i] > LOUD and (i + 1 < len(levels) and levels[i + 1] > LOUD)

def wait_greeting(timeout=600):
    """A run of speech of 1.5 s or more (a ring tone is 1 s on, 4 s off), then 1.5 s of quiet."""
    start = time.monotonic(); run_start = last_loud = None
    while time.monotonic() - start < timeout:
        pump()
        for i in range(max(0, len(levels) - 60), len(levels) - 1):
            pass
        n = len(levels) - 2
        if n > 0 and loud_at(n):
            t = n * FRAME / RATE
            if last_loud is None or t - last_loud > 0.6:
                run_start = t
            last_loud = t
        if run_start is not None and last_loud - run_start >= 1.5 and now() - last_loud >= 2.0:
            return run_start, last_loud
        time.sleep(0.02)
    return None

def play(q):
    """Play one question; return when its last audible sample left the speaker, on the recording clock."""
    text, aiff, s, e = q
    mark = len(levels)
    p = subprocess.Popen(["afplay", aiff])
    onset = None
    while p.poll() is None or onset is None:
        pump()
        if onset is None:
            for i in range(mark, len(levels) - 1):
                if loud_at(i):
                    onset = i * FRAME / RATE; break
        if p.poll() is not None and onset is None:
            wait(0.3)
            if onset is None:
                onset = mark * FRAME / RATE + s; break
        time.sleep(0.01)
    wait(0.45)
    # The last sound the room actually heard, not the file's: quiet final
    # syllables never reach the phone either.
    lo, hi = int(onset * RATE / FRAME), int((onset - s + e + 0.4) * RATE / FRAME)
    heard = [i for i in range(lo, min(hi, len(levels) - 1)) if levels[i] > LOUD]
    return (heard[-1] + 1) * FRAME / RATE if heard else onset - s + e

def answer_after(t_end, quiet=2.5, timeout=15):
    """First sound after our question, and when they then stayed quiet for `quiet` s."""
    first = last = None; start = time.monotonic()
    while time.monotonic() - start < timeout + quiet:
        pump()
        i0 = int((t_end + 0.06) * RATE / FRAME)
        for i in range(i0, len(levels) - 1):
            if levels[i] > LOUD and (first is not None or all(v > LOUD for v in levels[i:i + 3]) and i + 3 <= len(levels)):
                t = i * FRAME / RATE
                if first is None: first = t
                last = t
        if first is not None and now() - last >= quiet:
            break
        if first is None and time.monotonic() - start > timeout:
            break
        time.sleep(0.05)
    return first, last

rows = []
try:
    if DRY:
        for q in qs[:2]:
            end = play(q); say(f"întrebarea s-a terminat la {end:.2f}s"); wait(1.0)
        loud = [i * FRAME / RATE for i in range(len(levels) - 1) if loud_at(i)]
        say(f"sunet detectat între {loud[0]:.2f}s și {loud[-1]:.2f}s" if loud else "nimic detectat")
    else:
        say("aștept salutul lor (sună acum și pune pe difuzor)")
        g = wait_greeting()
        if g is None:
            say("n-am auzit niciun salut în 10 minute; opresc"); raise SystemExit
        say(f"salut: {g[0]:.2f}s - {g[1]:.2f}s")
        for k, q in enumerate(qs):
            end = play(q)
            say(f"întrebarea {k + 1} gata la {end:.2f}s: {q[0]}")
            first, last = answer_after(end, quiet=2.5 if k < len(qs) - 1 else 1.5)
            if first is None:
                say("  fără răspuns"); rows.append((q[0], end, None, None))
            else:
                # Their reply in pieces: a short "O clipă" and a pause before the answer show up here.
                runs, cur = [], None
                for i in range(int(first * RATE / FRAME), int(last * RATE / FRAME) + 1):
                    if levels[i] > LOUD:
                        t = i * FRAME / RATE
                        if cur and t - cur[1] <= 0.5: cur[1] = t + 0.02
                        else: cur = [t, t + 0.02]; runs.append(cur)
                pieces = ", ".join(f"{a - end:.2f}-{b - end:.2f}" for a, b in runs)
                say(f"  primul sunet {first:.2f}s, pauză {1000 * (first - end):.0f} ms, vorbesc până la {last:.2f}s; bucăți (s după întrebare): {pieces}")
                rows.append((q[0], end, first, last))
finally:
    wait(0.3); ff.terminate(); ff.wait()
    data = open(rec_path, "rb").read()
    with wave.open(f"{HERE}/{LABEL}.wav", "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(data)
    if rows:
        print("\nREZULTAT", LABEL)
        for text, end, first, last in rows:
            print(f"  {('—' if first is None else f'{1000 * (first - end):5.0f} ms')}  {text}")
    print("înregistrare:", f"{HERE}/{LABEL}.wav", flush=True)
