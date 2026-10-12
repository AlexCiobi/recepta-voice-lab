"""Ask the live server for the call's assistant, as Vapi does. Never prints the secret."""
import json, subprocess, sys
from vapi_calls import get
num = next(p for p in get("/phone-number") if p["number"] == "+12192857454")
server = num.get("server") or {}
secret = (server.get("headers") or {}).get("x-vapi-secret")
url = server.get("url") or num.get("serverUrl")
def post(path_url, body):
    out = subprocess.run(["curl", "-s", "-X", "POST", path_url, "-H", "content-type: application/json",
                          "-H", "x-vapi-secret: " + secret, "-d", json.dumps(body)], capture_output=True, text=True).stdout
    return out
if __name__ == "__main__":
    body = {"message": {"type": "assistant-request", "call": {"id": "probe-" + sys.argv[1] if len(sys.argv) > 1 else "probe",
            "phoneNumber": {"number": "+12192857454"}, "customer": {"number": "+40700000099"}}}}
    a = json.loads(post(url, body))["assistant"]
    v = a["voice"]
    print(json.dumps({"name": a["name"], "first": a["firstMessage"][:90], "voice": {k: v.get(k) for k in ("voiceId", "model", "language", "stability")},
                      "fallback": [(f["model"], bool(f.get("chunkPlan"))) for f in v["fallbackPlan"]["voices"]] if v.get("fallbackPlan") else None,
                      "wait": a["startSpeakingPlan"], "llm": a["model"]["url"][:60] + "..."}, ensure_ascii=False, indent=1))
