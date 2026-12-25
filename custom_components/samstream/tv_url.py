"""The address the Samstream TV app uses to reach Home Assistant (#58).

Normally Home Assistant's internal URL. A user who keeps that on HTTP can give
the TV app an HTTPS address of its own: their reverse proxy, their certificate.
Samstream runs no HTTPS server and makes no certificates. The corner box, which
the notifier draws, and everything else stay on the internal URL.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import get_url

from .const import CONF_TV_URL

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry


def parse_tv_url(text: str) -> str | None:
    """Return `https://host[:port]` from what was typed, or None if it is not one."""
    try:
        parts = urlsplit(text.strip())
        port = parts.port
    except ValueError:
        return None
    if (
        parts.scheme != "https"
        or not parts.hostname
        or "@" in parts.netloc
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
        or port == 0
    ):
        return None
    return f"https://{parts.netloc}"


def tv_base_url(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """Return the TV's address for Home Assistant (NoURLAvailableError if none)."""
    if url := entry.options.get(CONF_TV_URL):
        return str(url)
    return get_url(hass, allow_external=False, allow_cloud=False)
