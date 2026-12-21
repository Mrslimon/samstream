"""The TV app as an unsigned download for other install tools (#47)."""

import io
import json
import zipfile
from unittest.mock import MagicMock

import pytest
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized

from custom_components.samstream.const import DOMAIN
from custom_components.samstream.export_app import DATA_EXPORTS, build_export

TV = "media_player.65_neo_qled_8k"


async def _export(hass: HomeAssistant, **kwargs: object) -> dict:
    return await hass.services.async_call(
        DOMAIN,
        "export_app",
        {"entity_id": TV},
        blocking=True,
        return_response=True,
        **kwargs,
    )


async def test_admin_gets_a_package_with_this_tvs_settings(
    hass: HomeAssistant, mock_entry: object, mock_tv: MagicMock
) -> None:
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    answer = await _export(hass)
    assert "/api/samstream/export/" in answer[TV]["url"]
    item = next(iter(hass.data[DATA_EXPORTS].values()))
    wgt = await hass.async_add_executor_job(
        lambda: build_export(item.payload, legacy=False)
    )
    with zipfile.ZipFile(io.BytesIO(wgt)) as package:
        names = package.namelist()
        assert json.loads(package.read("samstream.json"))["tv_secret"]
    assert "author-signature.xml" not in names


async def test_other_users_are_refused(
    hass: HomeAssistant,
    mock_entry: object,
    mock_tv: MagicMock,
    hass_read_only_user: object,
) -> None:
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    with pytest.raises(Unauthorized):
        await _export(hass, context=Context(user_id=hass_read_only_user.id))
    assert not hass.data.get(DATA_EXPORTS)
