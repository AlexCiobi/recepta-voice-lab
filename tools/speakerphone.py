"""Make a question sound like a caller on speakerphone, a metre from the phone.

23 Oct: his demo call was on speaker with people around; she heard nothing
for 18 s. Far voice = quieter, much more room echo, phone band only.
Writes questions/ff<NN>.raw next to questions/u<NN>.raw.
"""
import sys
import numpy as np

RATE = 16000
rng = np.random.default_rng(7)


def far(x: np.ndarray, level: float, direct: float) -> np.ndarray:
    t = np.arange(int(0.6 * RATE)) / RATE
    ir = rng.standard_normal(len(t)) * np.exp(-6.9 * t / 0.6) * 0.08
    ir[0] = direct
    y = np.convolve(x, ir)[: len(x) + len(t)]
    # Phone band: 300-3400 Hz.
    f = np.fft.rfft(y)
    hz = np.fft.rfftfreq(len(y), 1 / RATE)
    f[(hz < 300) | (hz > 3400)] = 0
    y = np.fft.irfft(f, len(y))
    return y / (np.abs(y).max() + 1e-9) * level * np.abs(x).max()


level, direct = float(sys.argv[1]), float(sys.argv[2])
for q in sys.argv[3:]:
    x = np.frombuffer(open(f"questions/{q}.raw", "rb").read(), dtype=np.int16).astype(np.float64)
    y = far(x, level, direct)
    open(f"questions/ff{q[1:]}.raw", "wb").write(np.clip(y, -32768, 32767).astype(np.int16).tobytes())
    print(q, "->", f"ff{q[1:]}", f"rms {np.sqrt((x**2).mean()):.0f} -> {np.sqrt((y**2).mean()):.0f}")
