"""Turn off never presses the power key when that would turn the TV on."""

from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiosamstream import SamstreamConnectionError, SamstreamError, SamstreamTimeoutError
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import TV_INFO

FRAME = replace(TV_INFO, frame_tv=True)


def _art(mock_tv: MagicMock, answer: object) -> None:
    art = mock_tv.art.return_value.__aenter__.return_value
    art.get_art_mode = AsyncMock(side_effect=[answer])


async def _turn_off(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    registry = er.async_get(hass)
    player = next(
        item.entity_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.domain == "media_player"
    )
    await hass.services.async_call(
        "media_player", "turn_off", {"entity_id": player}, blocking=True
    )


@pytest.mark.parametrize(("art_mode", "presses"), [(True, 0), (False, 1)])
async def test_frame_in_art_mode_is_left_alone(
    hass: HomeAssistant,
    mock_tv: MagicMock,
    mock_entry: MockConfigEntry,
    art_mode: bool,  # noqa: FBT001
    presses: int,
) -> None:
    mock_tv.device_info.return_value = FRAME
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    _art(mock_tv, art_mode)
    await _turn_off(hass, mock_entry)
    assert mock_tv.power_off.await_count == presses


async def test_frame_that_will_not_say_gets_the_key_as_before(
    hass: HomeAssistant, mock_tv: MagicMock, mock_entry: MockConfigEntry
) -> None:
    mock_tv.device_info.return_value = FRAME
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    _art(mock_tv, SamstreamTimeoutError("no answer"))
    await _turn_off(hass, mock_entry)
    mock_tv.power_off.assert_awaited_once()


async def test_a_tv_already_in_standby_is_not_woken(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    mock_tv.device_info.return_value = replace(TV_INFO, power_on=False)
    await _turn_off(hass, setup_entry)
    mock_tv.power_off.assert_not_awaited()
    assert hass.states.async_all("media_player")[0].state == "off"


async def test_no_power_state_and_no_upnp_means_off(
    hass: HomeAssistant, mock_tv: MagicMock, mock_entry: MockConfigEntry
) -> None:
    """An older TV reports no power state: no UPnP answer means standby (#32)."""
    mock_tv.device_info = AsyncMock(return_value=replace(TV_INFO, power_on=None))
    mock_tv.rendering.get_volume = AsyncMock(
        side_effect=SamstreamConnectionError("none")
    )
    await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_entry.runtime_data.coordinator.data.is_on is False


async def test_no_power_state_and_a_refused_volume_means_on(
    hass: HomeAssistant, mock_tv: MagicMock, mock_entry: MockConfigEntry
) -> None:
    """Sound on a receiver: the TV refuses GetVolume while it is on (#43)."""
    mock_tv.device_info = AsyncMock(return_value=replace(TV_INFO, power_on=None))
    mock_tv.rendering.get_volume = AsyncMock(side_effect=SamstreamError("failed"))
    await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = mock_entry.runtime_data.coordinator
    assert coordinator.data.is_on is True

    mock_tv.rendering.get_volume.side_effect = None
    mock_tv.rendering.get_volume.return_value = 10
    await coordinator.async_refresh()
    mock_tv.rendering.get_volume.side_effect = SamstreamError("failed")
    await coordinator.async_refresh()
    assert coordinator.data.is_on is False
