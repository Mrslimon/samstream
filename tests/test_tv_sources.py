"""The TV's own input names (`get.extsources`) as sources, and the wheel."""

from unittest.mock import MagicMock

import pytest
from aiosamstream import SamstreamError, SamstreamTimeoutError, TvSource
from homeassistant.components.media_player import ATTR_INPUT_SOURCE
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant

from custom_components.samstream.const import DOMAIN
from custom_components.samstream.coordinator import SOURCES_MAX_FAILURES

TV = "media_player.65_neo_qled_8k"
PC = TvSource("s/source.layer.hdmi@HDMI1", "PC", current=True, powered=True)
LIVE = TvSource("s/source.layer.tv@TV", "TV", current=False, powered=False)


async def _setup(
    hass: HomeAssistant, entry: object, tv: MagicMock, sources: tuple[TvSource, ...]
) -> None:
    tv.read_sources.return_value = sources
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_sources_listed_under_the_names_the_tv_shows(
    hass: HomeAssistant, mock_entry: object, mock_tv: MagicMock
) -> None:
    await _setup(hass, mock_entry, mock_tv, (LIVE, PC))
    listed = hass.states.get(TV).attributes["source_list"]
    assert "PC" in listed
    assert "HDMI 2" not in listed  # the fixed guess list is gone


async def test_select_a_listed_source_launches_it(
    hass: HomeAssistant, mock_entry: object, mock_tv: MagicMock
) -> None:
    await _setup(hass, mock_entry, mock_tv, (LIVE, PC))
    await hass.services.async_call(
        "media_player",
        "select_source",
        {ATTR_ENTITY_ID: TV, ATTR_INPUT_SOURCE: "pc"},
        blocking=True,
    )
    mock_tv.launch_source.assert_awaited_once_with("s/source.layer.hdmi@HDMI1")
    mock_tv.send_keys.assert_not_called()


async def test_unreadable_names_keep_the_fixed_list(
    hass: HomeAssistant, mock_entry: object, mock_tv: MagicMock
) -> None:
    mock_tv.read_sources.side_effect = SamstreamError("no")
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert "HDMI 1" in hass.states.get(TV).attributes["source_list"]
    await hass.services.async_call(
        "media_player",
        "select_source",
        {ATTR_ENTITY_ID: TV, ATTR_INPUT_SOURCE: "HDMI1"},
        blocking=True,
    )
    mock_tv.send_keys.assert_awaited_once_with(["KEY_HDMI1"])


async def test_a_tv_that_never_answers_is_asked_only_a_few_times(
    hass: HomeAssistant, mock_entry: object, mock_tv: MagicMock
) -> None:
    """Each ask can put an Allow pop-up on a TV that lost its pairing (#33, #11)."""
    mock_tv.read_sources.side_effect = SamstreamError("no")
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = mock_entry.runtime_data.coordinator
    assert mock_tv.read_sources.await_count == 1
    for _ in range(SOURCES_MAX_FAILURES + 3):  # TV off and on again, and again
        coordinator._sources_tried_at = 0.0  # noqa: SLF001
        await coordinator._async_update_data()  # noqa: SLF001
        await hass.async_block_till_done()
    assert mock_tv.read_sources.await_count <= SOURCES_MAX_FAILURES
    # The Sources button still asks, and a good answer starts it all again.
    mock_tv.read_sources.side_effect = None
    mock_tv.read_sources.return_value = (PC,)
    assert await coordinator.async_refresh_sources() == (PC,)


@pytest.mark.usefixtures("setup_entry")
async def test_scroll_turns_the_wheel(hass: HomeAssistant, mock_tv: MagicMock) -> None:
    await hass.services.async_call(
        DOMAIN,
        "pointer",
        {ATTR_ENTITY_ID: TV, "scroll": "down", "scroll_steps": 3},
        blocking=True,
    )
    mock_tv.scroll.assert_awaited_once_with("down", 3)
    mock_tv.move_pointer.assert_not_called()


async def test_no_answer_is_remembered_across_restarts(
    hass: HomeAssistant, mock_entry: object, mock_tv: MagicMock
) -> None:
    """Each unanswered read can leave an Allow prompt on the TV (#45)."""
    mock_tv.read_sources.side_effect = SamstreamTimeoutError("never ready")
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    for _ in range(SOURCES_MAX_FAILURES + 2):
        assert await hass.config_entries.async_reload(mock_entry.entry_id)
        await hass.async_block_till_done()
    assert mock_tv.read_sources.await_count == SOURCES_MAX_FAILURES


async def test_input_names_can_be_left_alone(
    hass: HomeAssistant, mock_entry: object, mock_tv: MagicMock
) -> None:
    hass.config_entries.async_update_entry(mock_entry, options={"input_names": False})
    await _setup(hass, mock_entry, mock_tv, (PC,))
    mock_tv.read_sources.assert_not_called()
