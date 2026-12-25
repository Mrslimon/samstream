"""Regression tests for the power transition on slow televisions."""

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiosamstream import SamstreamConnectionError
from aiosamstream.ocf import OcfTvState
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import TV_INFO

TV = "media_player.65_neo_qled_8k"


async def test_power_published_before_slow_volume(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    mock_tv.device_info.return_value = replace(TV_INFO, power_on=False)
    await coordinator.async_refresh()
    assert hass.states.get(TV).state == "off"

    entered = asyncio.Event()
    release = asyncio.Event()

    async def volume() -> int:
        entered.set()
        await release.wait()
        return 38

    mock_tv.device_info.return_value = TV_INFO
    mock_tv.rendering.get_volume.side_effect = volume
    task = asyncio.create_task(coordinator.async_refresh())
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        # No fixed sleep: power must be visible while the slow request is
        # deliberately still pending.
        assert not task.done()
        assert hass.states.get(TV).state == "on"
    finally:
        release.set()
        await task
    assert hass.states.get(TV).attributes["volume_level"] == 0.38


async def test_off_command_invalidates_in_flight_poll(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    entered = asyncio.Event()
    release = asyncio.Event()

    async def volume() -> int:
        entered.set()
        await release.wait()
        return 38

    mock_tv.rendering.get_volume.side_effect = volume
    task = asyncio.create_task(coordinator.async_refresh())
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        await hass.services.async_call(
            "media_player", "turn_off", {"entity_id": TV}, blocking=True
        )
        assert hass.states.get(TV).state == "off"
    finally:
        release.set()
        await task
    assert hass.states.get(TV).state == "off"


async def test_unknown_power_still_requires_upnp(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    mock_tv.device_info.return_value = replace(TV_INFO, power_on=False)
    await coordinator.async_refresh()
    mock_tv.device_info.return_value = replace(TV_INFO, power_on=None)
    mock_tv.rendering.get_volume.side_effect = SamstreamConnectionError("off")
    await coordinator.async_refresh()
    assert hass.states.get(TV).state == "off"


@pytest.mark.parametrize("power", [True, False, None])
async def test_ocf_skips_rest_only_when_power_confirmed(
    setup_entry: MockConfigEntry, mock_tv: MagicMock, power: bool | None
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    mock_tv.foreground_app.reset_mock()
    ocf = OcfTvState(power=power, content_input="dtv")
    with patch.object(coordinator, "ocf_state", return_value=ocf):
        await coordinator.async_refresh()
    assert mock_tv.foreground_app.await_count == (0 if power is True else 1)


async def test_notifier_starts_before_slow_app_scan(
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    no_notifier: dict[str, AsyncMock],
    hass: HomeAssistant,
) -> None:
    from custom_components.samstream.const import CONF_TV_SECRET  # noqa: PLC0415

    coordinator = setup_entry.runtime_data.coordinator
    mock_tv.device_info.return_value = replace(TV_INFO, power_on=False)
    await coordinator.async_refresh()
    hass.config_entries.async_update_entry(
        setup_entry, data={**setup_entry.data, CONF_TV_SECRET: "secret"}
    )
    entered = asyncio.Event()
    release = asyncio.Event()
    started = asyncio.Event()

    async def scan() -> None:
        entered.set()
        await release.wait()

    async def start(*args: object) -> bool:
        started.set()
        return True

    no_notifier["start"].side_effect = start
    mock_tv.device_info.return_value = TV_INFO
    with patch.object(coordinator, "_async_scan_apps", side_effect=scan):
        task = asyncio.create_task(coordinator.async_refresh())
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            await asyncio.wait_for(started.wait(), timeout=5)
            assert not task.done()
        finally:
            release.set()
            await task
