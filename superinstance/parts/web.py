"""Read from and write to anything with an HTTP address."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from .._net import opener
from ..rig import REQUIRED, Part, RigError

LIMIT = 5_000_000


def _call(url: str, headers: dict[str, str], timeout: float, body: bytes | None = None) -> bytes:
    request = urllib.request.Request(url, body, {"User-Agent": "superinstance", **headers})
    try:
        with opener.open(request, timeout=timeout) as response:
            raw: bytes = response.read(LIMIT + 1)
    except urllib.error.HTTPError as error:
        error.close()
        if 300 <= error.code < 400:
            raise RigError(
                f"it moved to {error.headers.get('Location')}: use that address"
            ) from None
        raise RigError(f"it said {error.code} {error.reason}") from None
    if len(raw) > LIMIT:
        raise RigError(f"the answer is more than {LIMIT} bytes")
    return raw


def _pick(value: Any, way: str) -> Any:
    for step in filter(None, way.split(".")):
        try:
            value = value[int(step)] if isinstance(value, list) else value[step]
        except (KeyError, IndexError, TypeError, ValueError):
            raise RigError(f"the answer has no {step!r} on the way to {way!r}") from None
    return value


def _check(url: str) -> None:
    if not str(url).startswith(("http://", "https://")):
        raise RigError(f"not an http address: {url!r}")


class Fetch(Part):
    """Gets a page of JSON, and from it the one thing you want.

    ``pick`` is the way to it: ``"current.temp"`` or ``"items.0.name"``. Give
    the part an ``every``, or it asks on every tick.
    """

    outputs = ("out",)
    background = True
    settings = {"url": REQUIRED, "pick": "", "headers": {}, "timeout": 10.0}

    def setup(self) -> None:
        _check(self.url)

    def step(self) -> dict[str, Any]:
        return {"out": _pick(json.loads(_call(self.url, self.headers, self.timeout)), self.pick)}


class Send(Part):
    """Posts what it is given to an address, as JSON, and passes on the answer.

    A webhook, a chat, a device, or any service that takes a question and gives
    an answer. ``key`` is the name the value goes under; with ``key=""`` the
    value is the whole message. ``extra`` is sent along every time. ``pick``
    works as it does for ``fetch``. An answer that is not JSON is not passed on.
    """

    inputs = ("value",)
    outputs = ("out",)
    background = True
    settings = {
        "url": REQUIRED,
        "key": "value",
        "extra": {},
        "pick": "",
        "headers": {},
        "timeout": 10.0,
    }

    def setup(self) -> None:
        _check(self.url)
        if self.extra and not self.key:
            raise RigError("extra needs a key to put the value under")

    def step(self, value: Any) -> dict[str, Any] | None:
        headers = {"Content-Type": "application/json", **self.headers}
        body = json.dumps({**self.extra, self.key: value} if self.key else value).encode()
        raw = _call(self.url, headers, self.timeout, body)
        try:
            answer = json.loads(raw)
        except ValueError:
            if self.pick:
                raise RigError("the answer is not JSON") from None
            return None
        return {"out": _pick(answer, self.pick)}
