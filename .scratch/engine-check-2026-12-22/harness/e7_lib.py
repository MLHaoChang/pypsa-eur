# ruff: noqa
"""E7: drive a whole project through the running app's own API.

    PYPSAGUI_APP_DATA_DIR=$D/app PYPSAGUI_PROJECTS_ROOT=$D/projects \
      python -m uvicorn main:app --port 8017      (in pypsa-gui/backend)
    E7_DATA=$D python e7_<case>.py
"""
import json, os, pathlib, time
import httpx

DATA = pathlib.Path(os.environ["E7_DATA"])
PORT = int(os.environ.get("E7_PORT", 8017))


class App:
    def __init__(self):
        pw = (DATA / "app" / "dev-admin-password").read_text().strip()
        self.c = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=1200, trust_env=False)
        r = self.c.post("/api/auth/login", json={"email": "admin@example.com", "password": pw})
        r.raise_for_status()
        self.c.headers["X-CSRF-Token"] = self.c.cookies.get("pypsa_gui_csrf") or ""

    def call(self, method, path, ok=True, **kw):
        r = self.c.request(method, path, **kw)
        try:
            body = r.json()
        except Exception:
            body = r.content
        if ok and r.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {r.status_code} {str(body)[:600]}")
        return body if ok else (r.status_code, body)

    def get(self, path, ok=True, **params):
        return self.call("GET", path, ok, params=params)

    def post(self, path, json=None, ok=True, **params):
        return self.call("POST", path, ok, json=json, params=params)

    def put(self, path, json=None, ok=True, **params):
        return self.call("PUT", path, ok, json=json, params=params)

    def pid(self, name):
        return next(p["id"] for p in self.projects() if p["name"] == name)

    def projects(self):
        d = self.get("/api/projects/")
        return d if isinstance(d, list) else d["projects"]

    def solve(self, name, limit=1500):
        job = self.post("/api/simulation/queue", {"project_id": self.pid(name)})
        jid = job.get("id") or job.get("job_id") or job["job"]["id"]
        return self.wait(jid, limit)

    def wait(self, jid, limit=1500):
        t = time.time()
        while time.time() - t < limit:
            for j in self.get("/api/simulation/queue")["jobs"]:
                if j["id"] == jid and j["status"] in ("completed", "failed", "aborted", "interrupted"):
                    return j
            time.sleep(1)
        raise TimeoutError(jid)

    def study(self, key, body=None, limit=1500, **params):
        """Start a study (`/api/results/<key>`) and wait for its record."""
        self.post(f"/api/results/{key}", body or {}, **params)
        t = time.time()
        while time.time() - t < limit:
            d = self.get(f"/api/results/{key}")
            if (d.get("status") or d.get("state")) not in ("running", "queued", "pending", "starting"):
                return d
            time.sleep(1)
        raise TimeoutError(key)


def short(x, n=600):
    s = json.dumps(x, default=str)
    return s if len(s) <= n else s[:n] + f"… ({len(s)})"
