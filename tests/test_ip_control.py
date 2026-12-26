"""IP Control: pairing in setup and options, and switching inputs with it."""

from collections.abc import Generator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiosamstream import SamstreamAuthError, SamstreamConnectionError, TvSource
from aiosamstream.ipcontrol import IpControlRefusedError
from aiosamstream.ocf import OcfTvState
from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samstream.const import (
    CONF_IP_CONTROL,
    CONF_IP_CONTROL_PORT,
    CONF_IP_CONTROL_TOKEN,
    CONF_OCF,
    DOMAIN,
    TV_PLUS_APP,
)

from .conftest import HOST, TV_INFO

PROGRESS = (FlowResultType.SHOW_PROGRESS, FlowResultType.SHOW_PROGRESS_DONE)


@pytest.fixture
def ip() -> Generator[MagicMock]:
    """The IP Control client, both in the flows and in the integration."""
    client = MagicMock()
    client.port = 1516
    client.busy = False
    client.pair = AsyncMock(return_value="ip-token")
    client.input_source = AsyncMock(return_value="TV")
    client.select_input = AsyncMock()
    client.channel = AsyncMock(return_value="4618")
    client.art_mode = AsyncMock(return_value=None)
    with (
        patch("custom_components.samstream.config_flow.IpControl", return_value=client),
        patch("custom_components.samstream.coordinator.IpControl", return_value=client),
    ):
        yield client


@pytest.fixture
def pairing_tv() -> Generator[None]:
    client = MagicMock()
    client.device_info = AsyncMock(return_value=TV_INFO)
    client.pair = AsyncMock(return_value="token-1")
    with patch(
        "custom_components.samstream.config_flow.SamsungTV", return_value=client
    ):
        yield


async def _settle(hass: HomeAssistant, flows: Any, result: dict) -> dict:
    while result["type"] in PROGRESS:
        await hass.async_block_till_done()
        result = await flows.async_configure(result["flow_id"])
    return result


async def _to_ip_offer(hass: HomeAssistant) -> dict:
    flows = hass.config_entries.flow
    result = await flows.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await flows.async_configure(result["flow_id"], {CONF_HOST: HOST})
    result = await _settle(hass, flows, result)
    if result["step_id"] == "developer_mode":
        result = await flows.async_configure(result["flow_id"], {})
    result = await flows.async_configure(result["flow_id"], {"set_up": False})
    assert result["step_id"] == "ip_control_offer"
    return result


@pytest.mark.usefixtures("mock_tv", "pairing_tv")
async def test_first_setup_pairs_ip_control(hass: HomeAssistant, ip: MagicMock) -> None:
    flows = hass.config_entries.flow
    result = await _to_ip_offer(hass)
    result = await flows.async_configure(result["flow_id"], {"set_up_ip_control": True})
    result = await _settle(hass, flows, result)
    assert result["step_id"] == "ip_control_done"
    result = await flows.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_IP_CONTROL_TOKEN] == "ip-token"
    assert result["data"][CONF_IP_CONTROL_PORT] == 1516
    assert result["options"] == {CONF_IP_CONTROL: True}
    ip.pair.assert_awaited_once()
    await hass.async_block_till_done()


@pytest.mark.usefixtures("mock_tv", "pairing_tv")
async def test_first_setup_goes_on_without_it(
    hass: HomeAssistant, ip: MagicMock
) -> None:
    ip.pair.side_effect = SamstreamConnectionError("closed")
    flows = hass.config_entries.flow
    result = await _to_ip_offer(hass)
    result = await flows.async_configure(result["flow_id"], {"set_up_ip_control": True})
    result = await _settle(hass, flows, result)
    assert result["step_id"] == "ip_control_failed"
    assert result["errors"] == {"base": "ip_control_unreachable"}
    result = await flows.async_configure(result["flow_id"], {"retry": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CONF_IP_CONTROL_TOKEN not in result["data"]
    assert result["options"] == {}
    ip.pair.assert_awaited_once()
    await hass.async_block_till_done()


async def _pair_in_options(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    options = hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(
        result["flow_id"], {"next_step_id": "ip_control"}
    )
    result = await options.async_configure(
        result["flow_id"], {"next_step_id": "ip_control_pair"}
    )
    result = await _settle(hass, options, result)
    assert result["step_id"] == "ip_control_done"
    result = await options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


def _player(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    registry = er.async_get(hass)
    return next(
        item.entity_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.domain == "media_player"
    )


async def _select(hass: HomeAssistant, entry: MockConfigEntry, source: str) -> None:
    await hass.services.async_call(
        "media_player",
        "select_source",
        {"entity_id": _player(hass, entry), "source": source},
        blocking=True,
    )


async def test_options_pair_then_switch_and_turn_off(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    ip: MagicMock,
) -> None:
    await _pair_in_options(hass, setup_entry)
    assert setup_entry.data[CONF_IP_CONTROL_TOKEN] == "ip-token"
    assert setup_entry.options[CONF_IP_CONTROL] is True
    state = hass.states.get(_player(hass, setup_entry))
    assert state.attributes["source"] == "Live TV"
    registry = er.async_get(hass)
    sensor = next(
        item.entity_id
        for item in er.async_entries_for_config_entry(registry, setup_entry.entry_id)
        if item.unique_id.endswith("ip_control")
    )
    assert hass.states.get(sensor).state == "on"
    channel = next(
        item.entity_id
        for item in er.async_entries_for_config_entry(registry, setup_entry.entry_id)
        if item.unique_id.endswith("channel")
    )
    assert hass.states.get(channel).state == "4618"

    await _select(hass, setup_entry, "HDMI 1")
    ip.select_input.assert_awaited_once_with("HDMI1")
    mock_tv.send_keys.assert_not_awaited()
    state = hass.states.get(_player(hass, setup_entry))
    assert state.attributes["source"] == "HDMI 1"

    options = hass.config_entries.options
    result = await options.async_init(setup_entry.entry_id)
    result = await options.async_configure(
        result["flow_id"], {"next_step_id": "ip_control"}
    )
    result = await options.async_configure(
        result["flow_id"], {"next_step_id": "ip_control_off"}
    )
    await hass.async_block_till_done()
    assert CONF_IP_CONTROL_TOKEN not in setup_entry.data
    assert setup_entry.runtime_data.coordinator.ip_control is None


async def test_the_tvs_own_name_reaches_its_input(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    ip: MagicMock,
) -> None:
    mock_tv.read_sources.return_value = (
        TvSource("s/source.layer.hdmi@HDMI1", "PC", current=True, powered=True),
    )
    await _pair_in_options(hass, setup_entry)
    await _select(hass, setup_entry, "PC")
    ip.select_input.assert_awaited_once_with("HDMI1")
    mock_tv.launch_source.assert_not_awaited()


async def test_nothing_connected_says_so_and_presses_nothing(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    ip: MagicMock,
) -> None:
    await _pair_in_options(hass, setup_entry)
    ip.select_input.side_effect = IpControlRefusedError("inputSourceControl", -32002)
    with pytest.raises(ServiceValidationError) as err:
        await _select(hass, setup_entry, "HDMI 2")
    assert err.value.translation_key == "input_not_connected"
    mock_tv.send_keys.assert_not_awaited()


async def test_a_tv_without_it_still_gets_the_key(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    ip: MagicMock,
) -> None:
    await _pair_in_options(hass, setup_entry)
    ip.select_input.side_effect = IpControlRefusedError("inputSourceControl", -32601)
    await _select(hass, setup_entry, "HDMI 2")
    mock_tv.send_keys.assert_awaited_once_with(["KEY_HDMI2"])


async def test_rejected_token_raises_a_repair_and_never_pairs(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    ip: MagicMock,
) -> None:
    await _pair_in_options(hass, setup_entry)
    ip.select_input.side_effect = SamstreamAuthError("gone")
    await _select(hass, setup_entry, "HDMI 2")
    mock_tv.send_keys.assert_awaited_once_with(["KEY_HDMI2"])
    assert ir.async_get(hass).async_get_issue(
        DOMAIN, f"ip_control_pair_{setup_entry.entry_id}"
    )
    ip.pair.assert_awaited_once()  # the one the user asked for


async def test_a_silent_tv_is_left_alone_for_a_while(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    ip: MagicMock,
) -> None:
    await _pair_in_options(hass, setup_entry)
    ip.select_input.side_effect = SamstreamConnectionError("silent")
    await _select(hass, setup_entry, "HDMI 2")
    await _select(hass, setup_entry, "HDMI 3")
    ip.select_input.assert_awaited_once()
    assert mock_tv.send_keys.await_count == 2


async def test_failed_with_a_live_device_uses_the_tvs_own_way(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    ip: MagicMock,
) -> None:
    mock_tv.read_sources.return_value = (
        TvSource("s/source.layer.hdmi@HDMI1", "PC", current=False, powered=True),
    )
    await _pair_in_options(hass, setup_entry)
    ip.select_input.side_effect = IpControlRefusedError("inputSourceControl", -32002)
    await _select(hass, setup_entry, "PC")
    mock_tv.launch_source.assert_awaited_once_with("s/source.layer.hdmi@HDMI1")


@pytest.mark.parametrize(
    ("error", "event"),
    [
        (SamstreamAuthError("gone"), "ip control: token refused"),
        (SamstreamConnectionError("silent"), "ip control: no answer"),
        (IpControlRefusedError("inputSource", -32002), "ip control: input refused"),
    ],
)
async def test_ip_control_failures_reach_the_contact_log(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    ip: MagicMock,
    error: Exception,
    event: str,
) -> None:
    """A diagnostics file must show if IP Control answered, was silent or refused."""
    await _pair_in_options(hass, setup_entry)
    coordinator = setup_entry.runtime_data.coordinator
    coordinator.contact_log.clear()
    coordinator._ip_next_try = 0.0  # noqa: SLF001
    coordinator._ip_rejected = False  # noqa: SLF001
    ip.input_source.side_effect = error
    await coordinator._async_ip_input()  # noqa: SLF001
    lines = [line for line in coordinator.contact_log if line["event"] == event]
    assert lines
    assert "ip-token" not in str(coordinator.contact_log)  # never the token


async def test_ip_control_timeout_reaches_the_contact_log(
    hass: HomeAssistant, setup_entry: MockConfigEntry, ip: MagicMock
) -> None:
    await _pair_in_options(hass, setup_entry)
    coordinator = setup_entry.runtime_data.coordinator
    coordinator.contact_log.clear()
    coordinator._ip_next_try = 0.0  # noqa: SLF001
    ip.input_source.side_effect = TimeoutError
    await coordinator._async_ip_input()  # noqa: SLF001
    assert coordinator.contact_log[-1]["event"] == "ip control: no answer"
    assert coordinator.contact_log[-1]["detail"] == "TimeoutError"


async def test_channel_shows_with_local_control_on_but_not_connected(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    ip: MagicMock,
) -> None:
    hass.config_entries.async_update_entry(
        setup_entry,
        data={**setup_entry.data, CONF_IP_CONTROL_TOKEN: "t"},
        options={**setup_entry.options, CONF_IP_CONTROL: True, CONF_OCF: True},
    )
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    channel = next(
        item.entity_id
        for item in er.async_entries_for_config_entry(
            er.async_get(hass), setup_entry.entry_id
        )
        if item.domain == "sensor" and item.unique_id.endswith("channel")
    )
    assert hass.states.get(channel).state == "4618"


@pytest.mark.parametrize(
    ("ocf", "skip"),
    [
        (
            OcfTvState(
                power=True, content_input="dtv", input_source="dtv", channel_number="49"
            ),
            True,
        ),
        (OcfTvState(power=True, content_input="hdmi", input_source="HDMI2"), True),
        (OcfTvState(power=True, content_input="webapp", app_id="netflix"), True),
        (OcfTvState(power=True, content_input="webapp", app_id=TV_PLUS_APP), True),
        (OcfTvState(power=True, content_input="dtv", input_source="dtv"), True),
        (OcfTvState(power=True, content_input="hdmi"), True),
        (OcfTvState(power=True, content_input="webapp"), True),
        (OcfTvState(power=True, input_source="HDMI2"), True),
        (OcfTvState(power=True), False),
        (
            OcfTvState(
                power=False,
                content_input="dtv",
                input_source="dtv",
                channel_number="49",
            ),
            False,
        ),
        (None, False),
    ],
)
async def test_ip_poll_only_when_ocf_needs_it(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    ip: MagicMock,
    ocf: OcfTvState | None,
    *,
    skip: bool,
) -> None:
    await _pair_in_options(hass, setup_entry)
    coordinator = setup_entry.runtime_data.coordinator
    ip.input_source.reset_mock()
    ip.channel.reset_mock()
    with (
        patch.object(coordinator, "ocf_device", MagicMock(connected=True)),
        patch.object(coordinator, "ocf_state", return_value=ocf),
    ):
        await coordinator.async_refresh()
    assert ip.input_source.await_count == (0 if skip else 1)
    assert ip.channel.await_count == (0 if skip else 1)
    assert coordinator.data.ip_channel == (None if skip else "4618")


async def test_ocf_ip_no_periodic_poll_and_immediate_fallback(
    hass: HomeAssistant, setup_entry: MockConfigEntry, ip: MagicMock
) -> None:
    await _pair_in_options(hass, setup_entry)
    coordinator = setup_entry.runtime_data.coordinator
    ip.input_source.reset_mock()
    ip.channel.reset_mock()
    coordinator.ip_answered = False
    ocf = OcfTvState(
        power=True, content_input="dtv", input_source="dtv", channel_number="49"
    )
    device = MagicMock(connected=True)
    with (
        patch.object(coordinator, "ocf_device", device),
        patch.object(coordinator, "ocf_state", return_value=ocf),
    ):
        for _ in range(25):
            await coordinator.async_refresh()
        ip.input_source.assert_not_awaited()
        ip.channel.assert_not_awaited()
        assert not coordinator.ip_answered

        # A cached OCF state is not enough after the transport disconnects.
        device.connected = False
        await coordinator.async_refresh()
        ip.input_source.assert_awaited_once()
        ip.channel.assert_awaited_once()
        assert coordinator.data.ip_channel == "4618"
