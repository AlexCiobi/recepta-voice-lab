"""Speech segments of a ws_call stereo WAV: left = caller, right = receptionist, on one clock."""
import array, math, sys, wave
w = wave.open(sys.argv[1]); n = w.getnframes(); data = array.array("h", w.readframes(n))
L, R = data[0::2], data[1::2]
FR = 320  # 20 ms
def segs(ch, gap=0.35):
    out, start, last = [], None, None
    for i in range(0, len(ch), FR):
        f = ch[i:i + FR]
        loud = f and math.sqrt(sum(x * x for x in f) / len(f)) > 300
        t = i / 16000
        if loud:
            if start is None: start = t
            last = t + 0.02
        elif start is not None and t - last > gap:
            out.append((start, last)); start = None
    if start is not None: out.append((start, last))
    return out
ev = [(s, e, "CALLER") for s, e in segs(L)] + [(s, e, "RECEPT") for s, e in segs(R)]
for s, e, who in sorted(ev):
    print(f"{s:7.2f}-{e:7.2f} {who}")
