"""Other entries for the same TV, the repairs about them, the cloud agent log (#12)."""

# ruff: noqa: F811  (the fixtures are imported from test_local_control)
from collections.abc import Iterator
from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.samstream.conflicts import (
    OTHER_DOMAINS,
    TvIdentity,
    async_check_conflicts,
    find_conflicts,
    is_sleepy_frame,
    match_values,
)
from custom_components.samstream.const import (
    CONF_OCF,
    DOMAIN,
    ISSUE_OCF_CONFLICT,
    ISSUE_OCF_FRAME,
)
from custom_components.samstream.diagnostics import decode_laststatus

from .conftest import HOST, MAC, TV_INFO, UUID
from .test_local_control import cloud_port, ocf_entry  # noqa: F401 - fixtures

IDENTITY = TvIdentity(host=HOST, macs=frozenset({"aabbcc001122"}), uuid=UUID)


def test_match_by_host_without_matching_longer_addresses() -> None:
    assert match_values(IDENTITY, ["192.168.1.11"]) == "host"
    assert match_values(IDENTITY, ["http://192.168.1.11:8001/api"]) == "host"
    assert match_values(IDENTITY, ["192.168.1.110"]) is None
    assert match_values(IDENTITY, ["192.168.1.1"]) is None
    assert match_values(IDENTITY, ["x192.168.1.11"]) is None


@pytest.mark.parametrize(
    "mac", ["aa:bb:cc:00:11:22", "AA-BB-CC-00-11-22", "aabbcc001122"]
)
def test_match_by_mac_in_any_notation(mac: str) -> None:
    assert match_values(IDENTITY, ["unrelated", mac]) == "MAC"
    assert match_values(IDENTITY, ["aa:bb:cc:00:11:23"]) is None


def test_match_by_uuid_with_or_without_prefix() -> None:
    assert match_values(IDENTITY, [UUID]) == "UUID"
    assert match_values(IDENTITY, [f"uuid:{UUID.upper()}"]) == "UUID"
    assert match_values(IDENTITY, ["00000000-0000-0000-0000-000000000003"]) is None
    assert match_values(IDENTITY, ["", "  "]) is None


def test_which_frames_are_sleepy() -> None:
    frame = replace(TV_INFO, frame_tv=True, year=2020, model_code="20_NIKEM_FRAME")
    assert is_sleepy_frame(frame, None)
    assert is_sleepy_frame(replace(frame, year=2021), None)
    assert not is_sleepy_frame(replace(frame, year=2022), None)
    assert not is_sleepy_frame(replace(frame, year=2019), None)
    assert not is_sleepy_frame(replace(frame, frame_tv=False), None)  # a 2020 QLED
    assert not is_sleepy_frame(TV_INFO, "QE50LS03TASXXN")  # the TV said otherwise
    # No answer since Home Assistant started: the name stored at setup decides.
    assert is_sleepy_frame(None, "QE50LS03TASXXN")  # 2020
    assert is_sleepy_frame(None, "QE55LS03AAUXZG")  # 2021
    assert not is_sleepy_frame(None, "GQ65LS03BGUXZG")  # 2022
    assert not is_sleepy_frame(None, "QA65QN800CUXEG")
    assert not is_sleepy_frame(None, None)


def test_the_tvs_cloud_log_is_decoded_to_utc() -> None:
    text = (
        "CE20-3;samstream713335;QE50LS03TASXXN;"
        "1797295407 CS01,1797295407 CS20,1797295437 CE20-3"
    )
    log = decode_laststatus(text)
    assert log == {
        "last": "CE20-3",
        "events": [
            {"time": "2026-12-15T00:43:27+00:00", "code": "CS01"},
            {"time": "2026-12-15T00:43:27+00:00", "code": "CS20"},
            {"time": "2026-12-15T00:43:57+00:00", "code": "CE20-3"},
        ],
    }
    assert "samstream713335" not in str(log)  # the session and model are left out
    assert decode_laststatus(None) is None
    odd = decode_laststatus("a;b;c;not a time")
    assert odd is not None
    assert odd["events"] == []


def other_entry(
    hass: HomeAssistant,
    domain: str,
    data: dict[str, object],
    *,
    loaded: bool = True,
    unique_id: str | None = None,
) -> MockConfigEntry:
    """Add an entry of another integration, as if it were running."""
    entry = MockConfigEntry(
        domain=domain, data=data, title=f"{domain} TV", unique_id=unique_id
    )
    entry.add_to_hass(hass)
    if loaded:
        entry.mock_state(hass, ConfigEntryState.LOADED)
    return entry


@pytest.fixture(autouse=True)
def _unload_pretend_entries(hass: HomeAssistant) -> Iterator[None]:
    """Those entries never ran: let the test harness skip unloading them."""
    yield
    for domain in OTHER_DOMAINS:
        for entry in hass.config_entries.async_entries(domain):
            entry.mock_state(hass, ConfigEntryState.NOT_LOADED)


async def test_other_entries_for_the_same_tv_are_found(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    other_entry(hass, "samsungtv", {"host": HOST, "mac": MAC})
    other_entry(hass, "samsungtv_smart", {"host": "192.168.1.99"})  # another TV
    other_entry(hass, "localthings", {"devices": [{"ip": HOST}]})
    # SmartThings has one entry per account: only a device's MAC links it.
    st = other_entry(hass, "smartthings", {"token": "x"})
    dr.async_get(hass).async_get_or_create(
        config_entry_id=st.entry_id,
        connections={(dr.CONNECTION_NETWORK_MAC, MAC.upper())},
        name="Living room TV",
    )
    other_entry(hass, "samsungtv", {}, loaded=False, unique_id=UUID)

    found = find_conflicts(hass, setup_entry, TV_INFO)

    assert {(c.domain, c.matched_by) for c in found} == {
        ("samsungtv", "host"),
        ("localthings", "host"),
        ("smartthings", "device MAC"),
        ("samsungtv", "UUID"),
    }
    by_state = {(c.domain, c.matched_by): c.active for c in found}
    assert by_state[("samsungtv", "UUID")] is False  # not loaded


def _issue_ids(hass: HomeAssistant) -> set[str]:
    return {i for d, i in ir.async_get(hass).issues if d == DOMAIN}


async def test_repairs_only_for_a_real_conflict(
    hass: HomeAssistant,
    ocf_entry: MockConfigEntry,
) -> None:
    smartthings = other_entry(hass, "smartthings", {"host": HOST})
    other_entry(hass, "localthings", {"host": HOST}, loaded=False)  # not running
    other_entry(hass, "samsungtv", {"host": HOST})  # diagnostics only
    other_entry(hass, "samsungtv_smart", {"host": HOST})
    async_check_conflicts(hass)
    mine = f"{ISSUE_OCF_CONFLICT}_{ocf_entry.entry_id}_smartthings"
    assert _issue_ids(hass) == {mine}
    issue = ir.async_get(hass).async_get_issue(DOMAIN, mine)
    assert issue is not None
    assert issue.translation_placeholders == {
        "name": ocf_entry.title,
        "other": "SmartThings",
    }
    assert not issue.is_fixable

    # A dismissed repair stays dismissed when the check runs again.
    ir.async_ignore_issue(hass, DOMAIN, mine, True)
    async_check_conflicts(hass)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, mine)
    assert issue is not None
    assert issue.dismissed_version is not None

    # Gone when the other entry stops running, back when it runs again.
    smartthings.mock_state(hass, ConfigEntryState.NOT_LOADED)
    async_check_conflicts(hass)
    assert _issue_ids(hass) == set()
    smartthings.mock_state(hass, ConfigEntryState.LOADED)
    async_check_conflicts(hass)
    assert _issue_ids(hass) == {mine}
    # Nothing at all once local control is off.
    hass.config_entries.async_update_entry(ocf_entry, options={CONF_OCF: False})
    await hass.async_block_till_done()
    async_check_conflicts(hass)
    assert _issue_ids(hass) == set()


async def test_repair_for_a_2020_frame_with_local_control(
    hass: HomeAssistant,
    ocf_entry: MockConfigEntry,
    mock_tv: MagicMock,
) -> None:
    async_check_conflicts(hass)
    assert _issue_ids(hass) == set()  # a 2023 QLED
    coordinator = ocf_entry.runtime_data.coordinator
    mock_tv.device_info.return_value = replace(
        TV_INFO, frame_tv=True, year=2020, model_code="20_NIKEM_FRAME"
    )
    await coordinator.async_refresh()
    async_check_conflicts(hass)
    frame = f"{ISSUE_OCF_FRAME}_{ocf_entry.entry_id}"
    assert _issue_ids(hass) == {frame}
    issue = ir.async_get(hass).async_get_issue(DOMAIN, frame)
    assert issue is not None
    assert issue.translation_placeholders == {"name": ocf_entry.title}

    # The entry reloading (not loaded for a moment) must not drop the repair, or a
    # dismissal would be lost.
    ocf_entry.mock_state(hass, ConfigEntryState.SETUP_IN_PROGRESS)
    async_check_conflicts(hass)
    assert _issue_ids(hass) == {frame}
    ocf_entry.mock_state(hass, ConfigEntryState.LOADED)


async def test_another_app_appearing_raises_the_repair_by_itself(
    hass: HomeAssistant,
    ocf_entry: MockConfigEntry,
) -> None:
    assert _issue_ids(hass) == set()
    other_entry(hass, "localthings", {"ip": HOST})  # its state change is signalled
    await hass.async_block_till_done()
    assert _issue_ids(hass) == {
        f"{ISSUE_OCF_CONFLICT}_{ocf_entry.entry_id}_localthings"
    }


async def test_entry_removal_removes_its_repairs(
    hass: HomeAssistant,
    ocf_entry: MockConfigEntry,
) -> None:
    other_entry(hass, "smartthings", {"host": HOST})
    async_check_conflicts(hass)
    assert len(_issue_ids(hass)) == 1
    await hass.config_entries.async_remove(ocf_entry.entry_id)
    await hass.async_block_till_done()
    assert _issue_ids(hass) == set()
