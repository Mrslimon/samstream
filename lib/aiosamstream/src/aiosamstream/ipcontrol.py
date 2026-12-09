"""Samsung IP Control ("IP Remote"): JSON-RPC over HTTPS on the TV itself.

Port 1516 (1515 on 2019 and older TVs), open only while **IP Remote** is on.
`createAccessToken` shows an Allow prompt on the TV and returns a token that
every later call carries in `params`. Each `createAccessToken` shows a new
prompt, so it is only ever called when someone asked to pair.

Verified on a QN800C (2023): reading the current input, switching inputs,
channel number,
volume and mute. A switch to an input with nothing connected answers -32002.
Error codes beyond that follow TheFab21/ha-samsungtv-smart's measurements.
"""

from __future__ import annotations

import asyncio
import json
import logging
import ssl
from typing import Any

import aiohttp

from .exceptions import (
    SamstreamAuthError,
    SamstreamConnectionError,
    SamstreamError,
    SamstreamTimeoutError,
)

IP_CONTROL_PORTS = (1516, 1515)
REQUEST_TIMEOUT = 8.0
# Time for someone to walk to the TV and answer the Allow prompt.
PAIR_TIMEOUT = 90.0

# "Failed": for an input, nothing is connected to it.
IP_CONTROL_FAILED = -32002
_UNAUTHORIZED = -32010

_LOGGER = logging.getLogger(__name__)


class IpControlRefusedError(SamstreamError):
    """The TV answered, but would not do it (`code` is the JSON-RPC error)."""

    def __init__(self, method: str, code: int) -> None:
        """Keep the code, so callers can say why."""
        super().__init__(f"The TV refused {method} ({code})")
        self.code = code


def _legacy_context() -> ssl.SSLContext:
    """Accept the TV's self-signed certificate and the weak keys of old TVs."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.set_ciphers("DEFAULT:@SECLEVEL=0")
    return context


class IpControl:
    """Calls to one TV, one at a time (the TV resets overlapping connections)."""

    def __init__(
        self,
        host: str,
        session: aiohttp.ClientSession,
        *,
        token: str | None = None,
        port: int | None = None,
    ) -> None:
        """Create a client; nothing connects until a call."""
        self._host = host
        self._session = session
        self.token = token
        self.port = port
        self._ssl: ssl.SSLContext | bool = False
        self._lock = asyncio.Lock()

    @property
    def busy(self) -> bool:
        """True while a request is waiting for the TV."""
        return self._lock.locked()

    async def pair(self) -> str:
        """Show the Allow prompt and return the token once it is accepted."""
        result = await self._call("createAccessToken", wait=PAIR_TIMEOUT)
        token = result.get("AccessToken")
        if not isinstance(token, str) or not token:
            msg = f"{self._host} did not give an IP Control token"
            raise SamstreamAuthError(msg)
        self.token = token
        return token

    async def input_source(self) -> str | None:
        """Return the input on screen, e.g. `HDMI1` or `TV`."""
        value = (await self._call("inputSourceControl")).get("inputSource")
        return value if isinstance(value, str) and value else None

    async def channel(self) -> str | None:
        """Return the number of the channel the tuner (or TV Plus) is on."""
        value = (await self._call("directChannelControl")).get("channelNum")
        return value if isinstance(value, str) and value else None

    async def art_mode(self) -> bool | None:
        """Whether Art Mode is on; None when the TV does not say."""
        value = (await self._call("artModeControl")).get("artMode")
        return {"artModeOn": True, "artModeOff": False}.get(str(value))

    async def select_input(self, source: str) -> None:
        """Switch to `HDMI1` ... `HDMI4` or `TV`."""
        await self._call("inputSourceControl", {"inputSource": source})

    async def _call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        wait: float = REQUEST_TIMEOUT,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": method}
        if method != "createAccessToken":
            if not self.token:
                msg = "IP Control is not paired"
                raise SamstreamAuthError(msg)
            body["params"] = {"AccessToken": self.token, **(params or {})}
        async with self._lock:
            reply = await self._post(body, wait)
        if error := reply.get("error"):
            code = error.get("code") if isinstance(error, dict) else None
            # -32700 (Parse error) is a plain refusal: only a third-party note says some
            # firmware sends it for an unknown token, and no TV of ours has.
            if code == _UNAUTHORIZED:
                msg = f"{self._host} no longer accepts the IP Control token"
                raise SamstreamAuthError(msg)
            raise IpControlRefusedError(method, code if isinstance(code, int) else 0)
        result = reply.get("result")
        return result if isinstance(result, dict) else {}

    async def _post(self, body: dict[str, Any], wait: float) -> dict[str, Any]:
        ports = (self.port,) if self.port else IP_CONTROL_PORTS
        failure: Exception | None = None
        for port in ports:
            try:
                reply = await self._post_port(port, body, wait)
            except TimeoutError as err:
                msg = f"No answer from IP Control on {self._host}"
                raise SamstreamTimeoutError(msg) from err
            except (aiohttp.ClientError, OSError, ValueError) as err:
                failure = err
                continue
            self.port = port
            return reply
        msg = f"Cannot reach IP Control on {self._host}: is IP Remote on?"
        raise SamstreamConnectionError(msg) from failure

    async def _post_port(
        self, port: int, body: dict[str, Any], wait: float
    ) -> dict[str, Any]:
        try:
            return await self._send(port, body, wait)
        except aiohttp.ClientSSLError:
            if self._ssl is not False:
                raise
            _LOGGER.debug("%s: retrying with legacy TLS settings", self._host)
            self._ssl = await asyncio.to_thread(_legacy_context)
            return await self._send(port, body, wait)

    async def _send(
        self, port: int, body: dict[str, Any], wait: float
    ) -> dict[str, Any]:
        async with (
            asyncio.timeout(wait),
            self._session.post(
                f"https://{self._host}:{port}/",
                data=json.dumps(body),
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
                ssl=self._ssl,
            ) as response,
        ):
            reply = json.loads(await response.text())
        if not isinstance(reply, dict):
            msg = "not a JSON-RPC reply"
            raise ValueError(msg)  # noqa: TRY004
        return reply
