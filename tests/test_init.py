"""Setup works from stored data alone, so a TV that is off does not block it."""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiosamstream import SamstreamConnectionError
from aiosamstream.ocf import OcfTvState
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_MAC
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samstream.const import (
    CONF_SCAN_INTERVAL,
    CONF_SEEN_MAC,
    CONF_TOKEN,
    CONF_WOL_MAC,
    CONF_WOL_TARGET,
    DOMAIN,
)

from .conftest import MAC, UUID


async def test_setup_registers_device_and_unloads(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    assert setup_entry.state is ConfigEntryState.LOADED

    registry = dr.async_get(hass)
    [device] = dr.async_entries_for_config_entry(registry, setup_entry.entry_id)
    assert (DOMAIN, UUID) in device.identifiers
    assert device.model == "QA65QN800CUXEG"
    assert (dr.CONNECTION_NETWORK_MAC, MAC) in device.connections

    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    assert setup_entry.state is ConfigEntryState.NOT_LOADED
    mock_tv.close.assert_awaited()


async def test_setup_with_tv_off(
    hass: HomeAssistant, mock_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    mock_tv.device_info.side_effect = SamstreamConnectionError("off")

    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_entry.state is ConfigEntryState.LOADED
    assert hass.states.get("media_player.65_neo_qled_8k").state == "off"


async def test_a_renewed_token_is_saved_without_a_reload(
    hass: HomeAssistant, mock_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    with patch("custom_components.samstream.SamsungTV", return_value=mock_tv) as tv:
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()
    data = dict(mock_entry.data)
    runtime = mock_entry.runtime_data

    tv.call_args.kwargs["on_token"]("renewed")
    await hass.async_block_till_done()

    assert mock_entry.data == {**data, CONF_TOKEN: "renewed"}
    assert mock_entry.runtime_data is runtime
    mock_tv.close.assert_not_awaited()


async def test_options_change_reloads(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "network"}
    )
    assert result["data_schema"]({})[CONF_WOL_TARGET] == "192.168.1.255"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_WOL_TARGET: "not an ip"}
    )
    assert result["errors"] == {CONF_WOL_TARGET: "invalid_address"}

    # The TV's own address cannot wake it: a sleeping TV hears no packet sent there.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_WOL_TARGET: setup_entry.data[CONF_HOST]}
    )
    assert result["errors"] == {CONF_WOL_TARGET: "wol_target_is_tv"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_WOL_TARGET: "192.168.1.200"}
    )
    await hass.async_block_till_done()

    assert setup_entry.options == {
        CONF_WOL_TARGET: "192.168.1.200",
        CONF_SCAN_INTERVAL: 10,
    }
    assert setup_entry.state is ConfigEntryState.LOADED
    coordinator = setup_entry.runtime_data.coordinator
    assert coordinator.wol_target == "192.168.1.200"


async def test_wired_mac_option(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    """A wired TV reports its Wi-Fi MAC: the typed Ethernet one is woken too (#73)."""
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "network"}
    )
    form = {CONF_WOL_TARGET: "192.168.1.255"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**form, CONF_WOL_MAC: "not a mac"}
    )
    assert result["errors"] == {CONF_WOL_MAC: "invalid_mac"}

    await hass.config_entries.options.async_configure(
        result["flow_id"], {**form, CONF_WOL_MAC: "11-22-33-44-55-66"}
    )
    await hass.async_block_till_done()
    assert setup_entry.options[CONF_WOL_MAC] == "11:22:33:44:55:66"
    stored = setup_entry.data[CONF_MAC]
    assert setup_entry.runtime_data.coordinator.wol_macs == [
        stored,
        "11:22:33:44:55:66",
    ]

    entity = er.async_entries_for_config_entry(er.async_get(hass), setup_entry.entry_id)
    player = next(e.entity_id for e in entity if e.domain == "media_player")
    mock_tv.wake_on_lan.reset_mock()
    await hass.services.async_call(
        "media_player", "turn_on", {"entity_id": player}, blocking=True
    )
    mock_tv.wake_on_lan.assert_awaited_once_with("11:22:33:44:55:66", "192.168.1.255")
    mock_tv.power_on.assert_awaited_once_with(stored, "192.168.1.255")

    # Emptying the field removes it.
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "network"}
    )
    await hass.config_entries.options.async_configure(result["flow_id"], form)
    await hass.async_block_till_done()
    assert CONF_WOL_MAC not in setup_entry.options


@pytest.mark.parametrize(
    ("network", "table", "learned"),
    [
        ("wired", "11:22:33:44:55:66", "11:22:33:44:55:66"),
        ("wireless", "11:22:33:44:55:66", None),
        ("wired", "00:00:00:00:00:00", None),
        ("wired", None, None),
    ],
)
async def test_wired_mac_is_found_by_itself(  # noqa: PLR0913, PLR0917
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    tmp_path: Path,
    network: str,
    table: str | None,
    learned: str | None,
) -> None:
    """A wired TV reports its Wi-Fi MAC: the ARP table has the real one (#73)."""
    arp = tmp_path / "arp"
    if table:
        flags = "0x0" if table.startswith("00") else "0x2"
        arp.write_text(
            "IP address HW type Flags HW address Mask Device\n"
            f"{setup_entry.data[CONF_HOST]} 0x1 {flags} {table} * eth0\n",
            encoding="ascii",
        )
    mock_tv.device_info.return_value = replace(
        mock_tv.device_info.return_value, network_type=network
    )
    coordinator = setup_entry.runtime_data.coordinator
    runtime = setup_entry.runtime_data
    with patch("custom_components.samstream.coordinator.ARP_FILE", arp):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    assert setup_entry.data.get(CONF_SEEN_MAC) == learned
    expected = [setup_entry.data[CONF_MAC], *([learned] if learned else [])]
    assert coordinator.wol_macs == expected
    assert setup_entry.runtime_data is runtime  # saved without a reload


async def test_scan_interval_option(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    """The check interval is an option: default 10 s, changeable, applied on reload."""
    assert setup_entry.runtime_data.coordinator.update_interval == timedelta(seconds=10)
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "network"}
    )
    await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_WOL_TARGET: "192.168.1.255", CONF_SCAN_INTERVAL: 45},
    )
    await hass.async_block_till_done()

    assert setup_entry.options[CONF_SCAN_INTERVAL] == 45
    coordinator = setup_entry.runtime_data.coordinator
    assert coordinator.update_interval == timedelta(seconds=45)


async def test_ocf_power_change_checks_immediately(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    """A power change the TV reports over local control does not wait for the poll."""
    coordinator = setup_entry.runtime_data.coordinator
    assert coordinator.data.is_on
    with (
        patch.object(coordinator, "ocf_state", return_value=OcfTvState(power=False)),
        patch.object(coordinator, "async_request_refresh", AsyncMock()) as refresh,
    ):
        coordinator.async_ocf_updated(MagicMock())
        await hass.async_block_till_done()
        refresh.assert_awaited_once()

        refresh.reset_mock()  # same power as we already know: nothing to do
        with patch.object(
            coordinator, "ocf_state", return_value=OcfTvState(power=True)
        ):
            coordinator.async_ocf_updated(MagicMock())
            await hass.async_block_till_done()
        refresh.assert_not_awaited()
