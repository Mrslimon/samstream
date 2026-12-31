"""A button on the full-screen camera that asks Home Assistant to act (#55).

`play_stream` with `button` puts a button on the TV. Pressing and confirming it
fires the `samstream_action` event; the user's own automation does the rest.

With `corner: true` the button starts on the corner box (experimental). OK there
only asks Home Assistant to open the camera full screen, with the same button:
nothing is fired from the corner box. With `button_in_corner: true` (opt-in)
it is instead: OK, then OK again, fires the event from the box itself, which
then closes. A PIN cannot be typed there, so the two are refused together.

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
from collections.abc import Callable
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
# One-off addresses of corner boxes waiting for OK: token -> CornerOffer.
CORNER_OFFERS = f"{DOMAIN}_corner_buttons"
_CORS = {"Access-Control-Allow-Origin": "*"}


@dataclass(frozen=True)
class ButtonSpec:
    """The button one `play_stream` call asked for."""

    label: str
    action: str
    confirm: str | None
    pin: str | None
    https_only: bool = False
    close: bool = False
    in_corner: bool = False


def button_spec(  # noqa: PLR0913 - one argument per action field
    label: str | None,
    action: str | None,
    confirm: str | None,
    pin: str | None,
    *,
    https_only: bool = False,
    close: bool = False,
    in_corner: bool = False,
) -> ButtonSpec | None:
    """Return the asked-for button, or None; refuse half of one."""
    if label is not None and action is not None:
        return ButtonSpec(label, action, confirm, pin, https_only, close, in_corner)
    if label or action or confirm or pin or https_only or close or in_corner:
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
    https_only: bool = False
    # Run after a confirmed press (`button_close`).
    confirmed: Callable[[], None] | None = None


@dataclass
class CornerOffer:
    """A corner box waiting for OK; `open` shows its camera full screen."""

    entry_id: str
    expires: float
    open: Callable[[], bool]
    https_only: bool = False


def offer_corner(
    hass: HomeAssistant,
    entry: SamstreamConfigEntry,
    seconds: int,
    on_ok: Callable[[], bool],
    *,
    https_only: bool = False,
) -> str:
    """Return the one-off key of a corner box's button."""
    offers: dict[str, CornerOffer] = hass.data.setdefault(CORNER_OFFERS, {})
    now = time.monotonic()
    for token, old in list(offers.items()):
        if old.entry_id == entry.entry_id or now > old.expires:
            del offers[token]
    token = secrets.token_urlsafe(24)
    offers[token] = CornerOffer(entry.entry_id, now + seconds, on_ok, https_only)
    return token


def offer_button(  # noqa: PLR0913, PLR0917 - what one button is made of
    hass: HomeAssistant,
    entry: SamstreamConfigEntry,
    spec: ButtonSpec,
    seconds: int,
    event: dict[str, Any],
    confirmed: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Arm a button and return what the TV needs to draw it."""
    token = secrets.token_urlsafe(24)
    offers: dict[str, ButtonOffer] = hass.data.setdefault(BUTTON_OFFERS, {})
    offers[entry.entry_id] = ButtonOffer(
        token,
        spec.pin,
        time.monotonic() + seconds,
        dict(event),
        spec.https_only,
        confirmed,
    )
    return {
        "label": spec.label,
        "confirm": spec.confirm or "",
        "pin": spec.pin is not None,
        "token": token,
        "seconds": seconds,
    }


def press(
    hass: HomeAssistant,
    entry: SamstreamConfigEntry,
    token: str,
    pin: str,
    *,
    secure: bool = False,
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
    if offer.https_only and not secure:
        _LOGGER.warning(
            "Refused the camera button on %s: it asks for HTTPS only, and the "
            "press came over plain HTTP. Install the Samstream app again after "
            "changing the internal URL",
            entry.title,
        )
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
    if offer.confirmed:
        offer.confirmed()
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
            result = press(hass, entry, token, pin, secure=request.secure)
            return self.json({"result": result}, headers=_CORS)
        return self.json_message("Unknown TV", HTTPStatus.NOT_FOUND, headers=_CORS)

    def _bad_request(self) -> web.Response:
        return self.json_message("Bad request", HTTPStatus.BAD_REQUEST, headers=_CORS)


class SamstreamCornerButtonView(HomeAssistantView):
    """POST /api/samstream/select/{token}: OK was pressed on a corner box.

    Opens the camera full screen, or with `button_in_corner` fires the event
    (the notifier only posts after the second OK).
    """

    url = "/api/samstream/select/{token}"
    name = "api:samstream:corner_button"
    # No HA login on the TV: the one-off key and the TV's address decide.
    requires_auth = False

    async def post(self, request: web.Request, token: str) -> web.Response:
        """Do what the box's button is for, once."""
        hass = request.app[KEY_HASS]
        offers: dict[str, CornerOffer] = hass.data.get(CORNER_OFFERS, {})
        offer = offers.get(token)
        entry = hass.config_entries.async_get_entry(offer.entry_id) if offer else None
        if (
            offer is None
            or entry is None
            or not await async_from_tv(hass, request, entry)
            or (offer.https_only and not request.secure)
            # Taken only now: nothing can run between this and the call below.
            or offers.pop(token, None) is None
            or time.monotonic() > offer.expires
            or not offer.open()
        ):
            return self.json_message("Unknown button", HTTPStatus.NOT_FOUND)
        return self.json({"result": "ok"})
