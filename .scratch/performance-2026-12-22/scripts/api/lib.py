# ruff: noqa
import httpx, pathlib, time

S = pathlib.Path("/tmp/perf/api")


def login(port, data, base=None, **kw):
    pw = (S / data / "app" / "dev-admin-password").read_text().strip()
    c = httpx.Client(
        base_url=f"http://127.0.0.1:{port}", timeout=600, trust_env=False, **kw
    )
    r = c.post("/api/auth/login", json={"email": "admin@example.com", "password": pw})
    r.raise_for_status()
    csrf = c.cookies.get("pypsa_gui_csrf")
    if csrf:
        c.headers["X-CSRF-Token"] = csrf
    return c


def wait_job(c, jid, poll=0.5, limit=900):
    t = time.time()
    while time.time() - t < limit:
        for j in c.get("/api/simulation/queue").json()["jobs"]:
            if j["id"] == jid and j["status"] in (
                "completed",
                "failed",
                "aborted",
                "interrupted",
            ):
                return j
        time.sleep(poll)
    raise TimeoutError
