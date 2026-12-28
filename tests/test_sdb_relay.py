"""sdb through the notifier, for a TV that lets only itself connect."""

import asyncio
import contextlib
import logging
from base64 import b64decode
from collections.abc import AsyncIterator, Generator
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestServer
from aiosamstream import (
    SAMSTREAM_APP_ID,
    InstallResult,
    SamstreamConnectionError,
    SdbConnectionError,
    SdbError,
)
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samstream import installer
from custom_components.samstream.app_signing import async_save_signing
from custom_components.samstream.const import DOMAIN
from custom_components.samstream.notifier import NOTIFIER_APP_ID
from custom_components.samstream.sdb_relay import (
    LOCALHOST,
    RelayKey,
    async_sdb_relay,
)

from .conftest import TV_INFO
from .test_app_signing import setup_for

TV = "media_player.65_neo_qled_8k"
KEY = RelayKey(rsa.generate_private_key(65537, 2048), "one")
PORT = 4321


def _verify(key: RelayKey, sig: str, message: str) -> None:
    key.private.public_key().verify(
        bytes.fromhex(sig), message.encode(), padding.PKCS1v15(), hashes.SHA256()
    )


@pytest.fixture
async def notifier() -> AsyncIterator[TestServer]:
    """A notifier whose sdb repeats every chunk and hangs up on `bye`."""

    async def sdb(request: web.Request) -> web.StreamResponse:
        q = request.query
        try:
            _verify(KEY, q["sig"], f"{q['ts']}\n{q['nonce']}\nsdb\n{KEY.audience}")
        except InvalidSignature:
            return web.Response(status=401)
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        async for message in socket:
            assert message.type is WSMsgType.BINARY
            if message.data == b"bye":
                break
            await socket.send_bytes(message.data * 2)
        await socket.close()
        return socket

    app = web.Application()
    app.router.add_get("/sdb", sdb)
    server = TestServer(app)
    await server.start_server()
    with patch("custom_components.samstream.notifier.NOTIFIER_PORT", server.port):
        yield server
    await server.close()


@pytest.mark.usefixtures("socket_enabled", "notifier")
async def test_bytes_go_both_ways_until_the_tv_hangs_up(hass: HomeAssistant) -> None:
    async with async_sdb_relay(hass, LOCALHOST, KEY) as port, asyncio.timeout(5):
        reader, writer = await asyncio.open_connection(LOCALHOST, port)
        writer.write(b"abc")
        assert await reader.readexactly(6) == b"abcabc"
        writer.write(b"bye")
        assert await reader.read() == b""
        writer.close()
    with pytest.raises(OSError):  # noqa: PT011 - the port is closed again
        await asyncio.open_connection(LOCALHOST, port)


@pytest.mark.usefixtures("socket_enabled", "notifier")
async def test_refused_by_the_notifier(hass: HomeAssistant) -> None:
    async with (
        async_sdb_relay(hass, LOCALHOST, replace(KEY, audience="other")) as port,
        asyncio.timeout(5),
    ):
        reader, writer = await asyncio.open_connection(LOCALHOST, port)
        assert await reader.read() == b""
        writer.close()


def test_the_tv_gets_only_the_public_key() -> None:
    pem = KEY.private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    audience, modulus, exponent = RelayKey.load(pem, "two").stamp().split("\n")
    assert audience == "two"
    numbers = KEY.private.public_key().public_numbers()
    assert int.from_bytes(b64decode(modulus)) == numbers.n
    assert int.from_bytes(b64decode(exponent)) == numbers.e


@pytest.fixture
def sdb() -> Generator[MagicMock]:
    client = MagicMock()
    client.install = AsyncMock(return_value=InstallResult(SAMSTREAM_APP_ID, []))
    client.connect = AsyncMock()
    client.close = AsyncMock()
    client.duid = AsyncMock(return_value="EXCBZZZZGFIFJSY")
    client.platform_version = AsyncMock(return_value=(5, 0))
    with patch(
        "custom_components.samstream.installer.SdbClient", return_value=client
    ) as factory:
        client.factory = factory
        yield client


@pytest.fixture
def relay() -> Generator[MagicMock]:
    @contextlib.asynccontextmanager
    async def fake(
        _hass: HomeAssistant, _host: str, _key: RelayKey
    ) -> AsyncIterator[int]:
        yield PORT

    with patch.object(installer, "async_sdb_relay", side_effect=fake) as opened:
        yield opened


@pytest.fixture
def alive() -> Generator[AsyncMock]:
    with (
        patch.object(installer, "async_notifier_alive", return_value=True) as mock,
        patch.object(installer, "_NOTIFIER_CHECK_SECONDS", 0),
    ):
        yield mock


@pytest.fixture
async def tv_only(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> MagicMock:
    """A TV whose Developer Mode host is the TV itself."""
    await async_save_signing(hass, setup_for(["EXCBZZZZGFIFJSY"]))
    mock_tv.device_info.return_value = replace(TV_INFO, developer_ip=LOCALHOST)
    await setup_entry.runtime_data.coordinator.async_refresh()
    mock_tv.launch_app.reset_mock()
    return mock_tv


async def _install(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        DOMAIN, "install_app", {"entity_id": TV}, blocking=True, return_response=True
    )


@pytest.mark.usefixtures("alive")
async def test_installs_through_the_notifier(
    hass: HomeAssistant, tv_only: MagicMock, sdb: MagicMock, relay: MagicMock
) -> None:
    sdb.factory.reset_mock()
    await _install(hass)

    assert relay.called
    through = [c for c in sdb.factory.call_args_list if c.kwargs == {"port": PORT}]
    assert through
    assert all(call.args[0] == LOCALHOST for call in through)
    assert [c.args[1] for c in sdb.install.await_args_list] == [
        SAMSTREAM_APP_ID,
        NOTIFIER_APP_ID,
    ]
    tv_only.launch_app.assert_not_awaited()


@pytest.mark.usefixtures("alive", "setup_entry")
async def test_direct_when_the_host_is_another_address(
    hass: HomeAssistant, sdb: MagicMock, relay: MagicMock
) -> None:
    await async_save_signing(hass, setup_for(["EXCBZZZZGFIFJSY"]))
    await _install(hass)
    assert sdb.install.await_count == 2
    relay.assert_not_called()


@pytest.mark.usefixtures("relay")
async def test_starts_the_notifier_quietly_when_it_is_not_running(
    hass: HomeAssistant, tv_only: MagicMock, sdb: MagicMock, alive: AsyncMock
) -> None:
    # Not running at first, up on the second look after the launch.
    alive.side_effect = [False, False, True, *[True] * 20]
    await _install(hass)
    tv_only.launch_app.assert_awaited_once_with(NOTIFIER_APP_ID)
    assert sdb.install.await_count == 2


@pytest.mark.usefixtures("relay")
async def test_opens_samstream_when_the_quiet_start_does_nothing(
    hass: HomeAssistant, tv_only: MagicMock, sdb: MagicMock, alive: AsyncMock
) -> None:
    alive.side_effect = [False] * 14 + [True] * 20
    await _install(hass)
    assert [call.args[0] for call in tv_only.launch_app.await_args_list] == [
        *[NOTIFIER_APP_ID] * 3,
        SAMSTREAM_APP_ID,
    ]
    tv_only.close_app.assert_awaited_once_with(SAMSTREAM_APP_ID)
    assert sdb.install.await_count == 2


@pytest.mark.usefixtures("relay")
@pytest.mark.parametrize("error", [SdbError("cut"), ConnectionResetError("cut")])
@pytest.mark.parametrize("returns", [True, False])
async def test_connection_goes_with_the_replaced_notifier(  # noqa: PLR0913, PLR0917
    hass: HomeAssistant,
    tv_only: MagicMock,
    sdb: MagicMock,
    alive: AsyncMock,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    *,
    returns: bool,
) -> None:
    async def install(_data: bytes, app_id: str, **_: object) -> InstallResult:
        if app_id == NOTIFIER_APP_ID:
            alive.side_effect = [False] * 10 + [returns] * 40
            raise error
        return InstallResult(app_id, [])

    sdb.install.side_effect = install
    with caplog.at_level(logging.INFO):
        await _install(hass)
    assert "went away while being replaced" in caplog.text
    # The first quiet starts came too early for the TV.
    launched = [call.args[0] for call in tv_only.launch_app.await_args_list]
    assert launched == (
        [NOTIFIER_APP_ID] * 3
        if returns
        else [NOTIFIER_APP_ID] * 3 + [SAMSTREAM_APP_ID] * 3
    )
    assert ("did not start again" in caplog.text) is not returns


@pytest.mark.usefixtures("relay")
async def test_no_notifier_gives_the_usual_error(
    hass: HomeAssistant, tv_only: MagicMock, sdb: MagicMock, alive: AsyncMock
) -> None:
    alive.return_value = False
    tv_only.launch_app.side_effect = SamstreamConnectionError("off")
    sdb.connect.side_effect = SdbConnectionError("refused")
    with pytest.raises(HomeAssistantError):
        await _install(hass)
    sdb.install.assert_not_awaited()


async def test_home_assistant_starts_it_over_the_remote_channel(
    hass: HomeAssistant,
    tv_only: MagicMock,
    sdb: MagicMock,
    setup_entry: MockConfigEntry,
) -> None:
    sdb.factory.reset_mock()
    assert await installer.async_start_notifier(hass, setup_entry)
    tv_only.launch_app.assert_awaited_once_with(NOTIFIER_APP_ID)
    tv_only.launch_app.side_effect = SamstreamConnectionError("off")
    assert not await installer.async_start_notifier(hass, setup_entry)
    sdb.factory.assert_not_called()


@pytest.mark.usefixtures("relay", "alive")
async def test_keeps_a_notifier_signed_by_another_author(
    hass: HomeAssistant,
    tv_only: MagicMock,
    sdb: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def install(_data: bytes, app_id: str, **_: object) -> InstallResult:
        if app_id == NOTIFIER_APP_ID:
            msg = f"Install failed: {installer.AUTHOR_MISMATCH}"
            raise SdbError(msg)
        return InstallResult(app_id, [])

    sdb.install.side_effect = install
    await _install(hass)
    sdb.uninstall.assert_not_called()
    assert "is kept" in caplog.text
