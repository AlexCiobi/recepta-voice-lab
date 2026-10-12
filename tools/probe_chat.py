"""Talk to the live custom-LLM endpoint the way Vapi does, turn by turn, with timings."""
import json, subprocess, sys, time
from probe import post, url as hook_url
CALL = sys.argv[1]
TURNS = sys.argv[2:]
body = {"message": {"type": "assistant-request", "call": {"id": CALL, "phoneNumber": {"number": "+12192857454"}, "customer": {"number": "+40700000099"}}}}
a = json.loads(post(hook_url, body))["assistant"]
llm = a["model"]["url"] + "/chat/completions"
msgs = [{"role": "system", "content": "x"}, {"role": "assistant", "content": a["firstMessage"]}]
time.sleep(4)  # the greeting takes a few seconds to say; the warm-up runs meanwhile
for turn in TURNS:
    time.sleep(float(__import__("os").environ.get("PAUSE", "0")))
    msgs.append({"role": "user", "content": turn})
    req = {"model": "recepta-voice", "messages": msgs, "call": {"id": CALL, "customer": {"number": "+40700000099"}}, "stream": True}
    t0 = time.perf_counter()
    p = subprocess.Popen(["curl", "-sN", "-X", "POST", llm, "-H", "content-type: application/json", "-d", json.dumps(req)], stdout=subprocess.PIPE, text=True)
    said, first, first_real = "", None, None
    for line in p.stdout:
        if not line.startswith("data: ") or line.strip() == "data: [DONE]":
            continue
        d = json.loads(line[6:])["choices"][0]["delta"].get("content") or ""
        if d.strip():
            now = time.perf_counter() - t0
            first = first or now
            if "<flush />" not in d and first_real is None and (said and "<flush />" in said or not said):
                first_real = now
            said += d
    clean = said.replace("<flush />", "|").strip()
    print(f"\nCLIENT: {turn}\n  [primul sunet {first:.2f}s, răspunsul {first_real or 0:.2f}s, gata {time.perf_counter()-t0:.2f}s]\n  RECEPȚIA: {clean}")
    msgs.append({"role": "assistant", "content": said.replace("<flush />", "").strip()})
