"""A client that reads slowly, and a count of the database connections in use."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from urllib.parse import unquote, urlsplit

import anyio
import pytest
from sqlalchemy import event


class Connections:
    def __init__(self) -> None:
        self.held = 0
        self.most = 0

    def out(self, *_a) -> None:
        self.held += 1
        self.most = max(self.most, self.held)

    def back(self, *_a) -> None:
        self.held -= 1


@pytest.fixture
def connections(_auth_db):
    engine, _ = _auth_db
    seen = Connections()
    event.listen(engine, "checkout", seen.out)
    event.listen(engine, "checkin", seen.back)
    yield seen
    event.remove(engine, "checkout", seen.out)
    event.remove(engine, "checkin", seen.back)


@dataclass
class Answer:
    status: int = 0
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    held: list[int] = field(default_factory=list)  # per part, while the client reads it


async def request_app(
    client, url, *, method="GET", parts=None, on_part=None, on_read=None
) -> Answer:
    """
    One request to the client's app, on the running loop, with its cookies.

    After `parts` body parts the client goes away. `on_part(n)` runs once the
    n-th body part has been read, `await on_read(answer)` before every part is.
    """
    answer, gone, asked, count = Answer(), anyio.Event(), False, 0
    target = urlsplit(url)
    cookies = "; ".join(f"{c.name}={c.value}" for c in client.cookies.jar)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": unquote(target.path),
        "raw_path": target.path.encode(),
        "query_string": target.query.encode(),
        "root_path": "",
        "headers": [(b"host", b"testserver"), (b"cookie", cookies.encode())],
        "client": ("testclient", 50000),
        "server": ("testserver", 80),
        "state": {},
    }

    async def receive():
        nonlocal asked
        if not asked:
            asked = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(message) -> None:
        nonlocal count
        if message["type"] == "http.response.start":
            answer.status = message["status"]
            answer.headers = {k.decode(): v.decode() for k, v in message["headers"]}
        elif not message.get("body"):
            return
        if on_read is not None:
            await on_read(answer)
        if message["type"] == "http.response.body":
            answer.body += message["body"]
            count += 1
            if on_part is not None:
                on_part(count)
            if count == parts:
                gone.set()

    with anyio.fail_after(30):
        await client.app(scope, receive, send)
    return answer


def read_slowly(client, url: str, connections, **kw) -> Answer:
    """
    `request_app` for a client that takes a while over every part of the answer.

    `TestClient` reads an answer whole; here the app waits in `send` while the
    connections are counted.
    """

    async def count(answer: Answer) -> None:
        await anyio.sleep(0.1)
        answer.held.append(connections.held)

    return client.portal.call(partial(request_app, client, url, on_read=count, **kw))
