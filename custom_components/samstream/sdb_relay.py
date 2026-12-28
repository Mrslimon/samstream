"""Reach the TV's sdb through the notifier when only the TV itself may connect.

sdbd takes one address, the Developer Mode host. On-TV app installers need
`127.0.0.1` there, which shuts Home Assistant out. The notifier runs on the TV, so
it can still connect: it carries the bytes over a WebSocket (SdbRelay.cs), and a
port on this machine, open only meanwhile, makes that look like an ordinary sdb
connection to `SdbClient`.

Reaching sdb means installing apps, so the notifier wants more than the TV
secret: a signature made with HA's private sdb key. The package carries only the
public half, so nothing read off the network can be used to sign.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from base64 import b64encode
from collections.abc import AsyncIterator
from dataclasses import dataclass

import aiohttp
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .notifier import signed_relay_url

_LOGGER = logging.getLogger(__name__)

LOCALHOST = "127.0.0.1"
_CHUNK = 32 * 1024
_OPEN_TIMEOUT = 8


@dataclass(frozen=True)
class RelayKey:
    """What signs requests for one TV's relay; `audience` names that TV."""

    private: rsa.RSAPrivateKey
    audience: str

    @classmethod
    def load(cls, sdb_key: bytes, entry_id: str) -> RelayKey:
        """Build it from HA's own PEM sdb key."""
        private = serialization.load_pem_private_key(sdb_key, password=None)
        if not isinstance(private, rsa.RSAPrivateKey):
            msg = "The sdb key is not an RSA key"
            raise TypeError(msg)
        return cls(private, entry_id)

    def stamp(self) -> str:
        """Return res/relay.key: the TV's name, then the public key."""
        numbers = self.private.public_key().public_numbers()
        parts = [
            number.to_bytes((number.bit_length() + 7) // 8)
            for number in (numbers.n, numbers.e)
        ]
        return "\n".join([self.audience, *(b64encode(p).decode() for p in parts)])


@contextlib.asynccontextmanager
async def async_sdb_relay(
    hass: HomeAssistant, host: str, key: RelayKey
) -> AsyncIterator[int]:
    """Yield a local port that leads to the sdb of the TV at `host`."""
    tasks: set[asyncio.Task[None]] = set()

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if task := asyncio.current_task():
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        try:
            await _carry(hass, host, key, reader, writer)
        except (aiohttp.ClientError, OSError, TimeoutError) as err:
            _LOGGER.debug("No sdb through the notifier on %s: %r", host, err)
        finally:
            writer.close()

    server = await asyncio.start_server(serve, LOCALHOST, 0)
    try:
        yield server.sockets[0].getsockname()[1]
    finally:
        server.close()
        for task in list(tasks):
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _carry(
    hass: HomeAssistant,
    host: str,
    key: RelayKey,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    """Pass bytes both ways until one side hangs up."""
    session = async_get_clientsession(hass)
    async with asyncio.timeout(_OPEN_TIMEOUT):
        socket = await session.ws_connect(
            signed_relay_url(host, key.private, key.audience)
        )

    async def to_tv() -> None:
        while data := await reader.read(_CHUNK):
            await socket.send_bytes(data)

    async def from_tv() -> None:
        async for message in socket:
            if message.type is not aiohttp.WSMsgType.BINARY:
                return
            writer.write(message.data)
            await writer.drain()

    ways = [asyncio.create_task(to_tv()), asyncio.create_task(from_tv())]
    try:
        await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for way in ways:
            way.cancel()
        await asyncio.gather(*ways, return_exceptions=True)
        await socket.close()
