"""A button on the full-screen camera that asks Home Assistant to act (#55).

`play_stream` with `button` puts a button on the TV. Pressing and confirming it
fires the `samstream_action` event; the user's own automation does the rest.

The TV never names what happens. It only sends back the one-time key of the
button Home Assistant put on screen (and the PIN, when one is set). The key:

- works once, and only while its camera is still the latest command to that TV,
- expires after `BUTTON_MAX_SECONDS` at the latest,
- is accepted only from the TV's own address, with its secret (tv_peer.py).

The PIN stays in Home Assistant: the TV is only told to ask for one.
"""

from __future__ import annotations

import json
import logging
import secrets
import time
from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

from aiohttp import web
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.http import KEY_HASS, HomeAssistantView

from .const import CONF_TV_SECRET, DOMAIN
from .tv_peer import async_from_tv
from .tv_session import BUTTON_OFFERS, current_command

if TYPE_CHECKING:
    from . import SamstreamConfigEntry

_LOGGER = logging.getLogger(__name__)

EVENT_ACTION = f"{DOMAIN}_action"
BUTTON_MAX_SECONDS = 120
# This many wrong PINs within the window and the TV's buttons stop taking any.
PIN_TRIES = 5
PIN_WINDOW = 600.0
_MAX_BODY = 512
_WRONG = f"{DOMAIN}_button_wrong_pins"
_CORS = {"Access-Control-Allow-Origin": "*"}


@dataclass(frozen=True)
class ButtonSpec:
    """The button one `play_stream` call asked for."""

    label: str
    action: str
    confirm: str | None
    pin: str | None


def button_spec(
    label: str | None, action: str | None, confirm: str | None, pin: str | None
) -> ButtonSpec | None:
    """Return the asked-for button, or None; refuse half of one."""
    if label is not None and action is not None:
        return ButtonSpec(label, action, confirm, pin)
    if label or action or confirm or pin:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="button_incomplete"
        )
    return None


@dataclass
class ButtonOffer:
    """The button on one TV's screen, and what to say when it is confirmed."""

    token: str
    pin: str | None
    expires: float
    event: dict[str, Any]


def offer_button(
    hass: HomeAssistant,
    entry: SamstreamConfigEntry,
    spec: ButtonSpec,
    seconds: int,
    event: dict[str, Any],
) -> dict[str, Any]:
    """Arm a button and return what the TV needs to draw it."""
    token = secrets.token_urlsafe(24)
    offers: dict[str, ButtonOffer] = hass.data.setdefault(BUTTON_OFFERS, {})
    offers[entry.entry_id] = ButtonOffer(
        token, spec.pin, time.monotonic() + seconds, dict(event)
    )
    return {
        "label": spec.label,
        "confirm": spec.confirm or "",
        "pin": spec.pin is not None,
        "token": token,
        "seconds": seconds,
    }


def press(
    hass: HomeAssistant, entry: SamstreamConfigEntry, token: str, pin: str
) -> str:
    """Check a confirmed press and fire the event: `ok`, or why not.

    Synchronous on purpose: nothing can run between the check and the removal,
    so two requests can never both use one button.
    """
    offers: dict[str, ButtonOffer] = hass.data.get(BUTTON_OFFERS, {})
    offer = offers.get(entry.entry_id)
    command = current_command(hass, entry) or {}
    now = time.monotonic()
    if (
        offer is None
        or now > offer.expires
        or (command.get("button") or {}).get("token") != offer.token
        or not secrets.compare_digest(offer.token.encode(), token.encode())
    ):
        return "expired"
    if offer.pin is not None:
        wrong: dict[str, list[float]] = hass.data.setdefault(_WRONG, {})
        recent = [at for at in wrong.get(entry.entry_id, []) if now - at < PIN_WINDOW]
        wrong[entry.entry_id] = recent
        if len(recent) >= PIN_TRIES:
            return "locked"
        if not secrets.compare_digest(offer.pin.encode(), pin.encode()):
            recent.append(now)
            _LOGGER.warning("Wrong PIN for the camera button on %s", entry.title)
            return "locked" if len(recent) >= PIN_TRIES else "wrong_pin"
    del offers[entry.entry_id]
    # A message sent later re-sends the command: without the used button.
    command.pop("button", None)
    hass.bus.async_fire(EVENT_ACTION, offer.event)
    return "ok"


class SamstreamTvPressView(HomeAssistantView):
    """POST /api/samstream/tv/{secret}/press, for the TV owning the secret only."""

    url = "/api/samstream/tv/{secret}/press"
    name = "api:samstream:tv_press"
    # No HA login on the TV: the secret, the TV's address and the key decide.
    requires_auth = False

    async def post(self, request: web.Request, secret: str) -> web.Response:
        """Take `{"token": ..., "pin": ...}`, sent as text (no CORS preflight)."""
        hass = request.app[KEY_HASS]
        for entry in hass.config_entries.async_entries(DOMAIN):
            known = entry.data.get(CONF_TV_SECRET)
            if not known or not secrets.compare_digest(str(known), secret):
                continue
            if not await async_from_tv(hass, request, entry):
                break
            length = request.content_length
            if length is None or length > _MAX_BODY:
                return self._bad_request()
            try:
                body = json.loads(await request.read())
                token, pin = body["token"], body.get("pin", "")
            except ValueError, TypeError, KeyError, AttributeError:
                return self._bad_request()
            if not isinstance(token, str) or not isinstance(pin, str):
                return self._bad_request()
            return self.json({"result": press(hass, entry, token, pin)}, headers=_CORS)
        return self.json_message("Unknown TV", HTTPStatus.NOT_FOUND, headers=_CORS)

    def _bad_request(self) -> web.Response:
        return self.json_message("Bad request", HTTPStatus.BAD_REQUEST, headers=_CORS)
