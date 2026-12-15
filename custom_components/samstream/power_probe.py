"""TEMPORARY diagnostic for GitHub issue #32: a guided power on/off capture.

The action `samstream.power_probe` walks the user through turning the TV ON and
then OFF with its remote while this module records how the TV (and Samstream's
own view of it) behaves, then writes ONE JSON file with the raw series and a
short verdict. It is shipped once, in a special beta, and is meant to be deleted.

To remove it: delete this file and tests/test_power_probe.py, the
`async_setup_power_probe` call in `__init__.py`, the `power_probe` key in
`diagnostics.py`, and the `power_probe` entries in services.yaml, strings.json,
icons.json and translations/*.json.

Read-only by design. It never sends a key, a Wake-on-LAN packet or any command,
never starts pairing or onboarding, never writes the config entry, and sends
nothing over local control (OCF): only what that connection already holds in
memory is read. The 1-second series is three cheap connections a second (the
raw REST page, port 8002, port 9197) plus a name lookup and a read of the
local ARP table; everything heavier happens in four snapshots.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import hashlib
import ipaddress
import json
import logging
import os
import platform
import re
import secrets
import shutil
import socket
import struct
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import aiohttp
from aiosamstream import (
    SamstreamAuthError,
    SamstreamConnectionError,
    SamstreamError,
    SamstreamTimeoutError,
    SamsungTV,
)
from aiosamstream.upnp import RenderingControl
from homeassistant.components import persistent_notification
from homeassistant.components.media_player.const import DOMAIN as MEDIA_PLAYER_DOMAIN
from homeassistant.const import CONF_HOST, CONF_MAC, CONF_MODEL
from homeassistant.const import __version__ as HA_VERSION  # noqa: N812
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.helpers import service
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.system_info import async_get_system_info
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AUTO_UPDATE,
    CONF_FRAME_POWER,
    CONF_IP_CONTROL,
    CONF_IP_CONTROL_TOKEN,
    CONF_OCF,
    CONF_OCF_TOKEN,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_TV_SECRET,
    CONF_WOL_TARGET,
    DOMAIN,
)
from .coordinator import SamstreamCoordinator, _cause_text
from .notifier import async_notifier_alive, async_playback, async_post_native

if TYPE_CHECKING:
    from homeassistant.helpers.entity import Entity

    from . import SamstreamConfigEntry

_LOGGER = logging.getLogger(__name__)

DATA_RUNS = f"{DOMAIN}_power_probe"
FILE_PREFIX = "samstream_power_probe_"
FORMAT_VERSION = 1

REST_PORT = 8001
REST_TIMEOUT = 3.0
TCP_TIMEOUT = 2.0
DNS_TIMEOUT = 3.0
ARP_FILE = Path("/proc/net/arp")
# Ports tried in the snapshots only (one connection each, closed at once). 5353
# is UDP: a TCP connect there means nothing, so mDNS gets a real query instead.
SNAPSHOT_PORTS: dict[int, str] = {
    8001: "REST",
    8002: "remote channel (TLS)",
    9197: "UPnP renderer",
    9119: "",
    7676: "",
    8080: "DIAL",
    1515: "IP Control (2019 and older)",
    1516: "IP Control",
    55000: "legacy remote",
    26101: "sdb (Developer Mode)",
}
SERIES_PORTS = (8002, 9197)
UPNP_PORT = 9197
MDNS_PORT = 5353
SSDP_PORT = 1900
_SOAP_TRANSPORT = "urn:schemas-upnp-org:service:AVTransport:1"
_MAX_CAPTURE_BYTES = 8 * 1024 * 1024

TITLE = "Samstream power test"
STEP_ON = (
    "**Step 1 of 2: turn the TV ON.**\n\n"
    "Use the TV's own remote and press the power button. Wait until you can "
    "see a picture on the screen, then press nothing else. Samstream notices "
    "by itself and about 15 seconds later this message changes to step 2.\n\n"
    "If nothing seems to change, step 2 comes by itself after a few minutes."
)
STEP_OFF = (
    "**Step 2 of 2: turn the TV OFF.**\n\n"
    "Press the power button on the TV's remote once (a normal off). Then do "
    "not touch the TV, the remote or Home Assistant for about 6 minutes. "
    "Samstream is watching what the TV does. A message will tell you when it "
    "is finished."
)
TOAST_OFF = "Turn the TV OFF now with the remote, then do not touch anything."
_HOW_TO_SEND = (
    "How to send it:\n\n"
    "1. Open **Settings → Devices & services → Samstream**.\n"
    "2. Click the three dots (⋮) next to your TV and choose **Download "
    "diagnostics**. The file you get contains this test.\n"
    "3. Attach that file to the GitHub issue (#32).\n\n"
    "Or take the file named above from Home Assistant's `config` folder with "
    "File editor, Studio Code Server or the Samba share.\n\n"
    "It holds no passwords or tokens. Wi-Fi names, serial numbers and the "
    "last half of MAC addresses are hidden. The TV's name and model are in it."
)


@dataclass(frozen=True)
class Timing:
    """Every wait of one run, in seconds (tests pass small ones)."""

    tick_fast: float = 1.0
    tick_slow: float = 5.0
    tick_wait_on: float = 2.0
    fast_after: float = 60.0
    on_wait: float = 300.0
    on_wait_already_on: float = 120.0
    on_settle: float = 10.0
    off_detect_cap: float = 90.0
    off_series: float = 300.0
    off_cap: float = 360.0
    off_snapshot_after: float = 10.0
    ws_checkpoints: tuple[float, ...] = (30.0, 90.0, 180.0)
    ping_every: float = 5.0
    ssdp_every: float = 15.0
    overall: float = 1500.0
    poll: float = 0.5
    consecutive: int = 2


# --------------------------------------------------------------------------
# Pure parts: classification, series analysis, redaction, parsers.
# --------------------------------------------------------------------------

_UNREACHABLE = {errno.EHOSTUNREACH, errno.ENETUNREACH, 113, 101, 10065, 10051}


def classify_connect_error(err: BaseException | None) -> str:
    """Name why a connection failed: timeout, refused, unreachable, reset, ..."""
    hops = 0
    while err is not None and hops < 6:  # noqa: PLR2004
        if isinstance(err, TimeoutError):
            return "timeout"
        if isinstance(err, ConnectionRefusedError):
            return "refused"
        if isinstance(err, ConnectionResetError):
            return "reset"
        if isinstance(err, socket.gaierror):
            return "dns_error"
        if isinstance(err, OSError) and err.errno in _UNREACHABLE:
            return "unreachable"
        err = err.__cause__ or getattr(err, "os_error", None)
        hops += 1
    return "error"


def flatten(value: Any, prefix: str = "") -> dict[str, str]:
    """Flatten nested JSON into `a.b.c -> text` so two answers can be compared."""
    if isinstance(value, dict):
        out: dict[str, str] = {}
        for key, item in value.items():
            out.update(flatten(item, f"{prefix}.{key}" if prefix else str(key)))
        return out
    return {prefix: json.dumps(value, sort_keys=True, default=str)}


def changed_fields(previous: dict[str, str], current: dict[str, str]) -> dict[str, Any]:
    """Return what differs between two flattened answers (`None` = field gone)."""
    out: dict[str, Any] = {}
    for key in sorted(previous.keys() | current.keys()):
        if previous.get(key) != current.get(key):
            out[key] = current.get(key)
        if len(out) >= 20:  # noqa: PLR2004
            break
    return out


Sample = dict[str, Any]


def _rest_up(s: Sample) -> bool | None:
    rest = s.get("rest")
    return None if rest is None else bool(rest.get("ok"))


def _rest_on(s: Sample) -> bool | None:
    rest = s.get("rest")
    if rest is None:
        return None
    return bool(rest.get("ok")) and rest.get("power_state") in (None, "on")


def _tcp(port: int) -> Callable[[Sample], bool | None]:
    def channel(s: Sample) -> bool | None:
        probe = (s.get("tcp") or {}).get(str(port))
        return None if probe is None else probe.get("r") == "open"

    return channel


def _dns_up(s: Sample) -> bool | None:
    dns = s.get("dns")
    if dns is None or dns.get("literal") or dns.get("skipped"):
        return None
    return bool(dns.get("ok"))


def _arp_up(s: Sample) -> bool | None:
    arp = s.get("arp")
    if arp is None or arp.get("unavailable"):
        return None
    return bool(arp.get("complete"))


def _ping_up(s: Sample) -> bool | None:
    ping = s.get("ping")
    if ping is None or ping.get("unavailable"):
        return None
    return bool(ping.get("ok"))


def _ssdp_up(s: Sample) -> bool | None:
    ssdp = s.get("ssdp")
    return None if ssdp is None else (ssdp.get("replies") or 0) > 0


def _ocf_on(s: Sample) -> bool | None:
    ocf = s.get("ocf")
    if not ocf or ocf.get("power") is None:
        return None
    return bool(ocf["power"])


def _coord_on(s: Sample) -> bool | None:
    coord = s.get("coord")
    if not coord or coord.get("is_on") is None:
        return None
    return bool(coord["is_on"])


# Every channel the verdict follows: name -> up (True), down (False), no data (None).
CHANNELS: dict[str, Callable[[Sample], bool | None]] = {
    "rest_answers": _rest_up,
    "rest_says_on": _rest_on,
    "tcp_8002": _tcp(8002),
    "tcp_9197_upnp": _tcp(9197),
    "dns": _dns_up,
    "arp": _arp_up,
    "ping": _ping_up,
    "ssdp": _ssdp_up,
    "local_control_power_on": _ocf_on,
    "samstream_says_on": _coord_on,
}
_SUMMARY_CHANNELS = (
    "rest_answers",
    "rest_says_on",
    "tcp_8002",
    "tcp_9197_upnp",
    "dns",
    "arp",
    "ping",
    "ssdp",
    "local_control_power_on",
    "samstream_says_on",
)

Signature = tuple[Any, ...]


def signature(s: Sample) -> Signature:
    """Return what the live watcher compares: the TV's own channels only.

    Samstream's own verdict and the local-control state are measured, but they
    never decide when the user pressed a button (that would be circular).
    """
    rest = s.get("rest") or {}
    return (_rest_up(s), rest.get("power_state"), _tcp(8002)(s), _tcp(9197)(s))


def looks_on(sig: Signature) -> bool:
    """Tell whether the REST page answers and does not say standby."""
    return bool(sig[0]) and sig[1] in (None, "on")


def find_change(
    points: list[tuple[float, Signature]],
    baseline: Signature,
    after: float,
    *,
    consecutive: int = 2,
    accept: Callable[[Signature], bool] | None = None,
) -> float | None:
    """When the signature first left `baseline`, for `consecutive` samples in a row.

    Returns the time of the first sample of that run, or None.
    """
    run = 0
    first = 0.0
    for t, sig in points:
        if t < after:
            continue
        if sig != baseline and (accept is None or accept(sig)):
            if run == 0:
                first = t
            run += 1
            if run >= consecutive:
                return first
        else:
            run = 0
    return None


def channel_report(
    samples: list[Sample], name: str, t_from: float, t_to: float, ref: float
) -> dict[str, Any]:
    """How one channel behaved between `t_from` and `t_to`, times relative to `ref`."""
    read = CHANNELS[name]
    start: bool | None = None
    last: bool | None = None
    changes: list[dict[str, Any]] = []
    for s in samples:
        t = s.get("t")
        if t is None or not t_from <= t <= t_to:
            continue
        value = read(s)
        if value is None:
            continue
        if last is None:
            start = last = value
        elif value != last:
            changes.append(
                {"after_s": round(t - ref, 1), "now": "up" if value else "down"}
            )
            last = value
    downs = [c["after_s"] for c in changes if c["now"] == "down"]
    ups = [c["after_s"] for c in changes if c["now"] == "up"]
    return {
        "at_start": start,
        "at_end": last,
        "first_down_after_s": downs[0] if downs else None,
        "first_up_after_s": ups[0] if ups else None,
        "change_count": len(changes),
        "changes": changes[:40],
    }


def _coord_flips(
    coord_changes: list[dict[str, Any]], t_from: float, ref: float
) -> dict[str, Any]:
    """Samstream's own on/off verdicts after the off press, as it reported them."""
    flips = [
        {"after_s": round(c["t"] - ref, 1), "is_on": c["is_on"]}
        for c in coord_changes
        if c["t"] >= t_from
    ]
    first_off = next((f["after_s"] for f in flips if f["is_on"] is False), None)
    back_on = sum(
        1
        for f in flips
        if f["is_on"] is True and first_off is not None and f["after_s"] > first_off
    )
    return {
        "flips": flips[:40],
        "first_off_after_s": first_off,
        "back_on_count": back_on,
    }


def power_state_report(samples: list[Sample], marks: dict[str, Any]) -> dict[str, Any]:
    """Say what the TV's `PowerState` field did: the likely answer to issue #32."""
    bounds = [
        ("before_on", None, marks.get("on_prompt")),
        ("after_on", marks.get("on_prompt"), marks.get("off_prompt")),
        ("after_off", marks.get("off_prompt"), None),
    ]
    phases: dict[str, Any] = {}
    for label, begin, end in bounds:
        answered = [
            s["rest"]
            for s in samples
            if isinstance(s.get("rest"), dict)
            and s["rest"].get("ok")
            and (begin is None or s["t"] >= begin)
            and (end is None or s["t"] < end)
        ]
        values: dict[str, int] = {}
        for rest in answered:
            key = str(rest.get("power_state")) if rest.get("power_key") else "<absent>"
            values[key] = values.get(key, 0) + 1
        phases[label] = {"rest_answers": len(answered), "power_state_values": values}
    lines = []
    for label, info in phases.items():
        if info["rest_answers"]:
            lines.append(
                f"PowerState while REST answered, {label.replace('_', ' ')}: "
                + ", ".join(f"{k} x{v}" for k, v in info["power_state_values"].items())
            )
    if not lines:
        lines.append("PowerState: the REST page never answered during the run")
    return {"phases": phases, "lines": lines}


def analyse(  # noqa: C901
    samples: list[Sample], marks: dict[str, Any], coord_changes: list[dict[str, Any]]
) -> dict[str, Any]:
    """Work out when each channel stopped and started around the user's presses."""
    off_prompt = marks.get("off_prompt")
    off_ref = marks.get("off_ref")
    series_end = marks.get("series_end")
    on_prompt = marks.get("on_prompt")
    verdict: dict[str, Any] = {"marks": marks, "summary": []}
    summary: list[str] = verdict["summary"]
    verdict["power_state"] = power_state_report(samples, marks)
    summary.extend(verdict["power_state"]["lines"])
    if on_prompt is not None:
        last_t = max((s.get("t", 0.0) for s in samples), default=on_prompt)
        on_end = off_prompt if off_prompt is not None else last_t
        verdict["after_on"] = {
            name: channel_report(samples, name, on_prompt, on_end, on_prompt)
            for name in CHANNELS
        }
        for name in _SUMMARY_CHANNELS:
            rep = verdict["after_on"][name]
            if rep["first_up_after_s"] is not None:
                summary.append(
                    f"ON: {name} came up {rep['first_up_after_s']} s after the "
                    "'turn on' message"
                )
    if off_prompt is None or off_ref is None or series_end is None:
        summary.append("The off step was never reached.")
        return verdict
    verdict["after_off"] = {
        name: channel_report(samples, name, off_prompt, series_end, off_ref)
        for name in CHANNELS
    }
    verdict["samstream"] = _coord_flips(coord_changes, off_prompt, off_ref)
    source = marks.get("off_ref_source")
    summary.append(
        "OFF reference: "
        + (
            "the first change any probe saw (times below are seconds after it)"
            if source == "detected"
            else "no change was seen; the reference is the end of the wait"
        )
    )
    for name in _SUMMARY_CHANNELS:
        rep = verdict["after_off"][name]
        if rep["at_start"] is None:
            continue
        if rep["first_down_after_s"] is not None:
            summary.append(
                f"OFF: {name} went down {rep['first_down_after_s']} s after the "
                f"reference ({rep['change_count']} change(s) in all, "
                f"{'up' if rep['at_end'] else 'down'} at the end)"
            )
        elif not any(CHANNELS[name](smp) for smp in samples):
            summary.append(
                f"OFF: {name} gave no answer at any time in the whole run "
                "(not supported by this TV, or blocked on the way)"
            )
        elif rep["at_start"] is False:
            summary.append(f"OFF: {name} was already down before the off step")
        else:
            summary.append(f"OFF: {name} never went down")
    sam = verdict["samstream"]
    if sam["first_off_after_s"] is not None:
        summary.append(
            f"OFF: Samstream's own state turned off {sam['first_off_after_s']} s "
            f"after the reference, then flipped back to on {sam['back_on_count']} "
            "time(s)"
        )
    else:
        summary.append("OFF: Samstream's own state never turned off in the window")
    return verdict


_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_MAC = re.compile(r"\b[0-9A-Fa-f]{2}(?:([:-])[0-9A-Fa-f]{2}){5}\b")
_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
_LONG = re.compile(r"[A-Za-z0-9_\-+/=]{40,}")
_SECRET_KEYS = (
    "token",
    "psk",
    "password",
    "secret",
    "ssid",
    "p12",
    "email",
    "cookie",
    "authorization",
)
_HASH_KEYS = ("serial", "duid", "udn", "deviceid", "device_id", "uuid", "usn")


class Redactor:
    """Hides secrets and identifiers; the same input always gives the same output."""

    def __init__(self, host: str | None = None, salt: str | None = None) -> None:
        """`host` is the TV's configured address; `salt` makes hashes file-local."""
        self._salt = salt or secrets.token_hex(8)
        self._host = host

    def digest(self, value: str) -> str:
        """Return a short salted hash, the same within one file only."""
        return hashlib.sha256(f"{self._salt}{value}".encode()).hexdigest()[:8]

    def ip(self, text: str) -> str:
        """Keep a home-network address, hide any other."""
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            return text
        if (
            address.is_private
            or address.is_loopback
            or address.is_link_local
            or address.is_multicast
            or address.is_unspecified
        ):
            return text
        return "<public-ip>"

    def host(self, name: str) -> str:
        """Hash the first label of a host name and keep the rest of it."""
        try:
            ipaddress.ip_address(name)
        except ValueError:
            label, dot, rest = name.partition(".")
            return f"h-{self.digest(label)}{dot}{rest}"
        return self.ip(name)

    def _mac(self, match: re.Match[str]) -> str:
        sep = match.group(1)
        parts = re.split(r"[:-]", match.group(0))
        return sep.join([*parts[:3], "xx", "xx", "xx"])

    def _address(self, match: re.Match[str]) -> str:
        return self.ip(match.group(0))

    def string(self, text: str, key: str = "") -> str:
        """Clean one string value found under `key`."""
        if self._host:
            # A host name with no dot ("samsung") must not eat "samsung.com".
            after = r"(?![\w-])" if "." in self._host else r"(?![\w.-])"
            text = re.sub(
                rf"(?<![\w.-]){re.escape(self._host)}{after}",
                lambda _m: self.host(self._host or ""),
                text,
            )
        text = _UUID.sub(lambda m: f"uuid-{self.digest(m.group(0).lower())}", text)
        text = _MAC.sub(self._mac, text)
        if not any(part in key for part in ("version", "firmware")):
            text = _IPV4.sub(self._address, text)
        if _LONG.fullmatch(text):
            return "<long-value>"
        return text

    def data(self, value: Any, key: str = "") -> Any:  # noqa: PLR0911
        """Clean any JSON-like value, by its key and by what the text looks like."""
        lowered = key.lower()
        if isinstance(value, dict):
            return {str(k): self.data(v, str(k)) for k, v in value.items()}
        if isinstance(value, list | tuple):
            return [self.data(v, key) for v in value]
        if value is None or isinstance(value, bool | int | float):
            return value
        text = str(value)
        if text.lower() in ("true", "false"):
            return value
        if any(part in lowered for part in _SECRET_KEYS):
            return "<redacted>"
        if any(part in lowered for part in _HASH_KEYS):
            return f"h:{self.digest(text)}"
        return self.string(text, lowered)


def parse_arp(text: str, ip: str) -> dict[str, Any]:
    """Read one address out of /proc/net/arp."""
    for line in text.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 4 and fields[0] == ip:  # noqa: PLR2004
            try:
                flags = int(fields[2], 16)
            except ValueError:
                flags = 0
            return {
                "present": True,
                "flags": fields[2],
                "complete": bool(flags & 2) and fields[3] != "00:00:00:00:00:00",
                "mac": fields[3],
                "device": fields[5] if len(fields) > 5 else None,  # noqa: PLR2004
            }
    return {"present": False, "complete": False}


def parse_ssdp(data: bytes) -> dict[str, str]:
    """Return the few headers of one SSDP reply worth keeping."""
    headers: dict[str, str] = {}
    for line in data.decode("ascii", "replace").split("\r\n")[1:]:
        name, sep, value = line.partition(":")
        if sep and name.lower() in ("st", "usn", "location", "server", "cache-control"):
            headers[name.lower()] = value.strip()
    return headers


def build_mdns_query() -> bytes:
    """Build a unicast-response (QU) mDNS query for every announced service."""
    name = b"".join(
        bytes([len(label)]) + label
        for label in (b"_services", b"_dns-sd", b"_udp", b"local")
    )
    return (
        struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0)
        + name
        + b"\x00"
        + struct.pack(">HH", 12, 0x8001)
    )


def _dns_name(packet: bytes, pos: int) -> tuple[str, int]:
    labels: list[str] = []
    end = -1
    for _ in range(40):
        length = packet[pos]
        if (length & 0xC0) == 0xC0:  # noqa: PLR2004
            if end < 0:
                end = pos + 2
            pos = ((length & 0x3F) << 8) | packet[pos + 1]
        elif length == 0:
            return ".".join(labels), (end if end >= 0 else pos + 1)
        else:
            labels.append(packet[pos + 1 : pos + 1 + length].decode("ascii", "replace"))
            pos += 1 + length
    return ".".join(labels), (end if end >= 0 else pos)


def parse_dns_reply(packet: bytes) -> dict[str, Any]:
    """Count the records of an mDNS reply and name what they point at."""
    out: dict[str, Any] = {"bytes": len(packet), "records": 0, "names": []}
    try:
        _, _, questions, answers, authority, extra = struct.unpack(
            ">HHHHHH", packet[:12]
        )
        pos = 12
        for _ in range(questions):
            _, pos = _dns_name(packet, pos)
            pos += 4
        names: list[str] = out["names"]
        for _ in range(min(answers + authority + extra, 40)):
            owner, pos = _dns_name(packet, pos)
            rtype, _, _, rdlen = struct.unpack(">HHIH", packet[pos : pos + 10])
            pos += 10
            out["records"] += 1
            if owner not in names:
                names.append(owner)
            if rtype == 12:  # noqa: PLR2004 - PTR
                target, _ = _dns_name(packet, pos)
                if target not in names:
                    names.append(target)
            pos += rdlen
    except IndexError, struct.error:
        out["truncated"] = True
    out["names"] = out["names"][:30]
    return out


def parse_upnp_description(text: str) -> dict[str, Any]:
    """Return the identifying parts of a UPnP device description."""
    found: dict[str, Any] = {}
    for tag in (
        "friendlyName",
        "modelName",
        "modelNumber",
        "manufacturer",
        "deviceType",
        "softwareVersion",
        "UDN",
    ):
        match = re.search(rf"<{tag}>([^<]*)</{tag}>", text)
        if match:
            found[tag] = match.group(1)
    found["services"] = re.findall(r"<serviceType>([^<]*)</serviceType>", text)[:20]
    return found


def capture_name(now: datetime) -> str:
    """File name of a capture started at `now` (UTC)."""
    return f"{FILE_PREFIX}{now.strftime('%Y%m%dT%H%M%SZ')}.json"


def entry_hash(entry_id: str) -> str:
    """Tells which TV a capture file belongs to, without naming it."""
    return hashlib.sha256(entry_id.encode()).hexdigest()[:8]


def _url_host(host: str) -> str:
    return f"[{host}]" if ":" in host and not host.startswith("[") else host


# --------------------------------------------------------------------------
# Probes: each one answers with a dict and never raises.
# --------------------------------------------------------------------------


async def _safe(work: Awaitable[Any], limit: float) -> Any:
    """Run one probe; a failure or a timeout is its result, not an exception."""
    try:
        async with asyncio.timeout(limit):
            return await work
    except TimeoutError:
        return {"error": "timed out"}
    except Exception as err:  # noqa: BLE001 - a failing probe is data
        return {"error": _cause_text(err)}


async def probe_tcp(host: str, port: int, limit: float = TCP_TIMEOUT) -> dict[str, Any]:
    """Connect and close at once; say how it ended (open, refused, timeout, ...)."""
    started = time.monotonic()
    try:
        async with asyncio.timeout(limit):
            _, writer = await asyncio.open_connection(host, port)
    except OSError as err:  # TimeoutError is one too
        result = classify_connect_error(err)
        return {
            "r": result,
            "ms": round((time.monotonic() - started) * 1000),
            "errno": err.errno,
        }
    elapsed = round((time.monotonic() - started) * 1000)
    writer.close()
    with contextlib.suppress(OSError, TimeoutError):
        async with asyncio.timeout(1):
            await writer.wait_closed()
    return {"r": "open", "ms": elapsed}


class _Collect(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.packets: list[bytes] = []
        self.error: BaseException | None = None

    def datagram_received(self, data: bytes, addr: Any) -> None:
        self.packets.append(data)

    def error_received(self, exc: Exception) -> None:
        self.error = exc


async def udp_exchange(
    ip: str, port: int, payloads: list[bytes], wait: float
) -> tuple[list[bytes], BaseException | None]:
    """Send datagrams to one address and collect what comes back for `wait` s."""
    loop = asyncio.get_running_loop()
    proto = _Collect()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: proto, remote_addr=(ip, port)
    )
    try:
        for payload in payloads:
            transport.sendto(payload)
        await asyncio.sleep(wait)
    finally:
        transport.close()
    return proto.packets, proto.error


async def probe_ssdp(ip: str) -> dict[str, Any]:
    """Ask the TV directly (unicast M-SEARCH) what it announces over SSDP."""
    searches = [
        (
            "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
            f'MAN: "ssdp:discover"\r\nMX: 1\r\nST: {st}\r\n\r\n'
        ).encode()
        for st in ("upnp:rootdevice", "urn:samsung.com:device:RemoteControlReceiver:1")
    ]
    packets, error = await udp_exchange(ip, SSDP_PORT, searches, 1.5)
    return {
        "replies": len(packets),
        "icmp_port_closed": isinstance(error, ConnectionRefusedError),
        "answers": [parse_ssdp(p) for p in packets[:8]],
    }


async def probe_mdns(ip: str) -> dict[str, Any]:
    """Ask the TV directly (unicast mDNS) what services it announces."""
    packets, error = await udp_exchange(ip, MDNS_PORT, [build_mdns_query()], 1.5)
    return {
        "replies": len(packets),
        "icmp_port_closed": isinstance(error, ConnectionRefusedError),
        "answers": [parse_dns_reply(p) for p in packets[:4]],
    }


def ping_result(code: int | None, output: str, took_ms: int) -> dict[str, Any]:
    """Turn one `ping` run into a result; a ping that is not allowed says so."""
    lowered = output.lower()
    if code != 0 and ("permitted" in lowered or "permission" in lowered):
        return {"unavailable": True, "reason": output.strip()[:120]}
    match = re.search(r"time[=<]([\d.]+)", output)
    result: dict[str, Any] = {
        "ok": code == 0,
        "ms": float(match.group(1)) if match else None,
        "took_ms": took_ms,
    }
    if code != 0:
        result["first_line"] = (output.strip().splitlines() or [""])[0][:120]
    return result


async def probe_ping(ip: str) -> dict[str, Any]:
    """Send one ICMP echo through the system `ping`, when the system has one."""
    exe = shutil.which("ping")
    if exe is None:
        return {"unavailable": True, "reason": "no ping program"}
    address = str(ipaddress.IPv4Address(ip))
    started = time.monotonic()
    process = await asyncio.create_subprocess_exec(
        exe,
        "-c",
        "1",
        "-W",
        "2",
        address,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        async with asyncio.timeout(5):
            out, _ = await process.communicate()
    except TimeoutError:
        process.kill()
        await process.wait()
        return {"ok": False, "error": "timed out"}
    return ping_result(
        process.returncode,
        out.decode("ascii", "replace"),
        round((time.monotonic() - started) * 1000),
    )


# --------------------------------------------------------------------------
# One run.
# --------------------------------------------------------------------------


class ProbeRun:
    """One guided capture for one TV."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: SamstreamConfigEntry,
        timing: Timing | None = None,
    ) -> None:
        """Prepare a run; `start` begins it."""
        self.hass = hass
        self.entry = entry
        self.timing = timing or Timing()
        self.coordinator: SamstreamCoordinator = entry.runtime_data.coordinator
        self.host: str = entry.data[CONF_HOST]
        self.session = async_get_clientsession(hass)
        self.started = dt_util.utcnow()
        self.filename = capture_name(self.started)
        self.path = Path(hass.config.path(self.filename))
        self.notification_id = f"{DATA_RUNS}_{entry.entry_id}"
        self.status = "running"
        self.capture: dict[str, Any] | None = None
        self.samples: list[Sample] = []
        self.events: list[dict[str, Any]] = []
        self.snapshots: dict[str, Any] = {}
        self.ws_checks: list[dict[str, Any]] = []
        self.coord_changes: list[dict[str, Any]] = []
        self.marks: dict[str, Any] = {}
        self.limits: list[str] = []
        self._task: asyncio.Task[None] | None = None
        self._sampler: asyncio.Task[None] | None = None
        self._t0 = time.monotonic()
        self._phase = "start"
        self._fast_until = 0.0
        self._ip: str | None = None
        self._last_body: dict[str, str] | None = None
        self._last_ping = -1e9
        self._last_ssdp = -1e9
        self._last_coord_on: bool | None = None
        self._ws_disabled: str | None = None
        self._ws_timeouts = 0
        self._superseded = False
        self._dns_busy = False
        self._ip_source: str | None = None
        self._redactor = Redactor(self.host)

    # -- plumbing ----------------------------------------------------------

    def _t(self) -> float:
        return round(time.monotonic() - self._t0, 2)

    def _event(self, name: str, detail: Any = None) -> None:
        self.events.append(
            {
                "t": self._t(),
                "utc": dt_util.utcnow().isoformat(timespec="milliseconds"),
                "event": name,
                "detail": detail,
            }
        )

    def start(self) -> None:
        """Run in the background (cancelled if the integration unloads)."""
        self._task = self.entry.async_create_background_task(
            self.hass, self._run(), "samstream power probe"
        )

    async def async_cancel(self) -> None:
        """Stop this run; it still writes what it has."""
        task = self._task
        if task is None or task.done():
            return
        self._superseded = True
        task.cancel()
        await asyncio.wait({task}, timeout=10)

    def _say(self, message: str, title: str = TITLE) -> None:
        if self._superseded:
            return  # a newer run owns the notice now
        persistent_notification.async_create(
            self.hass, message, title=title, notification_id=self.notification_id
        )

    async def _toast(self, text: str) -> None:
        """Show a line on the TV, if the TV app's key is already known."""
        secret = self.entry.data.get(CONF_TV_SECRET)
        if not secret:
            self.limits.append("no on-screen message: no TV app key stored yet")
            return
        sent = await _safe(
            async_post_native(self.hass, self.host, str(secret), TITLE, text), 8
        )
        self._event("toast", sent)

    @callback
    def _on_coordinator(self) -> None:
        data = self.coordinator.data
        is_on = data.is_on if data else None
        if is_on == self._last_coord_on:
            return
        self._last_coord_on = is_on
        self.coord_changes.append(
            {
                "t": self._t(),
                "utc": dt_util.utcnow().isoformat(timespec="milliseconds"),
                "is_on": is_on,
                "rest_power_on": data.info.power_on if data and data.info else None,
            }
        )

    # -- the guided flow ---------------------------------------------------

    async def _run(self) -> None:
        """Run the whole capture; always ends by writing the file."""
        self._t0 = time.monotonic()
        cancelled = False
        status = "finished"
        data = self.coordinator.data
        self._last_coord_on = data.is_on if data else None
        self.coord_changes.append(
            {"t": 0.0, "utc": self.started.isoformat(timespec="milliseconds"),
             "is_on": self._last_coord_on,
             "rest_power_on": data.info.power_on if data and data.info else None}
        )  # fmt: skip
        unsubscribe = self.coordinator.async_add_listener(self._on_coordinator)
        self._sampler = self.hass.async_create_background_task(
            self._sampler_loop(), "samstream power probe samples"
        )
        try:
            async with asyncio.timeout(self.timing.overall):
                await self._flow()
        except TimeoutError:
            status = "stopped: overall time limit"
        except asyncio.CancelledError:
            status = "stopped: cancelled"
            cancelled = True
        except Exception as err:
            status = f"stopped: {_cause_text(err)}"
            _LOGGER.exception("Power test failed")
        finally:
            unsubscribe()
            self._sampler.cancel()
            await asyncio.wait({self._sampler}, timeout=5)
        await self._finish(status)
        if cancelled:
            raise asyncio.CancelledError

    async def _sleep_until(self, t: float) -> None:
        await asyncio.sleep(max(0.0, t - self._t()))

    def _points(self) -> list[tuple[float, Signature]]:
        return [(s["t"], signature(s)) for s in self.samples if "rest" in s]

    async def _first_sample(self) -> None:
        for _ in range(int(30 / self.timing.poll) + 1):
            if any("rest" in s for s in self.samples):
                return
            await asyncio.sleep(self.timing.poll)

    async def _flow(self) -> None:
        self._event("start", {"timing": asdict(self.timing)})
        await self._first_sample()
        await self._take("now")
        points = self._points()
        baseline = points[-1][1] if points else (None,) * 4
        self.marks["baseline_already_on"] = looks_on(baseline)
        await self._step_on(baseline)
        await self._take("on")
        points = self._points()
        await self._step_off(points[-1][1] if points else baseline)

    async def _step_on(self, baseline: Signature) -> None:
        """Step 1: ask for the TV to be turned on and wait for the probes to see it."""
        timing = self.timing
        already_on = looks_on(baseline)
        self._phase = "wait_on"
        self._say(STEP_ON)
        on_prompt = self._t()
        self.marks["on_prompt"] = on_prompt
        self._event("prompt_on", {"baseline_already_on": already_on})
        cap = timing.on_wait_already_on if already_on else timing.on_wait
        on_changed: float | None = None
        while self._t() < on_prompt + cap:
            # A TV that already answers may show nothing at all when it is
            # switched on, so any change counts then; from off, it must look on.
            on_changed = find_change(
                self._points(),
                baseline,
                on_prompt,
                consecutive=timing.consecutive,
                accept=None if already_on else looks_on,
            )
            if on_changed is not None:
                break
            await asyncio.sleep(timing.poll)
        self.marks["on_changed"] = on_changed
        if on_changed is not None:
            how = "the probes saw it"
        elif already_on:
            how = "timer (the TV answered before and nothing changed)"
        else:
            how = "timer (no change seen)"
        self.marks["on_detected_by"] = how
        self._event("on_detected", how)
        self._fast_until = self._t() + timing.fast_after
        await asyncio.sleep(timing.on_settle)
        self._phase = "on"

    async def _step_off(self, on_signature: Signature) -> None:
        """Step 2: ask for the TV to be turned off and follow what changes."""
        timing = self.timing
        self._phase = "wait_off"
        off_prompt = self._t()
        self.marks["off_prompt"] = off_prompt
        self._fast_until = off_prompt + timing.off_detect_cap + timing.fast_after
        self._say(STEP_OFF)
        if looks_on(on_signature):
            await self._toast(TOAST_OFF)
        self._event("prompt_off")
        # Do not rely on seeing the press: the first change in any channel is the
        # reference, and without one the reference is the end of the wait.
        changed: float | None = None
        while self._t() < off_prompt + timing.off_detect_cap:
            changed = find_change(
                self._points(),
                on_signature,
                off_prompt,
                consecutive=timing.consecutive,
            )
            if changed is not None:
                break
            await asyncio.sleep(timing.poll)
        ref = changed if changed is not None else off_prompt + timing.off_detect_cap
        self.marks["off_ref"] = ref
        self.marks["off_ref_source"] = "detected" if changed is not None else "fallback"
        if changed is not None:
            self._fast_until = ref + timing.fast_after
        end = min(ref + timing.off_series, off_prompt + timing.off_cap)
        self.marks["series_end"] = end
        self._event("off_reference", self.marks["off_ref_source"])
        steps: list[tuple[float, str, float]] = [
            (ref + timing.off_snapshot_after, "snapshot", 0.0),
            *((ref + after, "ws", after) for after in timing.ws_checkpoints),
        ]
        for when, kind, after in sorted(steps):
            if when >= end:
                continue
            await self._sleep_until(when)
            if kind == "snapshot":
                await self._take("off10")
            else:
                self.ws_checks.append(
                    {
                        "after_ref_s": after,
                        "t": self._t(),
                        **await _safe(self._ws_check(), 20),
                    }
                )
        await self._sleep_until(end)
        self._phase = "done"
        await self._take("off_end")

    # -- the series --------------------------------------------------------

    def _interval(self) -> float:
        t = self._t()
        if t < self._fast_until:
            return self.timing.tick_fast
        if self._phase in ("start", "wait_on"):
            return self.timing.tick_wait_on
        return self.timing.tick_slow

    async def _sampler_loop(self) -> None:
        next_at = time.monotonic()
        while True:
            try:
                sample = await self._tick()
            except Exception as err:  # noqa: BLE001 - one bad tick is data
                sample = {"t": self._t(), "error": _cause_text(err)}
            self.samples.append(sample)
            next_at = max(next_at + self._interval(), time.monotonic())
            await asyncio.sleep(max(0.0, next_at - time.monotonic()))

    async def _tick(self) -> Sample:
        t = self._t()
        utc = dt_util.utcnow().isoformat(timespec="milliseconds")
        now = time.monotonic()
        jobs: dict[str, Awaitable[Any]] = {
            "rest": self._probe_rest(),
            **{
                f"tcp_{port}": _safe(probe_tcp(self.host, port), TCP_TIMEOUT + 2)
                for port in SERIES_PORTS
            },
            "dns": self._probe_dns(),
            "arp": self._probe_arp(),
        }
        ip = self._ip
        if ip and now - self._last_ping >= self.timing.ping_every:
            self._last_ping = now
            jobs["ping"] = _safe(probe_ping(ip), 8)
        if ip and now - self._last_ssdp >= self.timing.ssdp_every:
            self._last_ssdp = now
            jobs["ssdp"] = _safe(probe_ssdp(ip), 6)
        names = list(jobs)
        results = dict(zip(names, await asyncio.gather(*jobs.values()), strict=True))
        rest, body = results["rest"]
        sample: Sample = {
            "t": t,
            "utc": utc,
            "phase": self._phase,
            "rest": rest,
            "tcp": {str(port): results[f"tcp_{port}"] for port in SERIES_PORTS},
            "dns": results["dns"],
            "arp": results["arp"],
            "coord": self._coord_passive(),
            "ocf": self._ocf_passive(),
        }
        if body is not None:
            flat = flatten(body)
            if self._last_body is not None:
                diff = changed_fields(self._last_body, flat)
                if diff:
                    rest["changed"] = diff
            self._last_body = flat
        for extra in ("ping", "ssdp"):
            if extra in results:
                sample[extra] = results[extra]
        return sample

    async def _probe_rest(
        self, *, keep_body: bool = False
    ) -> tuple[dict[str, Any], Any]:
        """Read the raw `/api/v2/` page: did it answer, what does it say of power."""
        url = f"http://{_url_host(self.host)}:{REST_PORT}/api/v2/"
        started = time.monotonic()
        out: dict[str, Any] = {"ok": False}
        body: Any = None
        try:
            async with self.session.get(
                url, timeout=aiohttp.ClientTimeout(total=REST_TIMEOUT)
            ) as resp:
                out["http"] = resp.status
                text = await resp.text()
        except (aiohttp.ClientError, OSError, ValueError) as err:
            out["error"] = _cause_text(err)
            out["kind"] = classify_connect_error(err)
        else:
            try:
                body = json.loads(text)
            except ValueError:
                out["json"] = False
            device = body.get("device") if isinstance(body, dict) else None
            out["ok"] = out["http"] == 200 and isinstance(body, dict)  # noqa: PLR2004
            out["power_key"] = isinstance(device, dict) and "PowerState" in device
            state = device.get("PowerState") if isinstance(device, dict) else None
            out["power_state"] = None if state is None else str(state)
            reported = device.get("ip") if isinstance(device, dict) else None
            if isinstance(reported, str):
                try:
                    if ipaddress.ip_address(reported).version == 4:  # noqa: PLR2004
                        self._set_ip(reported, "the TV's own REST page")
                except ValueError:
                    pass
        out["ms"] = round((time.monotonic() - started) * 1000)
        if keep_body:
            out["body"] = body
        return out, body if out["ok"] else None

    def _set_ip(self, address: str, source: str) -> None:
        if self._ip is None or source == "dns":
            self._ip = address
            self._ip_source = source

    async def _probe_dns(self) -> dict[str, Any]:
        """Look the configured host up now (a name that stops resolving is a clue)."""
        try:
            ip = ipaddress.ip_address(self.host)
        except ValueError:
            pass
        else:
            if ip.version == 4:  # noqa: PLR2004
                self._set_ip(str(ip), "configured address")
            return {"literal": True}
        if self._dns_busy:
            # `asyncio.timeout` cannot stop the lookup thread: never pile them up.
            return {"skipped": "the previous lookup is still running"}
        started = time.monotonic()
        self._dns_busy = True
        job = self.hass.async_add_executor_job(socket.getaddrinfo, self.host, None)

        def _lookup_done(done: asyncio.Future[Any]) -> None:
            self._dns_busy = False
            if not done.cancelled():
                done.exception()  # read it, so a late failure is not logged

        job.add_done_callback(_lookup_done)
        try:
            async with asyncio.timeout(DNS_TIMEOUT):
                infos = await asyncio.shield(job)
        except TimeoutError:
            return {"ok": False, "error": "timed out"}
        except OSError as err:
            return {"ok": False, "error": _cause_text(err), "kind": "dns_error"}
        addresses = sorted({str(info[4][0]) for info in infos})
        v4 = [a for a in addresses if "." in a]
        if v4:
            keep = self._ip if self._ip in v4 else None
            self._set_ip(keep or v4[0], "dns")
        return {
            "ok": True,
            "addresses": addresses,
            "ms": round((time.monotonic() - started) * 1000),
        }

    async def _probe_arp(self) -> dict[str, Any] | None:
        """Say whether the local ARP table holds a complete entry for the TV."""
        ip = self._ip
        if ip is None:
            return None
        try:
            text = await self.hass.async_add_executor_job(ARP_FILE.read_text, "ascii")
        except OSError:
            return {"unavailable": True}
        return parse_arp(text, ip)

    def _coord_passive(self) -> dict[str, Any]:
        data = self.coordinator.data
        return {
            "is_on": data.is_on if data else None,
            "rest_power_on": data.info.power_on if data and data.info else None,
            "update_ok": self.coordinator.last_update_success,
        }

    def _ocf_passive(self) -> dict[str, Any] | None:
        device = self.coordinator.ocf_device
        if device is None:
            return None
        seen = device.last_seen
        return {
            "connected": device.connected,
            "power": device.state.power,
            "seen_age_s": None if seen is None else round(time.monotonic() - seen, 1),
        }

    # -- snapshots ---------------------------------------------------------

    async def _gather(self, jobs: dict[str, Awaitable[Any]]) -> dict[str, Any]:
        return dict(zip(jobs, await asyncio.gather(*jobs.values()), strict=True))

    async def _take(self, label: str) -> None:
        """Take a full look at the TV: everything the series skips, once."""
        started = self._t()
        self._event(f"snapshot_{label}_begin")
        first = await self._gather(
            {
                "rest": self._probe_rest(keep_body=True),
                "ports": self._probe_ports(),
                "dns": self._probe_dns(),
                "upnp_description": _safe(self._upnp_description(), 6),
                "arp": self._probe_arp(),
            }
        )
        rest, _ = first.pop("rest")
        ip = self._ip
        on = bool(rest.get("ok")) and rest.get("power_state") in (None, "on")
        second_jobs: dict[str, Awaitable[Any]] = {
            "websocket": _safe(self._ws_check(), 20),
            "ping": _safe(probe_ping(ip), 8)
            if ip
            else self._skipped("no IPv4 address"),
            "ssdp": _safe(probe_ssdp(ip), 6)
            if ip
            else self._skipped("no IPv4 address"),
            "mdns": _safe(probe_mdns(ip), 6)
            if ip
            else self._skipped("no IPv4 address"),
        }
        if on:
            second_jobs["upnp_state"] = _safe(self._upnp_state(), 15)
            second_jobs["ip_control"] = self._ip_control()
            second_jobs["notifier"] = self._notifier()
        else:
            for name in ("upnp_state", "ip_control", "notifier"):
                second_jobs[name] = self._skipped("the TV does not look on")
        second = await self._gather(second_jobs)
        self.snapshots[label] = {
            "t_begin": started,
            "t_end": self._t(),
            "utc": dt_util.utcnow().isoformat(timespec="seconds"),
            "looks_on": on,
            "rest": rest,
            **first,
            **second,
            "samstream": self._coordinator_state(),
            "local_control": self._local_control_state(),
            "wake_on_lan": {
                "sent": False,
                "mac_known": bool(self.entry.data.get(CONF_MAC)),
                "target": self.coordinator.wol_target,
            },
            "mdns_tcp_5353": "not tried: 5353 is UDP, see mdns",
        }
        self._event(f"snapshot_{label}_end")

    async def _skipped(self, why: str) -> dict[str, Any]:
        return {"skipped": why}

    async def _probe_ports(self) -> dict[str, Any]:
        results = await asyncio.gather(
            *(
                _safe(probe_tcp(self.host, port), TCP_TIMEOUT + 2)
                for port in SNAPSHOT_PORTS
            )
        )
        return {
            str(port): {"use": use, **result}
            for (port, use), result in zip(SNAPSHOT_PORTS.items(), results, strict=True)
        }

    async def _upnp_description(self) -> dict[str, Any]:
        url = f"http://{_url_host(self.host)}:{UPNP_PORT}/dmr"
        started = time.monotonic()
        try:
            async with self.session.get(
                url, timeout=aiohttp.ClientTimeout(total=5)
            ) as resp:
                text = await resp.text()
                status = resp.status
        except (aiohttp.ClientError, OSError) as err:
            return {"ok": False, "error": _cause_text(err),
                    "kind": classify_connect_error(err)}  # fmt: skip
        return {
            "ok": status == 200,  # noqa: PLR2004
            "http": status,
            "ms": round((time.monotonic() - started) * 1000),
            **parse_upnp_description(text),
        }

    async def _upnp_state(self) -> dict[str, Any]:
        """Volume, mute and the renderer's transport state (all plain reads)."""
        rendering = RenderingControl(self.host, self.session)
        out: dict[str, Any] = {
            "volume": await _safe(rendering.get_volume(), 6),
            "muted": await _safe(rendering.get_mute(), 6),
        }
        out["transport"] = await _safe(self._transport_info(), 6)
        return out

    async def _transport_info(self) -> dict[str, Any]:
        envelope = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
            's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:GetTransportInfo xmlns:u="{_SOAP_TRANSPORT}">'
            "<InstanceID>0</InstanceID></u:GetTransportInfo></s:Body></s:Envelope>"
        )
        url = f"http://{_url_host(self.host)}:{UPNP_PORT}/upnp/control/AVTransport1"
        async with self.session.post(
            url,
            data=envelope,
            headers={
                "Content-Type": 'text/xml; charset="utf-8"',
                "SOAPACTION": f'"{_SOAP_TRANSPORT}#GetTransportInfo"',
            },
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            text = await resp.text()
            status = resp.status
        state = re.search(r"<CurrentTransportState>([^<]*)<", text)
        return {"http": status, "state": state.group(1) if state else None}

    async def _ip_control(self) -> dict[str, Any]:
        """IP Control getters, only when it is on, paired and the TV looks on."""
        client = self.coordinator.ip_control
        if client is None:
            return {"configured": False}
        if not self.coordinator.ip_control_usable or client.busy:
            return {"configured": True, "skipped": "rejected token or busy"}
        return {
            "configured": True,
            "input": await _safe(client.input_source(), 10),
            "art_mode": await _safe(client.art_mode(), 10),
        }

    async def _notifier(self) -> dict[str, Any]:
        secret = self.entry.data.get(CONF_TV_SECRET)
        if not secret:
            return {"skipped": "no TV app key stored"}
        playback = await _safe(async_playback(self.hass, self.host, str(secret)), 6)
        return {
            "alive": await _safe(async_notifier_alive(self.hass, self.host), 6),
            "playback": asdict(playback) if hasattr(playback, "line") else playback,
        }

    async def _ws_check(self) -> dict[str, Any]:
        """Open the remote channel once with the stored token, then close it.

        Only with a stored token (without one the TV would show its Allow
        prompt), never writes the token back, and not while port 8002 is shut.
        """
        token = self.entry.data.get(CONF_TOKEN)
        if not token:
            return {"skipped": "no pairing token stored"}
        if self._ws_disabled:
            return {"skipped": self._ws_disabled}
        last = next((s for s in reversed(self.samples) if "tcp" in s), None)
        if last is not None and last["tcp"].get("8002", {}).get("r") != "open":
            return {"skipped": "port 8002 is not open"}
        tv = SamsungTV(self.host, self.session, token=str(token), timeout=5.0)
        started = time.monotonic()
        result: dict[str, Any]
        try:
            await tv.pair(accept_within=6.0)
        except SamstreamAuthError:
            self._ws_disabled = "the TV answered unauthorized earlier"
            result = {"result": "unauthorized (no further tries)"}
        except SamstreamTimeoutError:
            self._ws_timeouts += 1
            if self._ws_timeouts >= 2:  # noqa: PLR2004 - maybe an Allow prompt
                self._ws_disabled = "no answer twice (an Allow prompt may be up)"
            result = {"result": "no ms.channel.connect in time"}
        except SamstreamConnectionError as err:
            result = {"result": "connection failed", "error": _cause_text(err)}
        except SamstreamError as err:
            result = {"result": "error", "error": _cause_text(err)}
        else:
            result = {
                "result": "ms.channel.connect",
                "new_token_issued": tv.token != token,
            }
        finally:
            await tv.close()
        result["ms"] = round((time.monotonic() - started) * 1000)
        return result

    def _coordinator_state(self) -> dict[str, Any]:
        coordinator = self.coordinator
        data = coordinator.data
        interval = coordinator.update_interval
        return {
            "is_on": data.is_on if data else None,
            "volume": data.volume if data else None,
            "app_id": data.app_id if data else None,
            "playback": asdict(data.playback) if data and data.playback else None,
            "ip_input": data.ip_input if data else None,
            "device_info": asdict(data.info) if data and data.info else None,
            "update_ok": coordinator.last_update_success,
            "poll_every_s": interval.total_seconds() if interval else None,
            "contact_log_tail": list(coordinator.contact_log)[-12:],
        }

    def _local_control_state(self) -> dict[str, Any]:
        device = self.coordinator.ocf_device
        if device is None:
            return {"configured": False}
        # Nothing is sent: only what the connection already holds in memory.
        return {
            "configured": True,
            "connected": device.connected,
            "state": asdict(device.state),
            "journal_tail": [
                {"when": e["at"], "event": e["event"], "detail": e["detail"]}
                for e in list(device.journal)[-12:]
            ],
        }

    # -- the result --------------------------------------------------------

    async def _context(self) -> dict[str, Any]:
        entry = self.entry
        integration = await _safe(async_get_integration(self.hass, DOMAIN), 5)
        version = getattr(integration, "version", None)
        info = await _safe(async_get_system_info(self.hass), 10)
        keep = ("installation_type", "arch", "os_name", "os_version", "docker")
        options = entry.options
        return {
            "samstream_version": str(version) if version else None,
            "home_assistant": HA_VERSION,
            "python": platform.python_version(),
            "system": {k: info.get(k) for k in keep}
            if isinstance(info, dict)
            else info,
            "host_is_a_name": not _is_ip(self.host),
            "model": entry.data.get(CONF_MODEL),
            "stored": {
                "pairing_token": bool(entry.data.get(CONF_TOKEN)),
                "mac": bool(entry.data.get(CONF_MAC)),
                "tv_app_key": bool(entry.data.get(CONF_TV_SECRET)),
                "local_control_token": bool(entry.data.get(CONF_OCF_TOKEN)),
                "ip_control_token": bool(entry.data.get(CONF_IP_CONTROL_TOKEN)),
            },
            "options": {
                key: options.get(key)
                for key in (
                    CONF_SCAN_INTERVAL,
                    CONF_OCF,
                    CONF_IP_CONTROL,
                    CONF_FRAME_POWER,
                    CONF_AUTO_UPDATE,
                    CONF_WOL_TARGET,
                )
            },
        }

    async def _finish(self, status: str) -> None:
        """Build the result, write the file, tell the user."""
        self.status = status
        try:
            context = await self._context()
            capture = await self.hass.async_add_executor_job(
                self._build, status, context
            )
            await self.hass.async_add_executor_job(self._write, capture)
        except Exception as err:
            _LOGGER.exception("Power test could not save its result")
            self._say(
                f"The power test stopped and could not save its file "
                f"({_cause_text(err)}). Please tell the developer.",
                title=f"{TITLE}: problem",
            )
            return
        self.capture = capture
        finished = status == "finished"
        lead = (
            "Thank you, the test is finished."
            if finished
            else f"The test ended early ({status.removeprefix('stopped: ')}). "
            "What was recorded is saved anyway."
        )
        self._say(
            f"{lead}\n\nThe result is in the file `{self.path}`.\n\n{_HOW_TO_SEND}",
            title=f"{TITLE}: done" if finished else f"{TITLE}: stopped",
        )

    def _build(self, status: str, context: dict[str, Any]) -> dict[str, Any]:
        """Assemble and redact the result (runs in a worker thread)."""
        coordinator = self.coordinator
        started_cmp = self.started.isoformat(timespec="seconds")
        device = coordinator.ocf_device
        marks = dict(self.marks)
        capture = {
            "format": FORMAT_VERSION,
            "purpose": "temporary diagnostic for GitHub issue #32 (power on/off)",
            "entry": entry_hash(self.entry.entry_id),
            "status": status,
            "started_utc": self.started.isoformat(timespec="seconds"),
            "ended_utc": dt_util.utcnow().isoformat(timespec="seconds"),
            "duration_s": self._t(),
            "context": context,
            "host": {
                "configured": self.host,
                "resolved_ipv4": self._ip,
                "ipv4_source": self._ip_source,
            },
            "verdict": analyse(self.samples, marks, self.coord_changes),
            "snapshots": self.snapshots,
            "websocket_checks": self.ws_checks,
            "samstream_state_changes": self.coord_changes,
            "samstream_contact_log_during_run": [
                dict(line)
                for line in coordinator.contact_log
                if line["last"] >= started_cmp
            ],
            "local_control_journal_during_run": [
                {"when": e["at"], "event": e["event"], "detail": e["detail"]}
                for e in (device.journal if device else ())
                if e["at"] >= started_cmp
            ],
            "events": self.events,
            "limits": [
                "read-only: no key, Wake-on-LAN or command was sent",
                "local control: nothing sent, only in-memory state read",
                *self.limits,
            ],
            "samples": self.samples,
        }
        redacted: dict[str, Any] = self._redactor.data(capture)
        return redacted

    def _write(self, capture: dict[str, Any]) -> None:
        text = json.dumps(capture, indent=1, ensure_ascii=False, default=str)
        temp = self.path.with_suffix(".tmp")
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        temp.replace(self.path)


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


# --------------------------------------------------------------------------
# The action, and the hook for Download diagnostics.
# --------------------------------------------------------------------------


async def async_power_probe(entity: Entity, call: ServiceCall) -> dict[str, Any]:
    """Start the guided capture for this TV; a run still going is stopped first."""
    coordinator: SamstreamCoordinator = entity.coordinator  # type: ignore[attr-defined]
    entry = coordinator.config_entry
    hass = entity.hass
    runs: dict[str, ProbeRun] = hass.data.setdefault(DATA_RUNS, {})
    previous = runs.get(entry.entry_id)
    if previous is not None:
        await previous.async_cancel()
    run = ProbeRun(hass, entry)
    runs[entry.entry_id] = run
    run.start()
    return {
        "status": "started",
        "stopped_an_earlier_run": previous is not None,
        "file": str(run.path),
    }


@callback
def async_setup_power_probe(hass: HomeAssistant) -> None:
    """Register the temporary `samstream.power_probe` action."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        "power_probe",
        entity_domain=MEDIA_PLAYER_DOMAIN,
        schema={},
        func=async_power_probe,
        supports_response=SupportsResponse.OPTIONAL,
    )


def _newest_capture(directory: Path, wanted: str) -> dict[str, Any] | None:
    for path in sorted(directory.glob(f"{FILE_PREFIX}*.json"), reverse=True)[:5]:
        try:
            if path.stat().st_size > _MAX_CAPTURE_BYTES:
                continue
            data = json.loads(path.read_text("utf-8"))
        except OSError, ValueError:
            continue
        if isinstance(data, dict) and data.get("entry") == wanted:
            return data
    return None


async def async_last_capture(
    hass: HomeAssistant, entry: SamstreamConfigEntry
) -> dict[str, Any] | None:
    """Return the newest finished capture of this TV: in memory, else a file."""
    runs: dict[str, ProbeRun] = hass.data.get(DATA_RUNS, {})
    run = runs.get(entry.entry_id)
    if run is not None and run.capture is not None:
        return run.capture
    return await hass.async_add_executor_job(
        _newest_capture, Path(hass.config.config_dir), entry_hash(entry.entry_id)
    )
