"""IP Control client against a faked JSON-RPC transport."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from aiosamstream import SamstreamAuthError, SamstreamConnectionError
from aiosamstream.ipcontrol import IpControl, IpControlRefusedError


def _client(**kwargs: Any) -> IpControl:
    return IpControl("192.168.1.11", MagicMock(), **kwargs)


async def test_pair_keeps_token_and_port() -> None:
    client = _client()
    send = AsyncMock(return_value={"result": {"AccessToken": "abc"}})
    with patch.object(IpControl, "_send", send):
        assert await client.pair() == "abc"
    assert (client.token, client.port) == ("abc", 1516)
    assert "params" not in send.await_args.args[1]


async def test_falls_back_to_the_old_port() -> None:
    client = _client(token="abc")
    send = AsyncMock(
        side_effect=[
            aiohttp.ClientConnectionError(),
            {"result": {"inputSource": "HDMI1"}},
        ]
    )
    with patch.object(IpControl, "_send", send):
        assert await client.input_source() == "HDMI1"
    assert client.port == 1515


async def test_closed_ports_say_ip_remote() -> None:
    send = AsyncMock(side_effect=aiohttp.ClientConnectionError())
    with (
        patch.object(IpControl, "_send", send),
        pytest.raises(SamstreamConnectionError, match="IP Remote"),
    ):
        await _client().pair()


async def test_select_input_sends_the_token() -> None:
    send = AsyncMock(return_value={"result": {"inputSource": "HDMI1"}})
    with patch.object(IpControl, "_send", send):
        await _client(token="abc", port=1516).select_input("HDMI1")
    assert send.await_args.args[1]["params"] == {
        "AccessToken": "abc",
        "inputSource": "HDMI1",
    }


async def test_unknown_token_never_pairs_again() -> None:
    send = AsyncMock(return_value={"error": {"code": -32010}})
    with patch.object(IpControl, "_send", send), pytest.raises(SamstreamAuthError):
        await _client(token="old", port=1516).input_source()
    send.assert_awaited_once()


async def test_parse_error_is_a_refusal_not_a_revoked_token() -> None:
    """-32700 would raise the "IP Control was refused" repair on a good token."""
    send = AsyncMock(return_value={"error": {"code": -32700}})
    with (
        patch.object(IpControl, "_send", send),
        pytest.raises(IpControlRefusedError) as err,
    ):
        await _client(token="abc", port=1516).input_source()
    assert err.value.code == -32700


async def test_refusal_keeps_the_code() -> None:
    send = AsyncMock(return_value={"error": {"code": -32002}})
    with (
        patch.object(IpControl, "_send", send),
        pytest.raises(IpControlRefusedError) as err,
    ):
        await _client(token="abc", port=1516).select_input("HDMI2")
    assert err.value.code == -32002


async def test_no_token_sends_nothing() -> None:
    send = AsyncMock()
    with patch.object(IpControl, "_send", send), pytest.raises(SamstreamAuthError):
        await _client().input_source()
    send.assert_not_awaited()
