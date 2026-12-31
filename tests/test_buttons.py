"""The button on the full-screen camera (tv_buttons.py, #55)."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.samstream.const import CONF_TV_SECRET, DOMAIN
from custom_components.samstream.tv_buttons import (
    BUTTON_OFFERS,
    CORNER_OFFERS,
    EVENT_ACTION,
    press,
)
from custom_components.samstream.tv_session import current_command

from .test_tv_peer import PLAYER, RTSP, TV, client_is_the_tv


async def play(hass: HomeAssistant, **data: Any) -> None:
    with patch(f"{PLAYER}.async_get_stream_source", AsyncMock(return_value=RTSP)):
        await hass.services.async_call(
            DOMAIN,
            "play_stream",
            {"entity_id": TV, "camera": "camera.gate", **data},
            blocking=True,
        )


BUTTON = {"button": "Unlock", "button_action": "unlock_front"}


@pytest.fixture
async def tv(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> Any:
    """Play with a button and return a function that presses it, as the TV."""
    await play(hass, **BUTTON)
    client_is_the_tv(hass, setup_entry)
    client = await hass_client_no_auth()
    secret = setup_entry.data[CONF_TV_SECRET]

    async def press(token: str | None = None, pin: str = "") -> str:
        if token is None:
            token = current_command(hass, setup_entry)["button"]["token"]
        response = await client.post(
            f"/api/samstream/tv/{secret}/press",
            data=json.dumps({"token": token, "pin": pin}),
        )
        assert response.status == 200
        return (await response.json())["result"]

    press.client = client
    press.secret = secret
    return press


async def test_a_press_fires_the_event_once(
    hass: HomeAssistant, setup_entry: MockConfigEntry, tv: Any
) -> None:
    events = async_capture_events(hass, EVENT_ACTION)
    token = current_command(hass, setup_entry)["button"]["token"]
    assert await tv("guess") == "expired"
    assert await tv(token) == "ok"
    assert await tv(token) == "expired"
    await hass.async_block_till_done()
    assert len(events) == 1
    assert events[0].data["action"] == "unlock_front"
    assert events[0].data["entity_id"] == TV
    assert events[0].data["camera"] == "camera.gate"


async def test_a_later_message_does_not_bring_the_button_back(
    hass: HomeAssistant, setup_entry: MockConfigEntry, tv: Any
) -> None:
    assert await tv() == "ok"
    await hass.services.async_call(
        DOMAIN, "update_message", {"entity_id": TV, "message": "hi"}, blocking=True
    )
    command = current_command(hass, setup_entry)
    assert command["message"] == "hi"
    assert "button" not in command


async def test_a_newer_command_ends_the_button(
    hass: HomeAssistant, setup_entry: MockConfigEntry, tv: Any
) -> None:
    token = current_command(hass, setup_entry)["button"]["token"]
    await hass.services.async_call(
        DOMAIN, "stop_stream", {"entity_id": TV}, blocking=True
    )
    assert await tv(token) == "expired"


async def test_closing_the_camera_ends_the_button(
    hass: HomeAssistant, setup_entry: MockConfigEntry, tv: Any
) -> None:
    command = current_command(hass, setup_entry)
    session = await tv.client.get(f"/api/samstream/tv/{tv.secret}/session?since=0")
    seq = (await session.json())["seq"]
    await tv.client.get(
        f"/api/samstream/tv/{tv.secret}/session?since={seq}&closed={seq}"
    )
    assert await tv(command["button"]["token"]) == "expired"


async def test_the_button_times_out(
    hass: HomeAssistant, setup_entry: MockConfigEntry, tv: Any
) -> None:
    hass.data[BUTTON_OFFERS][setup_entry.entry_id].expires = 0
    assert await tv() == "expired"


async def test_pin_is_checked_here_and_locks(
    hass: HomeAssistant, setup_entry: MockConfigEntry, tv: Any
) -> None:
    events = async_capture_events(hass, EVENT_ACTION)
    await play(hass, **BUTTON, button_pin="4321")
    sent = current_command(hass, setup_entry)["button"]
    assert sent["pin"] is True
    assert "4321" not in json.dumps(sent)
    assert [await tv(pin="0000") for _ in range(5)][-2:] == ["wrong_pin", "locked"]
    assert await tv(pin="4321") == "locked"
    # A new button does not give new tries.
    await play(hass, **BUTTON, button_pin="4321")
    assert await tv(pin="4321") == "locked"
    await hass.async_block_till_done()
    assert events == []


async def test_the_right_pin(hass: HomeAssistant, tv: Any) -> None:
    await play(hass, **BUTTON, button_pin="0042")
    assert await tv(pin="0041") == "wrong_pin"
    assert await tv(pin="0042") == "ok"


@pytest.mark.parametrize("body", ["", "[]", "{}", '{"token": 1}', "x" * 600])
async def test_bad_bodies_are_refused(tv: Any, body: str) -> None:
    response = await tv.client.post(f"/api/samstream/tv/{tv.secret}/press", data=body)
    assert response.status == 400


async def test_another_address_cannot_press(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
) -> None:
    await play(hass, **BUTTON)
    events = async_capture_events(hass, EVENT_ACTION)
    client = await hass_client_no_auth()
    token = current_command(hass, setup_entry)["button"]["token"]
    response = await client.post(
        f"/api/samstream/tv/{setup_entry.data[CONF_TV_SECRET]}/press",
        data=json.dumps({"token": token}),
    )
    assert response.status == 404
    await hass.async_block_till_done()
    assert events == []


@pytest.mark.parametrize(
    "data",
    [{"button": "Unlock"}, {"button_action": "a"}, {"button_pin": "1234"}],
)
async def test_half_a_button_is_refused(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    data: dict[str, str],
) -> None:
    with pytest.raises(ServiceValidationError):
        await play(hass, **data)


@pytest.mark.parametrize("pin", ["12", "abcd", "123456789"])
async def test_a_weak_or_odd_pin_is_refused(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    pin: str,
) -> None:
    with pytest.raises(vol.Invalid):
        await play(hass, **BUTTON, button_pin=pin)


async def test_https_only_needs_an_https_internal_url(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    await hass.config.async_update(internal_url="http://192.168.1.2:8123")
    with pytest.raises(ServiceValidationError):
        await play(hass, **BUTTON, button_https_only=True)
    with pytest.raises(ServiceValidationError):
        await play(hass, button_https_only=True)


async def test_https_only_refuses_a_plain_http_press(
    hass: HomeAssistant, setup_entry: MockConfigEntry, tv: Any
) -> None:
    events = async_capture_events(hass, EVENT_ACTION)
    await hass.config.async_update(internal_url="https://ha.local:8123")
    await play(hass, **BUTTON, button_https_only=True)
    token = current_command(hass, setup_entry)["button"]["token"]
    # The test client speaks plain HTTP.
    assert await tv(token) == "expired"
    await hass.async_block_till_done()
    assert events == []
    assert press(hass, setup_entry, token, "", secure=True) == "ok"


OFFER = f"{PLAYER}.async_offer_corner_button"


@pytest.fixture
def corner_box() -> Any:
    """Make the TV busy and its notifier willing to show a corner box."""
    with (
        patch(f"{PLAYER}.async_show_camera", AsyncMock(return_value=True)),
        patch(f"{PLAYER}.async_close_camera", AsyncMock(return_value=True)),
        patch(
            f"{PLAYER}.SamstreamMediaPlayer._async_something_playing",
            AsyncMock(return_value=True),
        ),
    ):
        yield


async def test_ok_on_the_corner_opens_the_full_screen_once(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
    corner_box: None,
) -> None:
    await hass.config.async_update(internal_url="http://192.168.1.2:8123")
    events = async_capture_events(hass, EVENT_ACTION)
    with (
        patch(OFFER, AsyncMock(return_value=True)) as offered,
        patch(f"{PLAYER}.async_get_stream_source", AsyncMock(return_value=RTSP)),
    ):
        await play(hass, **BUTTON, corner=True, button_pin="4321")
        label, url = offered.call_args.args[3:]
        assert label == "Unlock"
        assert url.startswith("http://192.168.1.2:8123/api/samstream/select/")
        # The box carries no command for the app and no key that fires anything.
        assert "button" not in (current_command(hass, setup_entry) or {})
        client_is_the_tv(hass, setup_entry)
        client = await hass_client_no_auth()
        path = url.removeprefix("http://192.168.1.2:8123")
        with patch(f"{PLAYER}.async_get_stream_source", AsyncMock(return_value=RTSP)):
            assert (await client.post(path)).status == 200
            await hass.async_block_till_done()
        assert current_command(hass, setup_entry)["button"]["pin"] is True
        assert (await client.post(path)).status == 404
    assert events == []


async def test_another_address_cannot_open_a_corner_button(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
    corner_box: None,
) -> None:
    await hass.config.async_update(internal_url="http://192.168.1.2:8123")
    with patch(OFFER, AsyncMock(return_value=True)) as offered:
        await play(hass, **BUTTON, corner=True)
    client = await hass_client_no_auth()
    path = offered.call_args.args[4].removeprefix("http://192.168.1.2:8123")
    assert (await client.post(path)).status == 404
    assert len(hass.data[CORNER_OFFERS]) == 1


async def test_a_tv_that_cannot_take_the_button_gets_the_full_screen(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    corner_box: None,
) -> None:
    await hass.config.async_update(internal_url="http://192.168.1.2:8123")
    with patch(OFFER, AsyncMock(return_value=False)):
        await play(hass, **BUTTON, corner=True)
    assert current_command(hass, setup_entry)["button"]["label"] == "Unlock"


async def test_button_in_corner_fires_from_the_box_once(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    hass_client_no_auth: ClientSessionGenerator,
    corner_box: None,
) -> None:
    await hass.config.async_update(internal_url="http://192.168.1.2:8123")
    events = async_capture_events(hass, EVENT_ACTION)
    with patch(OFFER, AsyncMock(return_value=True)) as offered:
        await play(
            hass,
            **BUTTON,
            corner=True,
            button_in_corner=True,
            button_confirm="Open the door?",
        )
    assert offered.call_args.kwargs == {"again": "Open the door?"}
    client_is_the_tv(hass, setup_entry)
    client = await hass_client_no_auth()
    path = offered.call_args.args[4].removeprefix("http://192.168.1.2:8123")
    assert (await client.post(path)).status == 200
    assert (await client.post(path)).status == 404
    await hass.async_block_till_done()
    assert [event.data["action"] for event in events] == ["unlock_front"]
    # Nothing went full screen.
    assert "button" not in (current_command(hass, setup_entry) or {})


@pytest.mark.parametrize(
    "data",
    [
        {"corner": True, "button_in_corner": True, "button_pin": "4321", **BUTTON},
        {"button_in_corner": True, **BUTTON},
        {"corner": True, "button_in_corner": True},
    ],
)
async def test_button_in_corner_is_refused_without_its_parts(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    data: dict[str, Any],
) -> None:
    with pytest.raises(ServiceValidationError):
        await play(hass, **data)


@pytest.mark.parametrize("newer", [False, True])
async def test_button_close_leaves_that_camera_only(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    tv: Any,
    newer: bool,  # noqa: FBT001
) -> None:
    await play(hass, **BUTTON, button_close=True)
    stop = AsyncMock()
    with (
        patch(f"{PLAYER}.BUTTON_CLOSE_SECONDS", 0.05),
        patch(f"{PLAYER}.SamstreamMediaPlayer.async_stop_stream", stop),
    ):
        assert await tv() == "ok"
        if newer:
            await play(hass)
        await asyncio.sleep(0.1)
        await hass.async_block_till_done()
    assert stop.await_count == (0 if newer else 1)
