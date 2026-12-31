"""Settings the Samstream TV app pulls from Home Assistant when it starts.

At install HA writes `samstream.json` into the package (its URL and a per-TV
secret). On every start the app asks this view for the current settings, so a
change in HA applies the next time Samstream opens, without reinstalling.
"""

from __future__ import annotations

import io
import json
import logging
import secrets
import zipfile
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

from aiohttp import web
from homeassistant.components.camera import async_get_stream_source
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.http import KEY_HASS, HomeAssistantView
from homeassistant.helpers.network import NoURLAvailableError
from homeassistant.helpers.start import async_at_started

from .const import (
    CONF_CAMERAS,
    CONF_LANGUAGE,
    CONF_THEME,
    CONF_TV_SECRET,
    DEFAULT_LANGUAGE,
    DEFAULT_THEME,
    DOMAIN,
)
from .stream_relay import async_publish_stream, camera_input_options, tv_stream_url
from .tv_peer import async_from_tv
from .tv_url import tv_base_url

if TYPE_CHECKING:
    from . import SamstreamConfigEntry

_LOGGER = logging.getLogger(__name__)

PACKAGE_SETTINGS_FILE = "samstream.json"
# The app is a file:// page on the TV; let it read the answer.
_CORS = {"Access-Control-Allow-Origin": "*"}


def ensure_tv_secret(hass: HomeAssistant, entry: SamstreamConfigEntry) -> str:
    """Return this TV's secret, creating it on first use."""
    if secret := entry.data.get(CONF_TV_SECRET):
        return str(secret)
    secret = secrets.token_urlsafe(24)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_TV_SECRET: secret}
    )
    return secret


async def async_resolve_cameras(
    hass: HomeAssistant, entry: SamstreamConfigEntry
) -> list[dict[str, str]]:
    """Resolve and record the configured cameras; return the TV's list.

    Run once at setup (and on reload, e.g. after the Cameras option changes),
    not per-request: `/settings` and `/session` are polled constantly, and
    re-resolving every configured camera's stream source on every poll would
    be pure overhead. The result is cached on `entry.runtime_data.cameras`.

    In the configured order, so Left/Right on the TV cycles through them even
    before any `play_stream` automation has run. A camera that has gone (removed,
    renamed) or whose stream can't be resolved right now is skipped, not fatal.
    """
    cameras = entry.options.get(CONF_CAMERAS, [])
    if not cameras:
        return []
    ensure_tv_secret(hass, entry)  # tv_stream_url needs it; not guaranteed yet
    streams: list[dict[str, str]] = []
    for camera in cameras:
        state = hass.states.get(camera)
        try:
            source = await async_get_stream_source(hass, camera)
            if not source:
                _LOGGER.debug("Camera list: %s has no stream source", camera)
                continue
            name = await async_publish_stream(
                hass, entry, source, camera_input_options(hass, camera), camera
            )
            url = tv_stream_url(hass, entry, name)
        except Exception as err:  # noqa: BLE001 - one bad camera must not break the rest
            _LOGGER.debug("Camera list: skipping %s (%s)", camera, err)
            continue
        streams.append(
            {
                "label": state.name if state else camera,
                "url": url,
                "type": "mse",
            }
        )
    return streams


@callback
def async_watch_cameras(
    hass: HomeAssistant, entry: SamstreamConfigEntry
) -> CALLBACK_TYPE:
    """Resolve the list again when a camera was not ready at setup (#71).

    Another integration (Frigate) can load after this one, which left the TV with
    no cameras until a reload. Tried again once Home Assistant has started, and
    whenever a configured camera comes back.
    """
    configured = entry.options.get(CONF_CAMERAS, [])

    async def _refresh(_: object = None) -> None:
        if len(entry.runtime_data.cameras) >= len(configured):
            return
        streams = await async_resolve_cameras(hass, entry)
        # Two cameras can come back at once; never swap in the shorter answer.
        if len(streams) > len(entry.runtime_data.cameras):
            entry.runtime_data.cameras = streams

    @callback
    def _camera_changed(event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        gone = (STATE_UNAVAILABLE, STATE_UNKNOWN)
        if new is None or new.state in gone:
            return
        if old is None or old.state in gone:
            entry.async_create_task(hass, _refresh())

    cancels = [async_at_started(hass, _refresh)]
    if configured:
        cancels.append(
            async_track_state_change_event(hass, configured, _camera_changed)
        )

    @callback
    def _cancel() -> None:
        for cancel in cancels:
            cancel()

    return _cancel


def tv_settings(entry: SamstreamConfigEntry) -> dict[str, Any]:
    """Return what the TV app applies: UI language, theme, and its camera list."""
    return {
        "language": entry.options.get(CONF_LANGUAGE, DEFAULT_LANGUAGE),
        "theme": entry.options.get(CONF_THEME, DEFAULT_THEME),
        "cameras": entry.runtime_data.cameras if entry.runtime_data else [],
    }


def package_settings(
    hass: HomeAssistant, entry: SamstreamConfigEntry
) -> dict[str, object]:
    """Build `samstream.json`: HA URL, TV secret, current settings (event loop)."""
    try:
        ha_url = tv_base_url(hass, entry)
    except NoURLAvailableError:
        ha_url = ""
    return {
        "ha_url": ha_url,
        "tv_secret": ensure_tv_secret(hass, entry),
        "settings": tv_settings(entry),
    }


def add_package_settings(wgt: bytes, payload: dict[str, object]) -> bytes:
    """Return the package with `samstream.json` added or replaced (blocking)."""
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(wgt)) as source,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target,
    ):
        for item in source.infolist():
            if item.filename != PACKAGE_SETTINGS_FILE:
                target.writestr(item, source.read(item))
        target.writestr(PACKAGE_SETTINGS_FILE, json.dumps(payload))
    return out.getvalue()


class SamstreamTvSettingsView(HomeAssistantView):
    """GET /api/samstream/tv/{secret}/settings, for the TV owning the secret only.

    Answered only when the request comes straight from that TV (tv_peer.py).
    """

    url = "/api/samstream/tv/{secret}/settings"
    name = "api:samstream:tv_settings"
    # The TV app has no HA token; the per-TV secret from its package is the credential.
    requires_auth = False

    async def get(self, request: web.Request, secret: str) -> web.Response:
        """Return the settings for the TV that owns this secret."""
        hass = request.app[KEY_HASS]
        for entry in hass.config_entries.async_entries(DOMAIN):
            known = entry.data.get(CONF_TV_SECRET)
            if known and secrets.compare_digest(str(known), secret):
                if not await async_from_tv(hass, request, entry):
                    break
                return self.json(tv_settings(entry), headers=_CORS)
        return self.json_message("Unknown TV", HTTPStatus.NOT_FOUND, headers=_CORS)
