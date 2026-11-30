import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8080"


def api(path, method="GET"):
    req = urllib.request.Request(BASE + path, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"{}")


jobs = api("/api/jobs?limit=5")["jobs"]
print("jobs:", [(j["job_id"], j["state"]) for j in jobs])
for j in jobs:
    if j["state"] in ("queued", "running", "starting"):
        print("cancelling", j["job_id"], api(f"/api/jobs/{j['job_id']}/cancel", "POST"))
