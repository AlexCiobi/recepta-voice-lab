"""Loud runs (gaps under 0.15 s merged) around each question end, from a speaker_call recording."""
import array, math, sys, wave
w = wave.open(sys.argv[1]); a = array.array('h', w.readframes(w.getnframes())); F = 320; TH = float(sys.argv[2])
lv = [math.sqrt(sum(x * x for x in a[i:i + F]) / F) for i in range(0, len(a) - F, F)]
for spec in sys.argv[3:]:
    end, first = map(float, spec.split(":"))
    runs, cur = [], None
    for i in range(int((end - 2.0) / 0.02), int((first + 0.6) / 0.02)):
        if lv[i] > TH:
            t = i * 0.02
            if cur and t - cur[1] <= 0.15: cur[1] = t + 0.02
            else: cur = [t, t + 0.02]; runs.append(cur)
    print(f"end {end:.2f} first {first:.2f}: " + "  ".join(f"[{r[0]:.2f}-{r[1]:.2f}]" for r in runs))
