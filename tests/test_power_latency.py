"""Regression tests for the power transition on slow televisions."""

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiosamstream import DeviceInfo, SamstreamConnectionError
from aiosamstream.ocf import OcfTvState
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samstream.const import CONF_TV_SECRET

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
    setup_entry: MockConfigEntry, mock_tv: MagicMock, *, power: bool | None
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

    def start(*args: object) -> bool:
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


@pytest.mark.parametrize("ocf_wins", [True, False])
async def test_wake_foreground_races_late_ocf(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    *,
    ocf_wins: bool,
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    mock_tv.device_info.return_value = replace(TV_INFO, power_on=False)
    await coordinator.async_refresh()

    entered = asyncio.Event()
    release = asyncio.Event()
    cancelled = asyncio.Event()
    reported = OcfTvState(power=False)
    device = MagicMock(ping_changed=False)

    async def slow_foreground(*args: object, **kwargs: object) -> None:
        entered.set()
        try:
            await release.wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    mock_tv.foreground_app.side_effect = slow_foreground
    mock_tv.device_info.return_value = TV_INFO
    with (
        patch.object(coordinator, "ocf_device", device),
        patch.object(coordinator, "ocf_state", side_effect=lambda: reported),
    ):
        task = asyncio.create_task(coordinator.async_refresh())
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            assert hass.states.get(TV).state == "on"
            if ocf_wins:
                # A power-only report must not stop the search.
                reported = OcfTvState(power=True)
                coordinator.async_ocf_updated(device)
                # The input arrives after the REST scan has already begun.
                reported = OcfTvState(power=True, content_input="dtv")
                coordinator.async_ocf_updated(device)
            else:
                release.set()
            await asyncio.wait_for(task, timeout=5)
            assert cancelled.is_set() == ocf_wins
            assert hass.states.get(TV).state == "on"
        finally:
            release.set()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize("connected", [True, False])
async def test_ocf_reconnect_resumes_observers_during_wake(
    setup_entry: MockConfigEntry, *, connected: bool
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    device = MagicMock(
        connected=connected, ping_changed=False, state=OcfTvState(power=False)
    )
    with (
        patch.object(coordinator, "ocf_device", device),
        patch.object(coordinator, "ocf_state", return_value=None),
    ):
        coordinator.async_ocf_updated(device)
    assert device.resume.call_count == int(connected)


async def test_helper_quits_after_off_from_home_assistant(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_tv: MagicMock
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    hass.config_entries.async_update_entry(
        setup_entry, data={**setup_entry.data, CONF_TV_SECRET: "secret"}
    )
    await hass.services.async_call(
        "media_player", "turn_off", {"entity_id": TV}, blocking=True
    )
    mock_tv.device_info.return_value = replace(TV_INFO, power_on=False)
    with patch(
        "custom_components.samstream.coordinator.async_quit_notifier",
        return_value=True,
    ) as quit_notifier:
        await coordinator.async_refresh()
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert quit_notifier.await_count == 1


@pytest.mark.parametrize(
    ("info", "quits"),
    [
        (replace(TV_INFO, developer_ip="127.0.0.1"), 0),
        # A 2021 Frame keeps its quiet night all the same (#12).
        (replace(TV_INFO, developer_mode=False, frame_tv=True, year=2021), 1),
        (replace(TV_INFO, developer_ip="1.0.0.127"), 0),
        (replace(TV_INFO, developer_mode=False), 0),
        (replace(TV_INFO, developer_ip=None), 1),
        (TV_INFO, 1),
    ],
)
async def test_helper_kept_when_sdb_cannot_restart_it(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    info: DeviceInfo,
    quits: int,
) -> None:
    coordinator = setup_entry.runtime_data.coordinator
    hass.config_entries.async_update_entry(
        setup_entry, data={**setup_entry.data, CONF_TV_SECRET: "secret"}
    )
    mock_tv.device_info.return_value = replace(info, power_on=False)
    with patch(
        "custom_components.samstream.coordinator.async_quit_notifier",
        return_value=True,
    ) as quit_notifier:
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert quit_notifier.await_count == quits
