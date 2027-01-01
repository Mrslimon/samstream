"""Diagnostics download: what helps a bug report, with secrets removed."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from aiosamstream import SAMSTREAM_APP_ID, OcfError
from aiosamstream.ocf import CloudDevice
from aiosamstream.samsung_cert import describe_certificate
from aiosamstream.signing import SigningIdentity
from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_MAC
from homeassistant.core import HomeAssistant

from . import SamstreamConfigEntry
from .app_signing import async_load_signing
from .conflicts import describe_conflicts, find_conflicts
from .const import (
    CONF_AUTHOR_P12,
    CONF_DISTRIBUTOR_P12,
    CONF_IP_CONTROL_TOKEN,
    CONF_OCF_OWNER_PSK,
    CONF_OCF_PROFILE,
    CONF_OCF_TOKEN,
    CONF_SEEN_MAC,
    CONF_TOKEN,
    CONF_TV_SECRET,
    CONF_WOL_MAC,
)
from .ocf import async_get_service
from .power_probe import async_last_capture
from .tv_session import current_command

TO_REDACT = {
    CONF_TOKEN,
    CONF_TV_SECRET,
    CONF_MAC,
    CONF_WOL_MAC,
    CONF_SEEN_MAC,
    CONF_AUTHOR_P12,
    CONF_DISTRIBUTOR_P12,
    CONF_OCF_TOKEN,
    CONF_OCF_OWNER_PSK,
    CONF_OCF_PROFILE,
    CONF_IP_CONTROL_TOKEN,
    "mac",
    "password",
    "email",
    "url",
    "sound",
    "voice_webhook_id",
    # Raw OCF resources (read_all): network and device identifiers.
    "ssid",
    "bssid",
    "ap_ssid",
    "ap_bssid",
    "ip",
    "ipaddress",
    "serialNumber",
    "x.com.samsung.devicelog.connectioninfo",
    # The cloud token the TV holds (/CoapCloudConfResURI) and its MAC addresses.
    "at",
    "accesstoken",
    "refreshtoken",
    "x.com.samsung.refreshtoken",
    "x.com.samsung.tv.btmac",
    "x.com.samsung.tv.blemac",
    "x.com.samsung.tv.wifimac",
    "x.com.samsung.tv.ethmac",
    "x.com.samsung.tv.p2pmac",
    "x.com.samsung.mde.addressinfo",
    "x.com.samsung.rsd",
    # Setup details (/DevConfResURI): the Samsung account, serial, setup phone.
    "x.com.samsung.account",
    "x.com.samsung.ssolist",
    "x.com.samsung.plainserial",
    "x.com.samsung.rmd",
    # What identifies this one TV (#48): serial number, device IDs and the
    # Bluetooth address, from the entry, the TV's info and its resources.
    "duid",
    "uuid",
    "di",
    "pi",
    "ds",
    "deviceID",
    "deviceId",
    "partialSerial",
    "x.com.samsung.tv.sn",
    "x.com.samsung.tv.duid",
    "x.com.samsung.tv.encryptedduid",
    "x.com.samsung.tv.ds",
    "x.com.samsung.provisioning.bleaddr",
    "x.com.samsung.provisioning.nonce",
}
_READ_ALL_TIMEOUT = 240
PROVISIONING = "/sec/provisioninginfo"
LAST_STATUS = "x.com.samsung.provisioning.laststatus"


def decode_laststatus(text: Any) -> dict[str, Any] | None:
    """Turn the TV's cloud-agent log into UTC times (#12).

    The TV keeps its last ten cloud events as `last;session;model;<unix time>
    <code>,...`. Codes seen: CS01 connecting, CS20 sign-in sent, CS21 signed in,
    CE20-3 sign-in failed, ES21 an Easy Setup resource was read. Only the times
    and codes are kept (the session and model parts are identifiers).
    """
    if not isinstance(text, str):
        return None
    head = text.partition(";")[0]
    ring = text.split(";", 3)[3] if text.count(";") >= 3 else text  # noqa: PLR2004
    events = []
    for item in ring.split(","):
        stamp, _, code = item.strip().partition(" ")
        if not stamp.isdigit():
            return {"last": head, "events": [], "raw_format_unknown": True}
        when = datetime.fromtimestamp(int(stamp), UTC).isoformat(timespec="seconds")
        events.append({"time": when, "code": code})
    return {"last": head, "events": events}


def _jsonable(value: Any) -> Any:
    """CBOR bodies may hold byte strings; show those as a short hex preview."""
    if isinstance(value, bytes):
        return f"<{len(value)} bytes: {value[:16].hex()}…>"
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    return value


async def _ocf_resources(device: CloudDevice | None) -> Any:
    """Every resource the connected TV lists, as it answers right now."""
    if device is None or not device.connected:
        return None
    try:
        async with asyncio.timeout(_READ_ALL_TIMEOUT):
            return _jsonable(await device.read_all())
    except (OcfError, TimeoutError) as err:
        return {"error": str(err) or "timed out"}


def _chain_summary(identity: SigningIdentity) -> list[dict[str, object]]:
    """Describe each certificate of a chain (no keys, no email, no DUIDs)."""
    return [describe_certificate(cert) for cert in identity.chain]


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SamstreamConfigEntry
) -> dict[str, Any]:
    """Return entry, TV, app and signing state for a bug report."""
    data = entry.runtime_data
    coordinator = data.coordinator
    state = coordinator.data
    signing = await async_load_signing(hass)
    command = current_command(hass, entry)
    service = async_get_service(hass)
    device = coordinator.ocf_device
    resources = await _ocf_resources(device)
    provisioning = (
        resources.get("resources", {}).get(PROVISIONING)
        if isinstance(resources, dict)
        else None
    )
    result = async_redact_data(
        {
            "entry": {
                "title": entry.title,
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            "tv": {
                "is_on": state.is_on,
                "volume": state.volume,
                "muted": state.muted,
                "app_id": state.app_id,
                "ip_control_input": state.ip_input,
                "app_name": state.app_name,
                "playback": asdict(state.playback) if state.playback else None,
                "device_info": asdict(state.info) if state.info else None,
            },
            # What Samstream did with the TV, oldest first: its answers to the
            # regular check (a repeated line is counted, with the slowest answer)
            # and the power commands it sent. Times are UTC.
            "contact_log": list(coordinator.contact_log),
            # Other Samsung-related entries for this TV (Samsung TV, SamsungTV
            # Smart, SmartThings, LocalThings): two apps on one TV can fight (#12).
            "other_integrations": describe_conflicts(
                find_conflicts(hass, entry, state.info)
            ),
            # When that log began (Samstream loaded or Home Assistant restarted).
            "contact_log_started": coordinator.log_started,
            "apps": {
                "source": coordinator.app_source,
                "count": len(coordinator.apps),
                "installed": coordinator.apps,
                "versions": coordinator.app_versions,
                "logos": sorted(coordinator.logos),
            },
            "samstream_app": {
                "bundled_version": data.bundled_version,
                "installed_version": coordinator.app_versions.get(SAMSTREAM_APP_ID),
                "installing": coordinator.installing,
                # The last command for the TV app (stream URLs redacted).
                "last_command": command,
            },
            # Local control: never the CA key or the TV's token (redacted above).
            "local_control": {
                "listening": service.cloud is not None and not service.cloud.paused,
                # Closed on purpose while every TV sleeps (#12).
                "paused": service.cloud is not None and service.cloud.paused,
                "asleep": coordinator.local_control_asleep,
                "problem": service.problem,
                "address": service.cis(),
                "tv_connected": device.connected if device else None,
                # Connects, how each connection ended and what went over it, and
                # power changes the TV reported, oldest first (UTC).
                "journal": list(device.journal) if device else None,
                "state": asdict(state.ocf) if state.ocf else None,
                "resources": resources,
                # The TV's own log of its cloud connection (read first, so our
                # reads do not fill it), as times: what it did before it went quiet.
                "cloud_agent_log": decode_laststatus(
                    provisioning.get(LAST_STATUS)
                    if isinstance(provisioning, dict)
                    else None
                ),
            },
            "signing": (
                {
                    "source": signing.source,
                    "expires": signing.expires.isoformat(),
                    "duids": len(signing.duids),
                    "author": _chain_summary(signing.author),
                    "distributor": _chain_summary(signing.distributor),
                }
                if signing
                else None
            ),
        },
        TO_REDACT,
    )
    # TEMPORARY (issue #32): the last power test, already redacted by its own
    # rules; kept out of `TO_REDACT`, which would blank its `ip` and `url` keys.
    result["power_probe"] = await async_last_capture(hass, entry)
    return result
