"""Talking to TrueNAS: a short-lived JSON-RPC 2.0 websocket connection.

TrueNAS exposes its API at wss://<host>/api/current. We open a connection, log in
with the API key, ask what we need, and close it again. Nothing stays connected
between polls, so a TrueNAS reboot or network drop can never leave us half-open.
Live figures (app stats, system stats, logs) only come from TrueNAS "event sources",
so for those we subscribe, take the first event(s) and unsubscribe in the same short
connection.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Mapping
from contextlib import asynccontextmanager
import errno
import logging
import re
from typing import Any
import unicodedata

from aiohttp import ClientError
from homeassistant.const import CONF_API_KEY, CONF_HOST, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CALL_TIMEOUT, MAX_FRAME

_LOGGER = logging.getLogger(__name__)

# Subscribing to an event source; TrueNAS answers core.subscribe with an id to unsubscribe with.
CORE_SUBSCRIBE = "core.subscribe"
CORE_UNSUBSCRIBE = "core.unsubscribe"


class TrueNASError(RuntimeError):
    """TrueNAS answered a request with an error.

    ``errname`` is TrueNAS's error name (``"EACCES"`` when the API key lacks the role for a
    method), or None when the reply didn't give one.
    """

    def __init__(self, message: str, errname: str | None = None) -> None:
        """Keep the error name next to the message."""
        super().__init__(message)
        self.errname = errname

    @classmethod
    def from_reply(cls, error: Any) -> TrueNASError:
        """Build one from a JSON-RPC ``error`` object, which TrueNAS controls, so trust nothing about its shape.

        TrueNAS puts the useful text in ``data.reason`` ("Not authorized") and the bare ``message`` is
        generic ("Method call error"), so prefer the reason.
        """
        error = error if isinstance(error, dict) else {}
        data = error.get("data") if isinstance(error.get("data"), dict) else {}
        message = data.get("reason") or error.get("message") or "RPC error"
        errname = data.get("errname")
        if errname is None and data.get("error") == errno.EACCES:
            errname = "EACCES"
        return cls(str(message), errname if isinstance(errname, str) else None)


class Connection:
    """One logged-in websocket: call it like ``await call(method, params)``, or read events with ``events()``.

    TrueNAS pushes event-source data (``app.stats``, logs) as ``collection_update`` notifications on the same socket
    as the replies, so every frame read for one purpose is checked for the other: a reply waits for its id, and
    notifications for a collection we subscribed to are kept until ``events()`` collects them.
    """

    def __init__(self, ws: Any) -> None:
        """Wrap an open websocket."""
        self._ws = ws
        self._msg_id = 0
        # collection name -> what has arrived for it: ("event", fields) or ("end", error or None)
        self._inbox: dict[str, list[tuple[str, Any]]] = {}

    async def _receive(self, method: str, timeout: float) -> Any:
        """Read one JSON frame; raises TimeoutError when none arrives in ``timeout`` seconds."""
        try:
            frame = await self._ws.receive_json(timeout=timeout)
        except (TypeError, ValueError) as err:  # socket closed, or a frame that isn't JSON
            raise ClientError(f"{method}: connection closed or bad frame") from err
        self._keep(frame)
        return frame

    def _keep(self, frame: Any) -> None:
        """File a notification for a collection we're subscribed to (frames come from TrueNAS: trust no shape)."""
        if not isinstance(frame, dict) or not isinstance(frame.get("params"), dict):
            return
        params = frame["params"]
        collection = params.get("collection")
        inbox = self._inbox.get(collection) if isinstance(collection, str) else None
        if inbox is None:
            return
        if frame.get("method") == "collection_update" and params.get("msg") in ("added", "changed"):
            inbox.append(("event", params.get("fields")))
        elif frame.get("method") == "notify_unsubscribed":  # the event source stopped, maybe with an error
            inbox.append(("end", params.get("error")))

    async def __call__(self, method: str, params: list[Any] | None = None) -> Any:
        """Send one request and return its result."""
        self._msg_id += 1
        msg_id = self._msg_id
        await self._ws.send_json({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or []})
        while True:
            reply = await self._receive(method, CALL_TIMEOUT)
            # TrueNAS may also push notifications; only the reply with our id is the answer.
            if isinstance(reply, dict) and reply.get("id") == msg_id:
                break
        if "error" in reply:
            raise TrueNASError.from_reply(reply["error"])
        return reply.get("result")

    async def events(self, name: str, *, limit: int, wait: float, idle: float | None = None) -> list[Any]:
        """Subscribe to the event source ``name``, collect up to ``limit`` events, then unsubscribe.

        Waits at most ``wait`` seconds in all, and once something has arrived, at most ``idle`` seconds for the next
        one (event sources such as logs never say they're done). Returns the ``fields`` of each event, possibly none.
        Raises TrueNASError when TrueNAS refuses the subscription or the event source stops with an error.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait
        inbox = self._inbox[name] = []  # listen before subscribing, so nothing that arrives early is lost
        found: list[Any] = []
        try:
            subscription = await self(CORE_SUBSCRIBE, [name])
            while len(found) < limit:
                while inbox and len(found) < limit:
                    kind, value = inbox.pop(0)
                    if kind == "end":
                        if value:  # the bare error object a JSON-RPC error carries in "data"
                            raise TrueNASError.from_reply({"data": value})
                        return found
                    found.append(value)
                if len(found) >= limit:
                    break
                timeout = deadline - loop.time()
                if found and idle is not None:
                    timeout = min(timeout, idle)
                if timeout <= 0:
                    break
                try:
                    await self._receive(name, timeout)
                except TimeoutError:
                    break
        finally:
            del self._inbox[name]
        await self(CORE_UNSUBSCRIBE, [subscription])
        return found


@asynccontextmanager
async def connect(hass: HomeAssistant, data: Mapping[str, Any]) -> AsyncIterator[Connection]:
    """Open the websocket, log in, and yield a ``Connection`` (call it as ``await call(method, params)``).

    Raises PermissionError for a rejected API key, aiohttp.ClientError for network
    trouble (aiohttp.ClientConnectorCertificateError when certificate verification
    is on and fails), and TrueNASError (a RuntimeError) when TrueNAS answers a request
    with an error.
    """
    session = async_get_clientsession(hass, data[CONF_VERIFY_SSL])
    # Every wait is capped by the callers (asyncio.timeout) and by CALL_TIMEOUT per reply; frames are capped in size.
    async with session.ws_connect(f"wss://{data[CONF_HOST]}/api/current", max_msg_size=MAX_FRAME) as ws:
        call = Connection(ws)
        if await call("auth.login_with_api_key", [data[CONF_API_KEY]]) is not True:
            raise PermissionError("Invalid API key")
        yield call


async def optional(name: str, request: Awaitable[Any]) -> Any:
    """Await a nice-to-have request without letting it fail the poll; returns None when it can't be read.

    ``name`` is the TrueNAS method or event behind it, for the log. A permission refusal (EACCES: the API key lacks
    the role) is expected and stays quiet. Any other error is a real fault, such as an outage or an API change, so it
    is logged as a warning (once, until the request works again) instead of passing for a restricted key. The
    matching entities show as unavailable either way, while the apps keep working.
    """
    try:
        result = await request
    except TrueNASError as err:
        if err.errname != "EACCES" and name not in _failing:
            _failing.add(name)
            _LOGGER.warning("TrueNAS %s failed (not a permission problem): %s", name, clean_text(str(err)))
        return None
    if name in _failing:
        _failing.discard(name)
        _LOGGER.info("TrueNAS %s works again", name)
    return result


# Optional methods that last failed with something other than a permission refusal.
_failing: set[str] = set()


def clean_text(text: str, limit: int = 500) -> str:
    """Make text from TrueNAS safe to show: control characters become spaces, and it's capped at ``limit``."""
    text = "".join(" " if unicodedata.category(c) in ("Cc", "Cf") else c for c in text)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def clean_markdown(text: str, limit: int) -> str:
    """Make Markdown from TrueNAS (an app's changelog) safe to show: no control characters, HTML or pictures.

    A picture would make the browser fetch it from whatever server the changelog's author chose, which could be used
    to track the reader, so ``![text](address)`` becomes an ordinary link and HTML tags show as text.
    """
    text = text.replace("\r\n", "\n")
    text = "".join(c if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf") else " " for c in text)
    text = re.sub(r"!+\[", "[", text)
    text = re.sub(r"<(?!https?://)(?=[A-Za-z/!?])", "&lt;", text)
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"
