import json,re,subprocess,sys
raw=open('/Users/ciobanualexandru/.claude.json').read()
d=json.loads(raw)
key=None
def walk(o):
    global key
    if isinstance(o,dict):
        for k,v in o.items():
            if k=='vapi' and isinstance(v,dict):
                m=re.search(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',json.dumps(v))
                if m: key=m.group(0)
            walk(v)
    elif isinstance(o,list):
        for v in o: walk(v)
walk(d)
def get(path):
    out=subprocess.run(["curl","-s","-H","Authorization: Bearer "+key,"https://api.vapi.ai"+path],capture_output=True,text=True).stdout
    return json.loads(out)
if __name__=="__main__":
    calls=get("/call?limit="+(sys.argv[1] if len(sys.argv)>1 else "3"))
    for c in calls:
        pm=(c.get('artifact') or {}).get('performanceMetrics') or {}
        print(c['id'][:8],c.get('createdAt'),c.get('endedReason'))
        for k in ('modelLatencyAverage','voiceLatencyAverage','transcriberLatencyAverage','endpointingLatencyAverage','turnLatencyAverage'):
            print("  ",k,pm.get(k))
        for t in (pm.get('turnLatencies') or [])[:12]:
            print("   turn",t)
        msgs=(c.get('artifact') or {}).get('messages') or []
        prev=None
        for m in msgs:
            if m.get('role') in('user','bot'):
                if m['role']=='bot' and prev and prev.get('role')=='user':
                    print("   gap %.2fs | user: %s | bot: %s"%((m['time']-prev['endTime'])/1000, prev.get('message','')[:50], m.get('message','')[:60]))
                prev=m
