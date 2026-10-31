"""A scripted caller on our own voice line, through LiveKit, without a phone.

Joins a fresh LiveKit room as the caller, dispatches the receptionist agent
into it (the agent must be running: `.venv-phone/bin/python -m
app.channels.phone.agent dev` in ~/recepta/api), waits for the greeting, then
says the same four questions as speaker_call.py (questions/u40–u43.raw, Mac
voice Ioana) at real-time pace. For each: the time from the caller's last
audible sample leaving us to the receptionist's first audible sample
reaching us. The phone network is not in this path; LiveKit's is.

    cd ~/recepta/api && .venv-phone/bin/python ../voice-lab/tools/lk_sim.py <label> [+1number]

Saves runs/<label>.wav (left = caller, right = receptionist).
"""
from __future__ import annotations

import array
import asyncio
import json
import math
import os
import sys
import time
import wave

sys.path.insert(0, os.path.expanduser("~/recepta/api"))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.expanduser("~/recepta/api/.env"))

import certifi  # noqa: E402

os.environ.setdefault("SSL_CERT_FILE", certifi.where())

from livekit import api, rtc  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
RATE, FRAME = 16000, 160  # 10 ms
FRAME_BYTES = FRAME * 2
LOUD = 300
QUESTIONS = ["u40", "u41", "u42", "u43"]
TEXTS = [
    "Bună ziua. Care e programul dumneavoastră?",
    "Și ce prețuri aveți?",
    "Aveți loc liber mâine după-amiază?",
    "Mulțumesc, mă mai gândesc și revin. La revedere.",
]
# SIM_QUESTIONS=b50,b51,b52,b53 SIM_TEXTS="…|…": another scripted caller (a booking with a name).
if os.environ.get("SIM_QUESTIONS"):
    QUESTIONS = os.environ["SIM_QUESTIONS"].split(",")
    TEXTS = os.environ.get("SIM_TEXTS", "").split("|") if os.environ.get("SIM_TEXTS") else QUESTIONS


def rms(b: bytes | memoryview) -> float:
    a = array.array("h", bytes(b)[: len(b) - len(b) % 2])
    return math.sqrt(sum(x * x for x in a) / len(a)) if a else 0.0


def trimmed(raw: bytes) -> bytes:
    """The question up to its last audible frame."""
    last = 0
    for off in range(0, len(raw), FRAME_BYTES):
        if rms(raw[off:off + FRAME_BYTES]) > LOUD:
            last = off + FRAME_BYTES
    return raw[:last]


async def own_number() -> str:
    import asyncpg
    from app.config import settings

    c = await asyncpg.connect(settings.database_url, statement_cache_size=0)
    try:
        return await c.fetchval("select own_voice_number from businesses where slug = 'dentplus'")
    finally:
        await c.close()


async def main(label: str, number: str | None) -> None:
    url, key, secret = os.environ["LIVEKIT_URL"], os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"]
    number = number or await own_number()
    if not number:
        raise SystemExit("no own_voice_number on DentPlus; run scripts/phone_line.py first or pass the number")
    room_name = f"sim-{label}-{int(time.time())}"
    token = (
        api.AccessToken(key, secret)
        .with_identity("sim-caller")
        .with_grants(api.VideoGrants(room_join=True, room=room_name, room_create=True))
        .to_jwt()
    )
    utterances = [trimmed(open(os.path.join(HERE, "questions", f"{q}.raw"), "rb").read()) for q in QUESTIONS]

    t0 = time.monotonic()
    caller_track = bytearray()          # what we sent, on our clock (filled with silence between)
    bot: list[tuple[float, bytes]] = []  # (arrival time, pcm)
    last_loud = 0.0
    first_after: dict[int, float] = {}
    sent_end: dict[int, float] = {}

    room = rtc.Room()

    async def read(track: rtc.Track) -> None:
        nonlocal last_loud
        stream = rtc.AudioStream(track, sample_rate=RATE, num_channels=1)
        async for ev in stream:
            now = time.monotonic() - t0
            pcm = bytes(ev.frame.data)
            bot.append((now, pcm))
            if rms(pcm) > LOUD:
                last_loud = now
                for i, end in sent_end.items():
                    if i not in first_after and now > end:
                        first_after[i] = now

    @room.on("track_subscribed")
    def _on_track(track: rtc.Track, pub, participant) -> None:
        if track.kind == rtc.TrackKind.KIND_AUDIO:
            asyncio.ensure_future(read(track))

    await room.connect(url, token)
    source = rtc.AudioSource(RATE, 1)
    track = rtc.LocalAudioTrack.create_audio_track("caller", source)
    await room.local_participant.publish_track(track, rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))

    lk = api.LiveKitAPI(url, key, secret)
    await lk.agent_dispatch.create_dispatch(
        api.CreateAgentDispatchRequest(agent_name="receptio", room=room_name, metadata=json.dumps({"number": number}))
    )
    print("room", room_name, "number", number)

    silence = b"\x00" * FRAME_BYTES
    outgoing: asyncio.Queue[bytes] = asyncio.Queue()

    # NOISE_BED=<raw> NOISE_GAIN=0.2: that sound looped under everything, the
    # whole call (a room with people talking, as at his 23 Oct demo).
    bed, bed_at = None, 0
    if os.environ.get("NOISE_BED"):
        g = float(os.environ.get("NOISE_GAIN", "0.2"))
        bed = array.array("h", [int(x * g) for x in array.array("h", open(os.environ["NOISE_BED"], "rb").read())])

    async def sender() -> None:
        nonlocal bed_at
        nxt = time.monotonic()
        while True:
            try:
                chunk = outgoing.get_nowait()
            except asyncio.QueueEmpty:
                chunk = silence
            if bed is not None:
                pcm = array.array("h", chunk)
                for k in range(len(pcm)):
                    pcm[k] = max(-32768, min(32767, pcm[k] + bed[(bed_at + k) % len(bed)]))
                bed_at = (bed_at + len(pcm)) % len(bed)
                chunk = pcm.tobytes()
            await source.capture_frame(rtc.AudioFrame(chunk, RATE, 1, FRAME))
            caller_track.extend(chunk)
            nxt += FRAME / RATE
            await asyncio.sleep(max(0.0, nxt - time.monotonic()))

    send_task = asyncio.create_task(sender())

    async def quiet_after_speech(quiet: float, timeout: float) -> None:
        start = time.monotonic() - t0
        while time.monotonic() - t0 - start < timeout:
            now = time.monotonic() - t0
            if last_loud > start and now - last_loud > quiet:
                return
            await asyncio.sleep(0.05)

    await quiet_after_speech(1.6, 30)  # announcement + greeting
    greeting_at = next((t for t, p in bot if rms(p) > LOUD), None)
    print(f"greeting: first sound {greeting_at:.2f}s after we joined" if greeting_at else "no greeting heard")

    for i, utt in enumerate(utterances):
        if room.connection_state != rtc.ConnectionState.CONN_CONNECTED or send_task.done():
            print("room closed or sender died:", send_task.exception() if send_task.done() else room.connection_state, flush=True)
            break
        print(f"[{time.monotonic() - t0:6.2f}] question {i + 1}: {TEXTS[i]}", flush=True)
        for off in range(0, len(utt), FRAME_BYTES):
            outgoing.put_nowait(utt[off:off + FRAME_BYTES].ljust(FRAME_BYTES, b"\x00"))
        while not outgoing.empty():
            await asyncio.sleep(0.005)
        sent_end[i] = time.monotonic() - t0
        print(f"[{sent_end[i]:6.2f}]   sent", flush=True)
        if os.environ.get("COUGH") and i == 1:
            # Two cough-like bursts while she answers: noise, no words.
            import random
            while i not in first_after:
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.8)
            for burst in range(2):
                for _ in range(int(0.35 * RATE / FRAME)):
                    frame = array.array("h", [int(random.gauss(0, 5000)) for _ in range(FRAME)]).tobytes()
                    outgoing.put_nowait(frame)
                await asyncio.sleep(0.9)
            print(f"[{time.monotonic() - t0:6.2f}]   coughed twice while she spoke", flush=True)
        if os.environ.get("STOP_RAW") and i == 1:
            while i not in first_after:
                await asyncio.sleep(0.02)
            await asyncio.sleep(1.0)
            stop = open(os.environ["STOP_RAW"], "rb").read()
            for off in range(0, len(stop), FRAME_BYTES):
                outgoing.put_nowait(stop[off:off + FRAME_BYTES].ljust(FRAME_BYTES, b"\0"))
            print(f"[{time.monotonic() - t0:6.2f}]   said 'Stați puțin, vă rog' while she spoke", flush=True)
        if os.environ.get("BG_RAW") and i == 1:
            # Someone near the caller talking, quieter than the caller: once
            # while she answers, once while the line is quiet.
            gain = float(os.environ.get("BG_GAIN", "0.25"))
            bg = array.array("h", open(os.environ["BG_RAW"], "rb").read())
            bg = array.array("h", [max(-32768, min(32767, int(x * gain))) for x in bg]).tobytes()
            while i not in first_after:
                await asyncio.sleep(0.02)
            await asyncio.sleep(1.0)
            for off in range(0, len(bg), FRAME_BYTES):
                outgoing.put_nowait(bg[off:off + FRAME_BYTES].ljust(FRAME_BYTES, b"\0"))
            print(f"[{time.monotonic() - t0:6.2f}]   background voice while she spoke (gain {gain})", flush=True)
        await quiet_after_speech(float(os.environ.get("QUIET", "2.2")) if i < len(utterances) - 1 else 1.2, 20)
        if os.environ.get("BG_RAW") and i == 1:
            for off in range(0, len(bg), FRAME_BYTES):
                outgoing.put_nowait(bg[off:off + FRAME_BYTES].ljust(FRAME_BYTES, b"\0"))
            while not outgoing.empty():
                await asyncio.sleep(0.005)
            print(f"[{time.monotonic() - t0:6.2f}]   background voice on a quiet line", flush=True)
            await asyncio.sleep(4.0)
        fs = first_after.get(i)
        print(f"[{time.monotonic() - t0:6.2f}]   answer started {('%.2fs after' % (fs - sent_end[i])) if fs else 'NEVER'}", flush=True)
    await asyncio.sleep(2.0)
    send_task.cancel()

    print(f"\nREZULTAT {label} (fără rețeaua de telefon)")
    for i, text in enumerate(TEXTS):
        fs = first_after.get(i)
        gap = f"{1000 * (fs - sent_end[i]):5.0f} ms" if fs and i in sent_end else "    —   "
        print(f"  {gap}  {text}")

    total = int(max(len(caller_track) / 2, (bot[-1][0] + 1) * RATE if bot else 0))
    left = array.array("h", bytes(caller_track)); left.extend([0] * (total - len(left)))
    right = array.array("h", [0] * total)
    for at, pcm in bot:
        a = array.array("h", pcm[: len(pcm) - len(pcm) % 2])
        s = int(at * RATE)
        for j, x in enumerate(a):
            if s + j < total:
                right[s + j] = x
    inter = array.array("h", [0] * (2 * total))
    inter[0::2], inter[1::2] = left[:total], right[:total]
    os.makedirs(os.path.join(HERE, "..", "runs"), exist_ok=True)
    path = os.path.abspath(os.path.join(HERE, "..", "runs", f"{label}.wav"))
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(inter.tobytes())
    print("audio:", path)
    await room.disconnect()
    try:
        await lk.room.delete_room(api.DeleteRoomRequest(room=room_name))
    except Exception:
        pass
    await lk.aclose()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None))
