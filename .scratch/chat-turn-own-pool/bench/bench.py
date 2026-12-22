# ruff: noqa
import sys, time, threading, json, httpx, pathlib, statistics as st
import os

TPL = os.environ.get("TPL", "3bus")
port, D, N = int(sys.argv[1]), pathlib.Path(sys.argv[2]), int(sys.argv[3])


def cl():
    c = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=120, trust_env=False)
    return c


pw = (D / "app/dev-admin-password").read_text().strip()
c = cl()
c.post(
    "/api/auth/login", json={"email": "admin@example.com", "password": pw}
).raise_for_status()


def sub():
    d = cl()
    d.cookies = httpx.Cookies(c.cookies)
    d.headers["X-CSRF-Token"] = c.cookies.get("pypsa_gui_csrf") or ""
    return d


c = sub()
r = c.put(
    "/api/chat/settings/llm/profiles/stub-openai",
    json={
        "label": "Stub",
        "preset": "custom",
        "wire": "openai",
        "base_url": f"http://127.0.0.1:{os.environ.get('STUB_PORT', 11999)}/v1",
        "model": "stub-model",
        "tools": True,
        "vision": False,
        "auth": "none",
        "fallback_model": None,
        "max_output_tokens": None,
    },
)
print("profile", r.status_code, r.text[:150])
names = [
    p["name"]
    for p in (lambda d: d if isinstance(d, list) else d["projects"])(
        c.get("/api/projects/").json()
    )
]
if "bench" not in names:
    r = c.post("/api/projects/from_template/" + TPL, params={"name": "bench"})
    print("mk", r.status_code, r.text[:150])
r = c.post("/api/projects/bench/activate")
print("act", r.status_code, r.text[:100])
res = []
kinds = {}


SPREAD = float(os.environ.get("SPREAD", 0))  # seconds over which the turns start


def turn(i):
    d = sub()
    time.sleep(SPREAD * i / N)
    t = time.time()
    first = None
    last = ""
    with d.stream(
        "POST",
        "/api/chat/stream",
        json={
            "session_id": f"b{int(t0)}-{i}",
            "message": os.environ.get("MSG", "hello"),
            "profile_id": "stub-openai",
        },
    ) as r:
        code = r.status_code
        for l in r.iter_lines():
            first = first or time.time() - t
            if l.startswith("event:"):
                last = l
                kinds[l] = kinds.get(l, 0) + 1
            if "error_kind" in l:
                kinds[l[:200]] = kinds.get(l[:200], 0) + 1
    res.append((time.time() - t, first, code, last))


P = ["/api/simulation/status", "/api/network/meta"]
t0 = time.time()
for _ in range(20):
    c.get(P[0])
print("idle read", round((time.time() - t0) / 20, 4))
th = [threading.Thread(target=turn, args=(i,)) for i in range(N)]
t0 = time.time()
[t.start() for t in th]
time.sleep(1.0)
lat = []
while any(t.is_alive() for t in th):
    a = time.time()
    try:
        code = c.get(P[len(lat) % 2], timeout=60).status_code
    except Exception as e:
        code = type(e).__name__
    lat.append((round(time.time() - a, 3), round(a - t0, 2), code))
    time.sleep(0.1)
sm = [json.loads(l) for l in open(D / "samples")]
sm = [x for x in sm if x[0] >= t0]
fm = max(x[1] or 0 for x in res)
quiet = min(x[0] for x in res)
ph = {
    "start": [x for x in lat if x[1] < fm],
    "waiting": [x for x in lat if fm <= x[1] < quiet],
    "finishing": [x for x in lat if x[1] >= max(fm, quiet)],
}
print(
    json.dumps(
        {
            "n": N,
            **{
                k: {"reads": len(v), "max": max([x[0] for x in v], default=None)}
                for k, v in ph.items()
            },
            "bad_reads": sum(x[2] != 200 for x in lat),
            "bad_turns": sum(x[2] != 200 for x in res),
            "all_first_frames_at": round(fm, 1),
            "turn_max": round(max(x[0] for x in res), 1),
            "shared_max": max(x[1] for x in sm),
            "queued_max": max(x[3] for x in sm),
            "db_peak": max(x[4] for x in sm),
            "db_while_waiting": [x[4] for x in sm if fm <= x[0] - t0 < quiet][:60:6],
            "db_wait_max": max(x[5] for x in sm),
            "kinds": kinds,
        }
    )
)
