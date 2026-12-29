"""
Answer times of two checkouts, side by side.

python compare.py --cookie <file from seed.py> --data <empty folder>
                  --at-once <n> [<n> ...] <checkout> [<checkout> ...]

Every checkout gets a fresh server on the same test database. A round sends n
requests together. `--at-once 1 --rounds 200` gives the cost of one request.
"""

import argparse
import asyncio
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx


def start(checkout: Path, data: Path, port: int) -> subprocess.Popen:
    backend = checkout / "pypsa-gui/backend"
    data.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "PYTHONPATH": f"{backend}:{checkout}",
        "PYPSAGUI_APP_DATA_DIR": str(data),
    }
    serve = Path(__file__).resolve().with_name("serve.py")
    server = subprocess.Popen(
        [sys.executable, str(serve), str(port)], cwd=backend, env=env
    )
    for _ in range(240):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=1).is_success:
                return server
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    server.kill()
    raise SystemExit(f"{checkout}: the server did not start")


async def send(
    port: int, cookies: dict, args, at_once: int
) -> list[tuple[float, bool]]:
    limits = httpx.Limits(max_connections=at_once)
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}",
        cookies=cookies,
        limits=limits,
        timeout=args.timeout,
    ) as client:
        (await client.get(args.path)).raise_for_status()

        async def one() -> tuple[float, bool]:
            begun = time.perf_counter()
            try:
                ok = (await client.get(args.path)).is_success
            except httpx.HTTPError:
                ok = False
            return time.perf_counter() - begun, ok

        return await asyncio.gather(*[one() for _ in range(at_once)])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkouts", nargs="+", type=lambda p: Path(p).resolve())
    parser.add_argument("--cookie", type=Path, required=True)
    parser.add_argument("--data", type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument("--at-once", type=int, nargs="+", required=True)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--path", default="/api/projects/")
    parser.add_argument("--timeout", type=float, default=10)
    parser.add_argument("--port", type=int, default=8111)
    args = parser.parse_args()
    parts = args.cookie.read_text().split()
    cookies = dict(zip(parts[::2], parts[1::2], strict=True))
    for at_once in args.at_once:
        for i, checkout in enumerate(args.checkouts):
            data = args.data / str(i)
            server = start(checkout, data, args.port)
            answers = []
            try:
                for _ in range(args.rounds):
                    got = asyncio.run(send(args.port, cookies, args, at_once))
                    answers += got
                    if not all(ok for _, ok in got):  # the next round starts afresh
                        server.kill()
                        server.wait()
                        server = start(checkout, data, args.port)
            finally:
                server.kill()
                server.wait()
            times = sorted(t for t, _ in answers)
            print(
                f"{checkout.name}, {at_once} at once: "
                f"median {statistics.median(times) * 1000:.1f} ms, "
                f"p95 {times[int(0.95 * len(times))] * 1000:.1f} ms, "
                f"{sum(not ok for _, ok in answers)} of {len(answers)} without an answer",
                flush=True,
            )


if __name__ == "__main__":
    main()
