"""Other Home Assistant entries that talk to the same TV, and repairs about them (#12).

A TV accepts one SmartThings link, and Samstream's local control uses it. When
the SmartThings or LocalThings integration also holds an entry for the same TV,
the two fight over it. The Samsung TV integrations (`samsungtv`,
`samsungtv_smart`) only use the TV's remote API, so they are listed in the
diagnostics for a bug report and never raise a repair.

Matching is by what an entry stores (the TV's address, MAC or UUID) and, for
integrations whose entries are per account, by the MAC on their devices.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from aiosamstream import DeviceInfo
from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryState,
)
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_MODEL
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.start import async_at_started

from .const import (
    CONF_OCF,
    CONF_OCF_TOKEN,
    DOMAIN,
    ISSUE_OCF_CONFLICT,
    ISSUE_OCF_FRAME,
)

if TYPE_CHECKING:
    from . import SamstreamConfigEntry

_LOGGER = logging.getLogger(__name__)

# The integrations that can hold an entry for the same TV, and how a repair names
# them. Only the first two share the TV's SmartThings link.
LINK_DOMAINS: dict[str, str] = {
    "localthings": "LocalThings",
    "smartthings": "SmartThings",
}
OTHER_DOMAINS: dict[str, str] = {
    **LINK_DOMAINS,
    "samsungtv": "Samsung TV",
    "samsungtv_smart": "SamsungTV Smart",
}

DATA_CONFLICTS = f"{DOMAIN}_conflicts"

# `QE50LS03TASXXN`: the letter after LS03 is the year (T 2020, A 2021, B 2022).
_FRAME_NAME = re.compile(r"^[A-Z]{2}\d{2}LS03([TA])")
_MAC_TEXT = re.compile(r"(?:[0-9a-f]{2}[:\-]?){5}[0-9a-f]{2}")


@dataclass(frozen=True)
class Conflict:
    """Another entry that matches this TV, and why."""

    domain: str
    title: str
    entry_id: str
    matched_by: str  # "host", "MAC", "UUID" or "device MAC"
    state: str  # the other entry's state: "loaded", "not_loaded", ...
    disabled: bool

    @property
    def active(self) -> bool:
        """Whether the other entry is on and connected, so it can fight us."""
        return not self.disabled and self.state == ConfigEntryState.LOADED.value


@dataclass(frozen=True)
class TvIdentity:
    """What identifies one TV in other integrations' data."""

    host: str | None
    macs: frozenset[str]  # bare lower-case hex, no separators
    uuid: str | None


def _mac_digits(text: str) -> str | None:
    """Return a MAC as bare lower-case hex, or None if it is not one."""
    low = text.strip().lower()
    if _MAC_TEXT.fullmatch(low):
        return re.sub(r"[^0-9a-f]", "", low)
    return None


def _strings(value: Any, depth: int = 0) -> Iterator[str]:
    """Every string in nested entry data (a bounded walk)."""
    if isinstance(value, str):
        yield value
    elif depth < 4 and isinstance(value, dict):  # noqa: PLR2004
        for item in value.values():
            yield from _strings(item, depth + 1)
    elif depth < 4 and isinstance(value, list | tuple):  # noqa: PLR2004
        for item in value:
            yield from _strings(item, depth + 1)


def identity_of(entry: ConfigEntry, info: DeviceInfo | None) -> TvIdentity:
    """Collect what names this Samstream entry's TV."""
    macs = {entry.data.get(CONF_MAC), info.mac if info else None}
    host = entry.data.get(CONF_HOST) or (info.ip if info else None)
    uuid = entry.unique_id or (info.uuid if info else None)
    return TvIdentity(
        host=str(host).lower() if host else None,
        macs=frozenset(d for m in macs if m and (d := _mac_digits(str(m)))),
        uuid=str(uuid).removeprefix("uuid:").lower() if uuid else None,
    )


def match_values(identity: TvIdentity, values: Iterable[str]) -> str | None:
    """Say how stored strings point at this TV: "host", "MAC", "UUID" or None."""
    host = (
        re.compile(rf"(?<![\w.-]){re.escape(identity.host)}(?![\w-]|\.\d)")
        if identity.host
        else None
    )
    for text in values:
        low = text.strip().lower()
        if not low:
            continue
        if digits := _mac_digits(low):
            if digits in identity.macs:
                return "MAC"
        elif identity.uuid and low.removeprefix("uuid:") == identity.uuid:
            return "UUID"
        if host is not None and host.search(low):
            return "host"
    return None


def _device_mac_match(
    hass: HomeAssistant, identity: TvIdentity, entry: ConfigEntry
) -> bool:
    """Whether a device of `entry` carries one of the TV's MAC addresses."""
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        for _kind, value in device.connections:
            if (digits := _mac_digits(value)) and digits in identity.macs:
                return True
    return False


def find_conflicts(
    hass: HomeAssistant, entry: ConfigEntry, info: DeviceInfo | None
) -> list[Conflict]:
    """List the other Samsung-related entries that match this TV."""
    identity = identity_of(entry, info)
    found: list[Conflict] = []
    for domain in OTHER_DOMAINS:
        for other in hass.config_entries.async_entries(domain):
            by = match_values(
                identity,
                (
                    *_strings(dict(other.data)),
                    *_strings(dict(other.options)),
                    *([other.unique_id] if other.unique_id else []),
                ),
            )
            if by is None and _device_mac_match(hass, identity, other):
                by = "device MAC"
            if by is not None:
                found.append(
                    Conflict(
                        domain,
                        other.title,
                        other.entry_id,
                        by,
                        other.state.value,
                        other.disabled_by is not None,
                    )
                )
    return found


def describe_conflicts(conflicts: Iterable[Conflict]) -> list[dict[str, Any]]:
    """List the conflicts for a diagnostics file (a title names the other entry)."""
    return [asdict(c) | {"active": c.active} for c in conflicts]


def is_sleepy_frame(info: DeviceInfo | None, model_name: str | None) -> bool:
    """Tell whether this is a 2020 or 2021 Frame (the ones behind #12).

    `info` is None while the TV has not answered since Home Assistant started
    (likely at night), so the model name stored at setup decides then.
    """
    if info is not None and info.year is not None:
        return info.frame_tv and info.year in (2020, 2021)
    return bool(model_name and _FRAME_NAME.match(model_name))


def entry_is_sleepy_frame(entry: ConfigEntry, info: DeviceInfo | None) -> bool:
    """Whether the entry's TV is a 2020 or 2021 Frame."""
    return is_sleepy_frame(info, entry.data.get(CONF_MODEL))


def _local_control_on(entry: ConfigEntry) -> bool:
    return bool(entry.options.get(CONF_OCF) and entry.data.get(CONF_OCF_TOKEN))


def wanted_issues(
    hass: HomeAssistant, entries: Iterable[SamstreamConfigEntry]
) -> tuple[dict[str, dict[str, str]], set[str]]:
    """Work out which repairs should exist.

    Returns (issue id -> translation placeholders and key, ids of entries that
    are being reloaded, whose repairs must be left as they are).
    """
    wanted: dict[str, dict[str, str]] = {}
    busy: set[str] = set()
    for entry in entries:
        if entry.state is not ConfigEntryState.LOADED:
            busy.add(entry.entry_id)
            continue
        if not _local_control_on(entry):
            continue
        data = getattr(entry, "runtime_data", None)
        coordinator = getattr(data, "coordinator", None)
        info = coordinator.data.info if coordinator and coordinator.data else None
        if entry_is_sleepy_frame(entry, info):
            wanted[f"{ISSUE_OCF_FRAME}_{entry.entry_id}"] = {
                "key": ISSUE_OCF_FRAME,
                "name": entry.title,
            }
        for conflict in find_conflicts(hass, entry, info):
            if conflict.domain in LINK_DOMAINS and conflict.active:
                wanted[f"{ISSUE_OCF_CONFLICT}_{entry.entry_id}_{conflict.domain}"] = {
                    "key": ISSUE_OCF_CONFLICT,
                    "name": entry.title,
                    "other": LINK_DOMAINS[conflict.domain],
                }
    return wanted, busy


@callback
def async_check_conflicts(hass: HomeAssistant) -> None:
    """Raise the repairs that are due, and remove those whose cause is gone.

    An issue that already exists is left alone, so a repair the user dismissed
    stays dismissed. Those of an entry that is reloading are not touched.
    """
    wanted, busy = wanted_issues(hass, hass.config_entries.async_entries(DOMAIN))
    registry = ir.async_get(hass)
    for issue_id, placeholders in wanted.items():
        if registry.async_get_issue(DOMAIN, issue_id) is not None:
            continue
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=placeholders["key"],
            translation_placeholders={
                k: v for k, v in placeholders.items() if k != "key"
            },
        )
    prefixes = (ISSUE_OCF_CONFLICT, ISSUE_OCF_FRAME)
    for domain, issue_id in list(registry.issues):
        if domain != DOMAIN or not issue_id.startswith(prefixes):
            continue
        if issue_id in wanted or any(f"_{entry_id}" in issue_id for entry_id in busy):
            continue
        ir.async_delete_issue(hass, DOMAIN, issue_id)


@callback
def async_forget_entry_issues(hass: HomeAssistant, entry_id: str) -> None:
    """Remove the repairs of a Samstream entry that was deleted."""
    registry = ir.async_get(hass)
    for domain, issue_id in list(registry.issues):
        if domain == DOMAIN and f"_{entry_id}" in issue_id:
            ir.async_delete_issue(hass, DOMAIN, issue_id)


@callback
def async_setup_conflicts(hass: HomeAssistant) -> None:
    """Start watching for conflicts (once per Home Assistant)."""
    if DATA_CONFLICTS in hass.data:
        return
    hass.data[DATA_CONFLICTS] = True

    @callback
    def _check() -> None:
        try:
            async_check_conflicts(hass)
        except Exception:  # a repair check must never break setup
            _LOGGER.debug("Conflict check failed", exc_info=True)

    @callback
    def _changed(_change: object, entry: ConfigEntry) -> None:
        if entry.domain == DOMAIN or entry.domain in OTHER_DOMAINS:
            _check()

    async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, _changed)
    async_at_started(hass, lambda _hass: _check())
