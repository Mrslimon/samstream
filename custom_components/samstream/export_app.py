"""The TV app as a download, for people who install it with another tool (#47).

A TV whose Developer Mode host is 127.0.0.1 (TV-Store) cannot be reached over
sdb. The download is the bundled app with this TV's `samstream.json` added and
no signature: the other tool signs it. The package carries the TV's secret, so
only an admin can ask for it and the link is signed and expires.
"""

from __future__ import annotations

import contextlib
import secrets
import time
from dataclasses import dataclass
from datetime import timedelta
from http import HTTPStatus

from aiohttp import web
from homeassistant.components import persistent_notification
from homeassistant.components.http.auth import async_sign_path
from homeassistant.core import HomeAssistant
from homeassistant.helpers.http import KEY_HASS, HomeAssistantView

from .const import DOMAIN
from .installer import BUNDLED_LEGACY_PACKAGE, BUNDLED_PACKAGE
from .tv_settings import add_package_settings

FILE_NAME = "Samstream.wgt"
LINK_LIFETIME = timedelta(hours=1)
DATA_EXPORTS = f"{DOMAIN}_exports"


@dataclass(frozen=True, slots=True)
class _Export:
    payload: dict[str, object]
    legacy: bool
    expires: float


def build_export(payload: dict[str, object], *, legacy: bool) -> bytes:
    """Return the bundled app with `payload` as its settings file (blocking)."""
    package = BUNDLED_LEGACY_PACKAGE if legacy else BUNDLED_PACKAGE
    return add_package_settings(package.read_bytes(), payload)


def async_offer_export(
    hass: HomeAssistant, payload: dict[str, object], name: str, *, legacy: bool
) -> str:
    """Return a signed, expiring download link and show it as a notification."""
    exports: dict[str, _Export] = hass.data.setdefault(DATA_EXPORTS, {})
    now = time.monotonic()
    for stale in [key for key, item in exports.items() if item.expires < now]:
        del exports[stale]
    key = secrets.token_urlsafe(16)
    exports[key] = _Export(payload, legacy, now + LINK_LIFETIME.total_seconds())
    url = f"/api/samstream/export/{key}/{FILE_NAME}"
    # Without auth set up (tests) the link just needs a login.
    with contextlib.suppress(KeyError):
        url = async_sign_path(hass, url, LINK_LIFETIME)
    persistent_notification.async_create(
        hass,
        f"[Download {FILE_NAME}]({url}) for {name} (the link works for one hour). "
        "It is not signed: sign and install it with your own tool. It holds this "
        "TV's Samstream secret, so do not share it.",
        title="Samstream app",
        notification_id=f"{DOMAIN}_export",
    )
    return url


class SamstreamExportView(HomeAssistantView):
    """Serve one exported TV app (signed link, logged-in user)."""

    url = "/api/samstream/export/{key}/Samstream.wgt"
    name = "api:samstream:export"
    requires_auth = True

    async def get(self, request: web.Request, key: str) -> web.Response:
        """Return the package."""
        hass = request.app[KEY_HASS]
        item = hass.data.get(DATA_EXPORTS, {}).get(key)
        if item is None or item.expires < time.monotonic():
            return self.json_message("Link expired", HTTPStatus.NOT_FOUND)
        body = await hass.async_add_executor_job(
            lambda: build_export(item.payload, legacy=item.legacy)
        )
        return web.Response(
            body=body,
            content_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{FILE_NAME}"',
                "Cache-Control": "no-store",
            },
        )
