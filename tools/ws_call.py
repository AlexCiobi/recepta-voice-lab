"""A Vapi WebSocket call to the live DentPlus assistant, with a scripted Romanian caller.

Measures, per turn, the time from the caller's last spoken sample to the
receptionist's first audible sample, as heard on our end of the socket.
Saves the whole conversation as a stereo WAV (left = caller, right = receptionist).
"""
import array, asyncio, json, math, os, subprocess, sys, time, wave

import ssl

import certifi
import websockets

sys.path.insert(0, os.path.dirname(__file__))
from probe import post, url as hook_url  # noqa: E402
from vapi_calls import key  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
RATE, FRAME = 16000, 320  # 20 ms of 16-bit mono
FRAME_BYTES = FRAME * 2
SILENT_RMS = 300


def rms(b: bytes) -> float:
    a = array.array("h", b[: len(b) - len(b) % 2])
    return math.sqrt(sum(x * x for x in a) / len(a)) if a else 0.0


def speech_end(raw: bytes) -> int:
    """Byte offset just after the last audible frame."""
    last = 0
    for off in range(0, len(raw), FRAME_BYTES):
        if rms(raw[off:off + FRAME_BYTES]) > SILENT_RMS:
            last = off + FRAME_BYTES
    return last


async def main(call_id: str, voice_override: dict | None = None, picks: list[int] | None = None) -> None:
    body = {"message": {"type": "assistant-request", "call": {"id": call_id, "phoneNumber": {"number": "+12192857454"}}}}
    assistant = json.loads(post(hook_url, body))["assistant"]
    if os.environ.get("FIRST"):
        assistant["firstMessage"] = os.environ["FIRST"]
    if voice_override:
        v = {k: assistant["voice"][k] for k in ("provider", "voiceId", "chunkPlan")}
        v.update(voice_override)
        assistant["voice"] = v
    req = {"assistant": assistant, "transport": {"provider": "vapi.websocket",
           "audioFormat": {"format": "pcm_s16le", "container": "raw", "sampleRate": RATE}}}
    out = subprocess.run(["curl", "-s", "-X", "POST", "https://api.vapi.ai/call", "-H", "Authorization: Bearer " + key,
                          "-H", "content-type: application/json", "-d", json.dumps(req)], capture_output=True, text=True).stdout
    call = json.loads(out)
    ws_url = (call.get("transport") or {}).get("websocketCallUrl")
    print("call", call.get("id"), "ws", bool(ws_url), call.get("message") or "")
    if not ws_url:
        print(out[:800])
        return

    utterances = []
    for i in (picks or range(1, 6)):
        raw = open(os.path.join(HERE, "wscall", f"u{i}.raw"), "rb").read()
        utterances.append(raw[: speech_end(raw)])

    t0 = time.monotonic()
    sent_track = bytearray()        # what the caller said, on the call's clock
    bot_chunks: list[tuple[float, bytes]] = []
    bot_cursor = 0.0                # when the receptionist's received audio would finish playing
    last_loud = 0.0                 # playback time of the last audible receptionist frame
    first_loud_after: dict[int, float] = {}
    outgoing: asyncio.Queue = asyncio.Queue()
    events = []

    async with websockets.connect(ws_url, max_size=None, ssl=ssl.create_default_context(cafile=certifi.where())) as ws:

        async def sender():
            nxt = time.monotonic()
            while True:
                try:
                    frame = outgoing.get_nowait()
                except asyncio.QueueEmpty:
                    frame = b"\x00" * FRAME_BYTES
                await ws.send(frame)
                sent_track.extend(frame)
                nxt += FRAME / RATE
                await asyncio.sleep(max(0, nxt - time.monotonic()))

        async def receiver():
            nonlocal bot_cursor, last_loud
            async for msg in ws:
                now = time.monotonic() - t0
                if isinstance(msg, bytes):
                    start = max(bot_cursor, now)
                    bot_chunks.append((start, msg))
                    for off in range(0, len(msg), FRAME_BYTES):
                        at = start + off / 2 / RATE
                        if rms(msg[off:off + FRAME_BYTES]) > SILENT_RMS:
                            last_loud = at
                            for turn, t_end in list(pending.items()):
                                if at > t_end and turn not in first_loud_after:
                                    first_loud_after[turn] = at
                    bot_cursor = start + len(msg) / 2 / RATE
                else:
                    try:
                        events.append((now, json.loads(msg).get("type")))
                    except ValueError:
                        pass

        pending: dict[int, float] = {}
        tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]

        async def bot_done(quiet: float = 1.6, timeout: float = 25.0):
            """Wait until the receptionist has spoken and then been quiet for `quiet` s."""
            start = time.monotonic() - t0
            while time.monotonic() - t0 - start < timeout:
                now = time.monotonic() - t0
                if last_loud > start and now - last_loud > quiet:
                    return
                await asyncio.sleep(0.05)

        await bot_done(quiet=1.6, timeout=30)  # the legal line and the greeting
        for i, utt in enumerate(utterances, 1):
            for off in range(0, len(utt), FRAME_BYTES):
                outgoing.put_nowait(utt[off:off + FRAME_BYTES].ljust(FRAME_BYTES, b"\x00"))
            while not outgoing.empty():
                await asyncio.sleep(0.01)
            pending[i] = time.monotonic() - t0  # the caller's last audible sample just left
            await bot_done(quiet=float(os.environ.get('QUIET', '2.2')) if i < len(utterances) else 1.0, timeout=25)
        await asyncio.sleep(float(os.environ.get('TAIL', '3')))
        for t in tasks:
            t.cancel()

    print("\nturn  caller stopped  first sound   gap")
    for i in sorted(pending):
        fs = first_loud_after.get(i)
        print(f"  {i}    {pending[i]:7.2f}s     {fs if fs else float('nan'):7.2f}s   {((fs - pending[i]) if fs else float('nan')):5.2f}s")

    # Stereo WAV: caller left, receptionist right, on one clock.
    total = int(max(len(sent_track) / 2, (bot_cursor + 1) * RATE))
    left = array.array("h", bytes(sent_track)) ; left.extend([0] * (total - len(left)))
    right = array.array("h", [0] * total)
    for start, chunk in bot_chunks:
        a = array.array("h", chunk[: len(chunk) - len(chunk) % 2])
        s = int(start * RATE)
        for j, x in enumerate(a):
            if s + j < total:
                right[s + j] = x
    inter = array.array("h", [0] * (2 * total))
    inter[0::2], inter[1::2] = left[:total], right[:total]
    path = os.path.join(HERE, f"{call_id}.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(inter.tobytes())
    print("audio:", path)
    print("vapi call id:", call.get("id"))


if __name__ == "__main__":
    override = json.loads(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] != "-" else None
    picks = [int(x) for x in sys.argv[3].split(",")] if len(sys.argv) > 3 else None
    asyncio.run(main(sys.argv[1], override, picks))
