"""Poll the TV's power state, volume and the app on screen."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import logging
import time
from collections import deque
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from aiosamstream import (
    KNOWN_APPS,
    SAMSTREAM_APP_ID,
    AppStatus,
    DeviceInfo,
    SamstreamAuthError,
    SamstreamConnectionError,
    SamstreamError,
    SamstreamTimeoutError,
    SamsungTV,
    TvSetting,
    TvSource,
)
from aiosamstream.ipcontrol import IpControl
from aiosamstream.ocf import CloudDevice, OcfTvState
from aiosamstream.wol import normalize_mac
from homeassistant.const import CONF_HOST, CONF_MAC
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .arp import ARP_FILE, parse_arp
from .conflicts import entry_is_sleepy_frame
from .const import (
    APP_SCAN_INTERVAL,
    CONF_INPUT_NAMES,
    CONF_IP_CONTROL,
    CONF_IP_CONTROL_PORT,
    CONF_IP_CONTROL_TOKEN,
    CONF_OCF_PING_CHANGED,
    CONF_OCF_PROFILE,
    CONF_OCF_SLEEP,
    CONF_QUIET_NOTIFIER,
    CONF_SCAN_INTERVAL,
    CONF_SEEN_MAC,
    CONF_SOURCES_UNANSWERED,
    CONF_TV_SECRET,
    CONF_VOLUME_ANSWERED,
    CONF_WOL_MAC,
    CONF_WOL_TARGET,
    DOMAIN,
    ISSUE_IP_CONTROL,
    NOTIFIER_RETRY,
    NOTIFIER_RETRY_MAX,
    OCF_FRESH,
    PLAYBACK_INTERVAL,
    SCAN_INTERVAL,
    TV_HOME_APP,
)
from .installer import async_list_apps, async_start_notifier, sdb_shut_out
from .logos import async_app_logos
from .notifier import (
    Playback,
    async_notifier_alive,
    async_playback,
    async_quit_notifier,
    forget_notifier_use,
    notifier_in_use,
)
from .ocf import async_get_service as async_get_ocf_service

if TYPE_CHECKING:
    from . import SamstreamConfigEntry

_LOGGER = logging.getLogger(__name__)

# IP Control is a second way to ask: a short wait, and a pause after a silence.
IP_CONTROL_POLL_TIMEOUT = 3
IP_CONTROL_RETRY = 60

# A TV that has not named its inputs is asked again after this long, but only a
# few times in a row: every ask can put an "Allow" pop-up on a TV that has lost its
# pairing (issues #33 and #11). The Sources button still asks, whenever pressed.
SOURCES_RETRY_SECONDS = 300
SOURCES_MAX_FAILURES = 3
# Lines kept in the contact log (the same line repeated counts as one).
CONTACT_LOG_SIZE = 400
# Ports a TV in deep sleep may still answer on, tried when the regular check gets
# no answer: refused means its network is up, a timeout means nothing answers.
PROBE_PORTS = (8001, 8002)
PROBE_TIMEOUT = 2.0

# Polls in a row that find the TV in standby or silent before local control leaves it
# alone (#12); one is enough when the TV itself reported power off.
SLEEP_POLLS = 2
# Local control lines mirrored into the contact log: at most this many a minute (a TV
# that re-dials every second would push the polls out of the log), the rest counted.
OCF_LOG_PER_MINUTE = 10
OCF_LOGGED_EVENTS = frozenset(
    {
        "connected",
        "signed out",
        "replaced",
        "disconnected",
        "ended after sign-out",
        "sign-in ignored",
    }
)

# How long a camera or message waits to learn which app is on screen.
FOREGROUND_BUDGET_SECONDS = 6.0


@dataclass(frozen=True)
class SamstreamState:
    """What the entities show."""

    is_on: bool
    # 0-100 from UPnP; None while off or when the TV does not answer UPnP.
    volume: int | None = None
    muted: bool | None = None
    # Last device info the TV reported; kept while it is off.
    info: DeviceInfo | None = None
    # App in the foreground; None for home, live TV, HDMI or an unknown app.
    app_id: str | None = None
    app_name: str | None = None
    # What the TV reports over local control (OCF); None when that is off.
    ocf: OcfTvState | None = None
    # What the video decoder shows, from the notifier; None when it cannot tell.
    playback: Playback | None = None
    # The input IP Control reports ("HDMI1", "TV"); None when that is off.
    ip_input: str | None = None
    # The channel number IP Control reports while the input is the tuner.
    ip_channel: str | None = None


def _cause_text(err: BaseException) -> str:
    """Name an error and what caused it, e.g. `HttpApiError < ClientConnectorError`."""
    names: list[str] = []
    seen: BaseException | None = err
    while seen is not None and len(names) < 4:  # noqa: PLR2004
        name = type(seen).__name__
        if isinstance(seen, OSError) and seen.errno is not None:
            name += f" errno {seen.errno}"
        names.append(name)
        seen = seen.__cause__
    return " < ".join(names)


def default_wol_target(host: str) -> str:
    """Return the TV's subnet broadcast address (assumes /24).

    A global broadcast never leaves a Docker bridge network; a directed one is
    routed out to the LAN.
    """
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        return "255.255.255.255"
    return str(ipaddress.IPv4Network(f"{address}/24", strict=False).broadcast_address)


# How long a silent helper app gets to come up before something is shown.
NOTIFIER_WAKE_SECONDS = 6
# 2022 is the newest year known to have a TV that wants the other keep-alive (#37).
LAST_PING_QUIRK_YEAR = 2022


class SamstreamCoordinator(DataUpdateCoordinator[SamstreamState]):
    """An unreachable TV is simply off, so updates never fail."""

    config_entry: SamstreamConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: SamstreamConfigEntry, tv: SamsungTV
    ) -> None:
        """Poll `tv` for `entry`."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=entry.options.get(
                    CONF_SCAN_INTERVAL, SCAN_INTERVAL.total_seconds()
                )
            ),
        )
        self.tv = tv
        # A power-off action must not be overwritten by an older in-flight poll.
        self._power_revision = 0
        self._off_requested = False
        self.ip_control: IpControl | None = None
        if entry.options.get(CONF_IP_CONTROL) and entry.data.get(CONF_IP_CONTROL_TOKEN):
            self.ip_control = IpControl(
                entry.data[CONF_HOST],
                async_get_clientsession(hass),
                token=entry.data[CONF_IP_CONTROL_TOKEN],
                port=entry.data.get(CONF_IP_CONTROL_PORT),
            )
        self._ip_rejected = False
        self._ip_next_try = 0.0
        # The TV answered the last IP Control request (the IP control sensor).
        self.ip_answered = False
        # What Samstream did with this TV, newest last, for Download diagnostics:
        # a TV that stops answering overnight leaves no other trace.
        self.contact_log: deque[dict[str, Any]] = deque(maxlen=CONTACT_LOG_SIZE)
        self.log_started = dt_util.utcnow().isoformat(timespec="seconds")
        # Installed apps (id -> name the TV reports), refreshed while the TV is on.
        self.apps: dict[str, str] = {}
        self.app_versions: dict[str, str | None] = {}
        self._tizen_ids: dict[str, str] = {}  # Tizen package ID -> app ID (sdb)
        # App ID -> logo URL, from the user's logo folder (see logos.py).
        self.logos: dict[str, str] = {}
        # "tv" (full list over sdb) or "catalog" (known IDs probed over REST).
        self.app_source = "catalog"
        # True while the Samstream app is being installed (one install at a time).
        self.installing = False
        self._apps_scanned_at: float | None = None
        # The TV's connection to HA's local OCF cloud, when local control is on.
        self.ocf_device: CloudDevice | None = None
        self._ocf_foreground_changed = asyncio.Event()
        # Local control leaves a sleeping 2020/2021 Frame alone (#12).
        self._off_polls = 0
        self._sleeping = False
        self._ocf_log_window = 0.0
        self._ocf_log_count = 0
        self._ocf_log_left_out = 0
        # The art channel answered on a TV that does not say it is a Frame.
        self.art_found = False
        self._reading_playback = False
        # The token nobody allowed again on the TV; asked again once it was off.
        self.refused_token: str | None = None
        # Starting a missing notifier: one try at a time, then a growing wait.
        self._starting_notifier = False
        self._notifier_wait = NOTIFIER_RETRY
        self._notifier_next_try = 0.0
        # The TV's Quick Settings, read only on request (refresh_settings).
        self.tv_settings: dict[str, TvSetting] = {}
        # The inputs the TV lists, under the names it shows (read once per power-on).
        self.sources: tuple[TvSource, ...] = ()
        self._sources_tried_at = 0.0
        self._sources_failures = 0
        self._reading_sources = False
        self.settings_refreshed: datetime | None = None

    @property
    def wol_target(self) -> str:
        """Where Wake-on-LAN packets go (options, else the TV's subnet broadcast)."""
        entry = self.config_entry
        return entry.options.get(CONF_WOL_TARGET) or default_wol_target(
            entry.data[CONF_HOST]
        )

    @property
    def wol_macs(self) -> list[str]:
        """The MACs to wake: the TV's own report, the wired one seen, the typed one."""
        entry = self.config_entry
        macs = (
            entry.data.get(CONF_MAC),
            entry.data.get(CONF_SEEN_MAC),
            entry.options.get(CONF_WOL_MAC),
        )
        return list(dict.fromkeys(mac for mac in macs if mac))

    async def _async_learn_wired_mac(self, info: DeviceInfo) -> None:
        """Remember the MAC a wired TV really uses (#73).

        It reports its Wi-Fi MAC even on a cable, which Wake-on-LAN cannot use.
        The ARP table has the right one when Home Assistant is on the TV's
        network; elsewhere (Docker bridge, another subnet) nothing is found.
        """
        if info.network_type != "wired":
            return
        try:
            table = await self.hass.async_add_executor_job(ARP_FILE.read_text, "ascii")
        except OSError, UnicodeDecodeError:
            return
        entry = self.config_entry
        for address in (entry.data[CONF_HOST], info.ip):
            found = parse_arp(table, str(address))
            if not found["complete"]:
                continue
            try:
                mac = normalize_mac(found["mac"])
            except ValueError:
                return
            if mac not in (entry.data.get(CONF_MAC), entry.data.get(CONF_SEEN_MAC)):
                self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, CONF_SEEN_MAC: mac}
                )
            return

    async def _async_update_data(self) -> SamstreamState:
        previous = self.data
        revision = self._power_revision
        state = await self._async_read_tv()
        if revision != self._power_revision and self.data is not None:
            return self.data
        self._async_check_notifier(state)
        self._async_check_sources(state, previous)
        return state

    @callback
    def async_mark_off(self) -> None:
        """Publish a confirmed or requested off state and invalidate older polls."""
        self._power_revision += 1
        # The next poll sees it already off, and must still quit the helper.
        self._off_requested = True
        self.async_set_updated_data(
            replace(self.data, is_on=False, volume=None, muted=None)
        )

    @callback
    def _async_check_sources(
        self, state: SamstreamState, previous: SamstreamState | None
    ) -> None:
        """Read the TV's input names when it comes on, or if none were read yet."""
        if not state.is_on or self._reading_sources:
            return
        entry = self.config_entry
        # Each unanswered read can leave an Allow prompt on the TV (#45), and a
        # restart must not start asking again. The Sources button still asks.
        if not entry.options.get(CONF_INPUT_NAMES, True) or (
            entry.data.get(CONF_SOURCES_UNANSWERED, 0) >= SOURCES_MAX_FAILURES
        ):
            return
        now = time.monotonic()
        came_on = previous is None or not previous.is_on
        # A TV that never answers is not asked again for five minutes, and not
        # at all after a few failures in a row (the Sources button still asks).
        if self._sources_failures < SOURCES_MAX_FAILURES and (
            came_on
            or (
                not self.sources
                and now - self._sources_tried_at > SOURCES_RETRY_SECONDS
            )
        ):
            self._reading_sources = True
            self.config_entry.async_create_background_task(
                self.hass, self.async_refresh_sources(), "samstream sources"
            )

    async def async_refresh_sources(self) -> tuple[TvSource, ...]:
        """Read the TV's input names now; keeps the old list when the TV won't say."""
        self._reading_sources = True
        self._sources_tried_at = time.monotonic()
        try:
            self.sources = await self.tv.read_sources()
        except SamstreamError as err:
            self._sources_failures += 1
            if isinstance(err, SamstreamTimeoutError):
                unanswered = self.config_entry.data.get(CONF_SOURCES_UNANSWERED, 0)
                self._async_save_unanswered(unanswered + 1)
            _LOGGER.debug("No input names from %s: %s", self.config_entry.title, err)
        else:
            self._sources_failures = 0
            self._async_save_unanswered(0)
            self.async_update_listeners()
        finally:
            self._reading_sources = False
        return self.sources

    @callback
    def _async_save_unanswered(self, count: int) -> None:
        entry = self.config_entry
        if entry.data.get(CONF_SOURCES_UNANSWERED, 0) != count:
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_SOURCES_UNANSWERED: count}
            )

    def note_contact(
        self, event: str, detail: str | None = None, started: float | None = None
    ) -> None:
        """Add one line to the contact log; the same line again is counted.

        `started` (a `time.monotonic()` value) adds how long the TV took.
        """
        now = dt_util.utcnow().isoformat(timespec="seconds")
        took = None if started is None else round(time.monotonic() - started, 2)
        last = self.contact_log[-1] if self.contact_log else None
        if last is not None and last["event"] == event and last["detail"] == detail:
            last["last"] = now
            last["count"] += 1
            if took is not None:
                last["slowest_s"] = max(last.get("slowest_s") or 0, took)
            return
        if len(self.contact_log) == self.contact_log.maxlen:
            # Full: drop the oldest local control line before anything else, so a
            # TV that re-dials all night cannot push polls and notifier events out.
            for old in self.contact_log:
                if old["event"].startswith("local control:"):
                    self.contact_log.remove(old)
                    break
        self.contact_log.append(
            {
                "first": now,
                "last": now,
                "count": 1,
                "event": event,
                "detail": detail,
                "slowest_s": took,
            }
        )

    async def _async_probe_ports(self) -> str:
        """Say what a plain TCP connection to the TV's ports gets, for the log.

        Tells a TV whose network is gone (a timeout, or no route) from one that
        is awake and only refusing the check (refused).
        """
        host = self.config_entry.data[CONF_HOST]

        async def probe(port: int) -> str:
            try:
                async with asyncio.timeout(PROBE_TIMEOUT):
                    _, writer = await asyncio.open_connection(host, port)
            except TimeoutError:
                return f"{port} timeout"
            except OSError as err:
                return f"{port} {type(err).__name__} errno {err.errno}"
            writer.close()
            return f"{port} open"

        return ", ".join(await asyncio.gather(*(probe(p) for p in PROBE_PORTS)))

    async def _async_standby(
        self, previous: SamstreamState | None, info: DeviceInfo
    ) -> SamstreamState:
        """Return the state of a TV that answers on the network but is in standby."""
        self._async_note_sleep(off=True, info=info)
        if previous is not None and (previous.is_on or self._off_requested):
            self._off_requested = False
            await self.tv.close()
            self._async_stop_notifier(info)
        return SamstreamState(is_on=False, info=info)

    @callback
    def _async_stop_notifier(self, info: DeviceInfo) -> None:
        """Tell the notifier to quit as the TV goes to standby (it restarts on).

        It keeps a timer, a listener and a decoder reader running, and a Frame
        that sleeps all night should have nothing of ours awake (#12). Only sdb
        starts it again, so where that is shut out it is left running (#61), but
        not on a 2020 or 2021 Frame, where the quiet night matters more.
        """
        secret = self.config_entry.data.get(CONF_TV_SECRET)
        if not secret:
            return
        if sdb_shut_out(info) and not entry_is_sleepy_frame(self.config_entry, info):
            self.note_contact("notifier: left running, sdb cannot start it again")
            return
        self.config_entry.async_create_background_task(
            self.hass, self._async_quit_notifier(str(secret)), f"{DOMAIN}_notifier_quit"
        )

    async def _async_quit_notifier(self, secret: str) -> None:
        stopped = await async_quit_notifier(
            self.hass, self.config_entry.data[CONF_HOST], secret
        )
        self.note_contact(
            "notifier: stopped for standby" if stopped else "notifier: not stopped"
        )

    async def _async_read_tv(self) -> SamstreamState:
        previous = self.data
        revision = self._power_revision
        started = time.monotonic()
        try:
            info = await self.tv.device_info()
        except SamstreamConnectionError as err:
            self.note_contact(
                "poll: no answer",
                f"{_cause_text(err)}; {await self._async_probe_ports()}",
                started,
            )
            if revision != self._power_revision and self.data is not None:
                return self.data
            if previous is not None and previous.is_on:
                _LOGGER.info("%s is off or unreachable", self.config_entry.title)
                await self.tv.close()
            self._async_note_sleep(off=True, info=previous.info if previous else None)
            return SamstreamState(is_on=False, info=previous.info if previous else None)

        await self._async_learn_wired_mac(info)
        is_on = info.power_on is not False
        self.note_contact("poll: on" if is_on else "poll: standby", None, started)
        if revision != self._power_revision and self.data is not None:
            return self.data
        if not is_on:
            return await self._async_standby(previous, info)
        self._async_note_sleep(off=False, info=info)
        self._off_requested = False
        return await self._async_enrich_tv(previous, info, revision, started)

    async def _async_enrich_tv(
        self,
        previous: SamstreamState | None,
        info: DeviceInfo,
        revision: int,
        started: float,
    ) -> SamstreamState:
        """Publish confirmed wake first, then read the optional media state."""
        # The REST power flag is explicit on modern TVs. Do not make an already
        # loaded entity wait for potentially very slow UPnP/SDB/app requests.
        # Older TVs still need the UPnP check below to distinguish standby.
        # Do not publish during first setup: no entities are listening yet.
        woke = info.power_on is True and previous is not None and not previous.is_on
        if woke:
            self.data = SamstreamState(is_on=True, info=info)
            ocf = self._ocf_current()
            if ocf is not None and ocf.power is True:
                self.data = self._with_ocf(self.data)
            self.async_update_listeners()

        enrichment_started = time.monotonic()
        # Read playback before the expensive app scan on wake. The health
        # check prevents launching a notifier that is already running.
        playback = await self.async_current_playback() if woke else None
        if revision != self._power_revision and self.data is not None:
            return self.data
        if woke and not self.quiet_notifier:
            self._async_check_notifier(
                SamstreamState(is_on=True, info=info, playback=playback)
            )
        early_playback_done = time.monotonic()
        volume: int | None = None
        muted: bool | None = None
        try:
            volume = await self.tv.rendering.get_volume()
            muted = await self.tv.rendering.get_mute()
            self._async_note_volume_answered()
        except SamstreamError as err:
            _LOGGER.debug("No UPnP volume from %s: %s", self.config_entry.title, err)
            if info.power_on is None and (
                isinstance(err, SamstreamConnectionError)
                or self.config_entry.data.get(CONF_VOLUME_ANSWERED)
            ):
                # A TV that reports no power state (older than 2018) stays on the
                # network in standby; its UPnP volume service answers only while
                # the screen is on, so no answer means off (#32). A refusal from a
                # TV that never gave a volume (sound on a receiver) does not (#43).
                return await self._async_standby(previous, info)

        if revision != self._power_revision and self.data is not None:
            return self.data
        volume_done = time.monotonic()
        await self._async_scan_apps()
        if revision != self._power_revision and self.data is not None:
            return self.data
        scan_done = time.monotonic()
        app_id, app_name = await self._async_read_foreground(previous, woke=woke)
        if revision != self._power_revision and self.data is not None:
            return self.data
        foreground_done = time.monotonic()
        playback = await self.async_current_playback()
        playback_done = time.monotonic()
        ip_input = await self._async_ip_input()
        ip_channel = await self._async_ip_channel(ip_input)
        finished = time.monotonic()
        _LOGGER.debug(
            "TV refresh timings: power %.3fs, early playback %.3fs, "
            "volume %.3fs, app scan %.3fs, foreground %.3fs, playback %.3fs, "
            "IP control %.3fs",
            enrichment_started - started,
            early_playback_done - enrichment_started,
            volume_done - early_playback_done,
            scan_done - volume_done,
            foreground_done - scan_done,
            playback_done - foreground_done,
            finished - playback_done,
        )
        return self._with_ocf(
            SamstreamState(
                is_on=True,
                volume=volume,
                muted=muted,
                info=info,
                app_id=app_id,
                app_name=app_name,
                playback=playback,
                ip_input=ip_input,
                ip_channel=ip_channel,
            )
        )

    def _ocf_current(self) -> OcfTvState | None:
        """Return the local-control state once it reported since it reconnected."""
        device = self.ocf_device
        if device is not None and not device.media_current:
            return None
        return self.ocf_state()

    def _ocf_foreground(self) -> tuple[str | None, str | None] | None:
        """Return a known foreground from fresh OCF, or None if still unknown."""
        ocf = self._ocf_current()
        if (
            ocf is not None
            and ocf.power is True
            and ocf.content_input
            and (ocf.content_input != "webapp" or ocf.app_id)
        ):
            if ocf.content_input == "webapp":
                app_id = self._store_app_id(ocf)
                return app_id, self.apps.get(app_id) or ocf.content_title or app_id
            return None, None
        return None

    async def _async_wait_ocf_foreground(self) -> tuple[str | None, str | None]:
        """Wait for a usable input report, ignoring incomplete power updates."""
        while True:
            self._ocf_foreground_changed.clear()
            if (known := self._ocf_foreground()) is not None:
                return known
            await self._ocf_foreground_changed.wait()

    async def _async_read_foreground(
        self, previous: SamstreamState | None, *, woke: bool = False
    ) -> tuple[str | None, str | None]:
        """Prefer OCF, including an input report arriving during a wake sweep."""
        if (known := self._ocf_foreground()) is not None:
            return known
        if not woke or self.ocf_device is None:
            return await self._async_read_foreground_rest(previous)

        # The TV can report its input seconds after REST power becomes available.
        # Race that report against the existing full sweep, rather than delaying
        # TVs with no OCF response or continuing to occupy REST slots needlessly.
        rest = asyncio.create_task(self._async_read_foreground_rest(previous))
        ocf = asyncio.create_task(self._async_wait_ocf_foreground())
        try:
            done, _ = await asyncio.wait(
                (rest, ocf), return_when=asyncio.FIRST_COMPLETED
            )
            return ocf.result() if ocf in done else rest.result()
        finally:
            for task in (rest, ocf):
                if not task.done():
                    task.cancel()
            await asyncio.gather(rest, ocf, return_exceptions=True)

    async def _async_read_foreground_rest(
        self, previous: SamstreamState | None
    ) -> tuple[str | None, str | None]:
        """Retain the complete foreground search when OCF does not answer."""
        try:
            foreground = await self._async_foreground(previous)
        except SamstreamError as err:
            _LOGGER.debug("No app status from %s: %s", self.config_entry.title, err)
        else:
            if foreground is not None:
                return (
                    foreground.app_id,
                    self.apps.get(foreground.app_id, foreground.name),
                )
        return None, None

    @callback
    def _async_note_volume_answered(self) -> None:
        """Remember that this TV's volume service works while the TV is on."""
        entry = self.config_entry
        if not entry.data.get(CONF_VOLUME_ANSWERED):
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_VOLUME_ANSWERED: True}
            )

    async def _async_ip_input(self) -> str | None:
        """Read the input over IP Control, without ever holding up the poll."""
        client = self.ip_control
        if client is None or self._ip_rejected or self.ip_backing_off:
            return None
        # Waiting behind a switch in progress would count as silence.
        if client.busy:
            return self.data.ip_input if self.data else None
        started = time.monotonic()
        try:
            async with asyncio.timeout(IP_CONTROL_POLL_TIMEOUT):
                value = await client.input_source()
        except SamstreamAuthError:
            self.note_contact("ip control: token refused", None, started)
            self.async_ip_control_rejected()
        except (SamstreamConnectionError, TimeoutError) as err:
            self.note_contact("ip control: no answer", type(err).__name__, started)
            self.async_ip_control_silent()
            _LOGGER.debug("No IP Control from %s: %s", self.config_entry.title, err)
        except SamstreamError as err:
            # Refused in this state (Art Mode, for one): ask again next time.
            self.ip_answered = True
            self.note_contact("ip control: input refused", str(err), started)
            _LOGGER.debug("No input from %s: %s", self.config_entry.title, err)
        else:
            self.ip_answered = True
            return value
        return None

    async def _async_ip_channel(self, ip_input: str | None) -> str | None:
        """Read the channel number while the tuner (or TV Plus) is the input."""
        client = self.ip_control
        if client is None or ip_input != "TV":
            return None
        if client.busy:
            return self.data.ip_channel if self.data else None
        try:
            async with asyncio.timeout(IP_CONTROL_POLL_TIMEOUT):
                return await client.channel()
        except (SamstreamError, TimeoutError) as err:
            # Extra detail only: the input read decides about backing off.
            self.note_contact("ip control: channel failed", type(err).__name__)
            _LOGGER.debug("No channel from %s: %s", self.config_entry.title, err)
        return None

    @property
    def ip_backing_off(self) -> bool:
        """True for a while after the TV did not answer."""
        return time.monotonic() < self._ip_next_try

    @callback
    def async_ip_control_silent(self) -> None:
        """Note that the TV did not answer, and leave it alone for a while."""
        self.ip_answered = False
        self._ip_next_try = time.monotonic() + IP_CONTROL_RETRY

    @callback
    def async_ip_control_rejected(self) -> None:
        """Report that the TV dropped the token; never pair again by ourselves."""
        self._ip_rejected = True
        self.ip_answered = False
        entry = self.config_entry
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{ISSUE_IP_CONTROL}_{entry.entry_id}",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_IP_CONTROL,
            translation_placeholders={"name": entry.title},
        )

    @property
    def ip_control_usable(self) -> bool:
        """True while IP Control is on and the TV still takes the token."""
        return self.ip_control is not None and not self._ip_rejected

    async def async_current_playback(self) -> Playback | None:
        """Playing or paused right now (fresh check); None when unknown."""
        # No secret yet means nothing of ours on the TV could answer.
        secret = self.config_entry.data.get(CONF_TV_SECRET)
        # A silent helper app is not running to be asked.
        if not secret or self.quiet_notifier:
            return None
        return await async_playback(
            self.hass, self.config_entry.data[CONF_HOST], str(secret)
        )

    @callback
    def async_watch_playback(self) -> CALLBACK_TYPE:
        """Ask for playing or paused between polls; returns how to stop."""
        return async_track_time_interval(
            self.hass,
            self._async_poll_playback,
            PLAYBACK_INTERVAL,
            cancel_on_shutdown=True,
        )

    def _watches_playback(self) -> bool:
        """Something that can play is in front, on a TV that can tell."""
        data = self.data
        return (
            data is not None
            and data.is_on
            and data.playback is not None
            and data.app_id not in (SAMSTREAM_APP_ID, TV_HOME_APP)
        )

    async def _async_poll_playback(self, _now: object) -> None:
        if self._reading_playback or self.installing or not self._watches_playback():
            return
        self._reading_playback = True
        try:
            playback = await self.async_current_playback()
        finally:
            self._reading_playback = False
        # One missed answer changes nothing: the next poll drops a gone notifier.
        if playback is None or not self._watches_playback():
            return
        last = self.data.playback
        if last and (last.line, last.state) == (playback.line, playback.state):
            return
        # Not `async_set_updated_data`, for the reason in `async_ocf_updated`.
        self.data = replace(self.data, playback=playback)
        self.async_update_listeners()

    @callback
    def _async_check_notifier(self, state: SamstreamState) -> None:
        """Start the notifier on a TV that is on without it.

        Standby and app updates stop it, and nothing on the TV starts it again
        until Samstream opens; playing or paused would stay unknown till then.
        """
        if not state.is_on:
            self.refused_token = None
        if self.quiet_notifier:
            self._async_quiet_notifier(state)
            return
        if not state.is_on or state.playback is not None:
            self._async_reset_notifier_retry()
            return
        if (
            self._starting_notifier
            or self.installing
            or time.monotonic() < self._notifier_next_try
            or not self.config_entry.data.get(CONF_TV_SECRET)
        ):
            return
        self._starting_notifier = True
        self.config_entry.async_create_background_task(
            self.hass, self._async_start_missing_notifier(), f"{DOMAIN}_notifier"
        )

    @property
    def quiet_notifier(self) -> bool:
        """Whether the helper app is kept off except while it shows something."""
        return bool(self.config_entry.options.get(CONF_QUIET_NOTIFIER, False))

    @callback
    def _async_quiet_notifier(self, state: SamstreamState) -> None:
        """Tell a helper app that has nothing on screen to quit (#12).

        Opening Samstream on the TV starts it too, so a TV that is on is asked on
        every poll; a sleeping one only once, after something was shown on it.
        """
        host = self.config_entry.data[CONF_HOST]
        secret = self.config_entry.data.get(CONF_TV_SECRET)
        used = notifier_in_use(self.hass, host)
        if not secret or used or not (state.is_on or used is False):
            return
        forget_notifier_use(host)
        self.config_entry.async_create_background_task(
            self.hass,
            self._async_quit_idle_notifier(str(secret)),
            f"{DOMAIN}_notifier_quiet",
        )

    async def _async_quit_idle_notifier(self, secret: str) -> None:
        host = self.config_entry.data[CONF_HOST]
        if await async_quit_notifier(self.hass, host, secret):
            self.note_contact("notifier: stopped, silent helper")

    async def async_wake_notifier(self) -> None:
        """Start a silent helper app before giving it something to show."""
        host = self.config_entry.data[CONF_HOST]
        if not self.quiet_notifier or await async_notifier_alive(self.hass, host):
            return
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(NOTIFIER_WAKE_SECONDS):
                if await async_start_notifier(self.hass, self.config_entry):
                    # The timeout above ends the wait for one that never comes up.
                    for _ in range(NOTIFIER_WAKE_SECONDS * 2):
                        if await async_notifier_alive(self.hass, host):
                            return
                        await asyncio.sleep(0.5)

    @callback
    def _async_reset_notifier_retry(self) -> None:
        self._notifier_wait = NOTIFIER_RETRY
        self._notifier_next_try = 0.0

    async def _async_start_missing_notifier(self) -> None:
        entry = self.config_entry
        try:
            # A running one that cannot tell (an unknown TV model) is left alone.
            if not await async_notifier_alive(self.hass, entry.data[CONF_HOST]):
                started = await async_start_notifier(self.hass, entry)
                self.note_contact(
                    "notifier: started" if started else "notifier: start failed"
                )
        finally:
            self._notifier_next_try = (
                time.monotonic() + self._notifier_wait.total_seconds()
            )
            self._notifier_wait = min(self._notifier_wait * 2, NOTIFIER_RETRY_MAX)
            self._starting_notifier = False

    @property
    def local_control_asleep(self) -> bool:
        """Whether local control is leaving this sleeping TV alone (#12)."""
        return self._sleeping

    @callback
    def async_restore_ocf(self) -> None:
        """Give the TV's local-control connection what was saved of it, and a log.

        A Tizen 6.5 TV posts its profile only during setup and refuses the usual
        keep-alive answer (#37): both are kept in the entry, so a restart does not
        cost it a failed connection.
        """
        device = self.ocf_device
        if device is None:
            return
        data = self.config_entry.data
        if CONF_OCF_PROFILE in data:
            device.profile = data[CONF_OCF_PROFILE]
        if CONF_OCF_PROFILE in data or data.get(CONF_OCF_PING_CHANGED):
            device.ping_changed = True
        self._async_limit_ocf_quirk(device)
        device.on_note = self._async_ocf_note

    @callback
    def _async_limit_ocf_quirk(self, device: CloudDevice) -> None:
        """Never give a 2023 or later TV the Tizen 6.5 keep-alive answer (#37).

        A Tizen 9 TV repeats its ping even when the answer is right, so it gets
        marked by mistake, then drops on 2.04; and the mark is saved for good.
        """
        info = self.data.info if self.data is not None else None
        if info is not None and info.year is not None:
            device.standard_only = info.year > LAST_PING_QUIRK_YEAR

    @callback
    def _async_ocf_note(self, event: str, detail: str | None) -> None:
        """Mirror local control's sign-ins and disconnects into the contact log.

        With the TV's power at that moment, and what went over the connection
        (requests, and how many the TV never answered), next to the polls.
        """
        if event not in OCF_LOGGED_EVENTS:
            return
        now = time.monotonic()
        if now - self._ocf_log_window > 60:  # noqa: PLR2004
            if self._ocf_log_left_out:
                self.note_contact(
                    "local control: lines left out",
                    f"{self._ocf_log_left_out} more in a minute; "
                    "the local_control journal has them",
                )
            self._ocf_log_window = now
            self._ocf_log_count = self._ocf_log_left_out = 0
        if self._ocf_log_count >= OCF_LOG_PER_MINUTE:
            self._ocf_log_left_out += 1
            return
        self._ocf_log_count += 1
        device = self.ocf_device
        power = device.state.power if device else None
        self.note_contact(
            f"local control: {event}",
            f"TV power {power}" + (f"; {detail}" if detail else ""),
        )

    def _sleep_gate(self, info: DeviceInfo | None = None) -> bool:
        """Whether local control leaves this TV alone while it sleeps (#12).

        On by default for a 2020 or 2021 Frame, where a night of local control
        was followed by a TV that ignored its own remote; the `ocf_sleep` option
        overrides. Needs local control on.
        """
        if self.ocf_device is None:
            return False
        entry = self.config_entry
        if (option := entry.options.get(CONF_OCF_SLEEP)) is not None:
            return bool(option)
        known = info or (self.data.info if self.data else None)
        return entry_is_sleepy_frame(entry, known)

    @callback
    def _async_note_sleep(self, *, off: bool, info: DeviceInfo | None) -> None:
        """Follow the TV's power for local control: quiet while it sleeps (#12).

        Two polls in a row that find it in standby or silent put it to sleep (one
        if the TV itself said power off over local control); a poll that finds it
        on wakes it. Waking also reads its state again on a connection made while
        it slept, whatever stale power the TV was last known to have.
        """
        device = self.ocf_device
        if device is None:
            return
        if not off:
            self._off_polls = 0
            if self._sleeping:
                self._async_set_sleeping(sleeping=False)
            else:
                device.resume()
            return
        if not self._sleep_gate(info):
            return
        self._off_polls += 1
        if self._off_polls >= SLEEP_POLLS or device.state.power is False:
            self._async_set_sleeping(sleeping=True)

    @callback
    def _async_set_sleeping(self, *, sleeping: bool) -> None:
        if sleeping == self._sleeping:
            return
        self._sleeping = sleeping
        self.note_contact(
            "local control: TV asleep, going quiet"
            if sleeping
            else "local control: TV awake again",
            None,
        )
        self.config_entry.async_create_background_task(
            self.hass,
            async_get_ocf_service(self.hass).async_set_asleep(
                self.config_entry.entry_id, sleeping
            ),
            f"{DOMAIN}_ocf_sleep",
        )

    def ocf_state(self) -> OcfTvState | None:
        """Return the TV's local-control state if it reported within OCF_FRESH."""
        device = self.ocf_device
        if device is None or device.last_seen is None:
            return None
        if time.monotonic() - device.last_seen > OCF_FRESH.total_seconds():
            return None
        return device.state

    def _with_ocf(self, state: SamstreamState) -> SamstreamState:
        """Prefer what the TV itself reports over local control.

        Its input tells Live TV, HDMI and apps apart, which the per-app REST
        `visible` flag cannot (and it lags for seconds after an app opens).
        """
        ocf = self.ocf_state()
        if ocf is None or not state.is_on:
            return replace(state, ocf=None) if state.ocf else state
        app_id, app_name = state.app_id, state.app_name
        if ocf.content_input == "webapp" and ocf.app_id:
            app_id = self._store_app_id(ocf)
            app_name = self.apps.get(app_id) or ocf.content_title or app_id
        elif ocf.content_input:  # Live TV, an HDMI input, ...: no app in front
            app_id = app_name = None
        return replace(
            state,
            ocf=ocf,
            app_id=app_id,
            app_name=app_name,
            volume=state.volume if state.volume is not None else ocf.volume,
            muted=state.muted if state.muted is not None else ocf.muted,
        )

    def _store_app_id(self, ocf: OcfTvState) -> str:
        """Name the app by the ID polling, `launch_app` and automations use.

        Local control reports the Tizen package ID; fall back to it only when
        neither the app's icon, the sdb app list nor its name gives the other.
        """
        tizen_id = ocf.app_id or ""
        if ocf.store_app_id:
            return ocf.store_app_id
        if tizen_id in self.apps:
            return tizen_id
        if listed := self._tizen_ids.get(tizen_id):
            return listed
        title = ocf.content_title
        return next((i for i, name in self.apps.items() if name == title), tizen_id)

    @callback
    def async_ocf_updated(self, _device: CloudDevice) -> None:
        """Push new local-control state to the entities.

        Not `async_set_updated_data`: that resets the poll timer, and the TV
        reports every few seconds, so the power check would never run.
        """
        # The TV's year may only be known now, after a start with the TV off.
        self._async_limit_ocf_quirk(_device)
        self._async_save_profile(_device)
        # A connection made during wake can inherit power=False and skip its
        # OBSERVE reads. Once REST confirmed on, register them immediately,
        # even while a foreground sweep is running. resume() is idempotent.
        if (
            _device.connected
            and not self._sleeping
            and self.data is not None
            and self.data.is_on
            and self.data.info is not None
            and self.data.info.power_on is True
        ):
            _device.resume()
        reported = self.ocf_state()
        self._ocf_foreground_changed.set()
        if (
            reported is not None
            and reported.power is False
            and self.data is not None
            and not self.data.is_on
            and self._sleep_gate()
        ):
            # The TV says off and the poll agrees: no need to wait for a second poll.
            self._async_set_sleeping(sleeping=True)
        if (
            self.data is not None
            and reported is not None
            and reported.power is not None
            and reported.power != self.data.is_on
        ):
            # On/off is only learned by polling; the TV just told us it changed.
            self.hass.async_create_task(self.async_request_refresh())
        if self.data is None or not self.data.is_on:
            return
        state = self._with_ocf(self.data)
        if state != self.data:
            self.data = state
            self.async_update_listeners()

    @callback
    def _async_save_profile(self, device: CloudDevice) -> None:
        """Keep what a Tizen 6.5 TV needs: its profile and its keep-alive quirk (#37).

        It posts the profile only during setup, and a TV that repeated its ping
        would otherwise cost a failed connection after every restart.
        """
        entry = self.config_entry
        if not device.ping_changed:
            return
        data = dict(entry.data)
        data[CONF_OCF_PING_CHANGED] = True
        if device.profile is not None:
            try:
                json.dumps(device.profile)
            except TypeError, ValueError:
                pass
            else:
                data[CONF_OCF_PROFILE] = device.profile
        if data != dict(entry.data):
            self.hass.config_entries.async_update_entry(entry, data=data)

    async def async_current_app(self) -> str | None:
        """App on screen right now (fresh check); None for home or Live TV.

        Someone is waiting on this (a camera, a message): on a slow TV with many
        apps it gives up after FOREGROUND_BUDGET_SECONDS rather than asking about
        every one, as the poll does.
        """
        status = await self._async_foreground(self.data, FOREGROUND_BUDGET_SECONDS)
        return status.app_id if status is not None else None

    async def _async_foreground(
        self, previous: SamstreamState | None, budget: float | None = None
    ) -> AppStatus | None:
        """App on screen: re-check the last one first (one request while it stays)."""
        last = previous.app_id if previous else None
        if last is not None and last in self.apps:
            status = await self.tv.app_status(last)
            if status is not None and status.visible:
                return status
        # Samstream's own app first: it is what a camera or message just opened,
        # and on a slow TV with many apps looking at the rest takes a minute.
        return await self.tv.foreground_app(
            self.apps, first=(SAMSTREAM_APP_ID,), budget=budget
        )

    async def _async_scan_apps(self) -> None:
        """Find installed apps: on first contact, then every APP_SCAN_INTERVAL.

        The TV cannot list its apps, so every known ID is asked about.
        """
        now = time.monotonic()
        if (
            self._apps_scanned_at is not None
            and now - self._apps_scanned_at < APP_SCAN_INTERVAL.total_seconds()
        ):
            return
        listed = await async_list_apps(self.hass, self.config_entry)
        if listed is not None:
            # Developer Mode: the TV lists every app over sdb, so there is nothing
            # left to probe and no need for a manual "extra app IDs" option.
            apps = {app.app_id: app.name for app in listed}
            versions = {app.app_id: app.version for app in listed}
            self._tizen_ids = {app.tizen_id: app.app_id for app in listed}
            self.app_source = "tv"
            missing: list[str] = []
        else:
            # No sdb app list (Developer Mode off): probe the known catalog.
            apps, versions = {}, {}
            self.app_source = "catalog"
            missing = [*KNOWN_APPS]
        if missing:
            try:
                found = await self.tv.installed_apps(missing)
            except SamstreamError as err:
                _LOGGER.debug("App scan on %s failed: %s", self.config_entry.title, err)
                return
            apps |= {app.app_id: app.name for app in found}
            versions |= {app.app_id: app.version for app in found}
        self.apps = apps
        self.app_versions = versions
        self.logos = await async_app_logos(self.hass, apps)
        self._apps_scanned_at = now

    async def async_refresh_tv_settings(self) -> dict[str, TvSetting]:
        """Read the TV's Quick Settings now and show them; raises SamstreamError.

        On request only (button or action): these settings rarely change, so
        they are never polled.
        """
        self.tv_settings = await self.tv.read_settings()
        self.settings_refreshed = dt_util.utcnow()
        self.async_update_listeners()
        return self.tv_settings

    @property
    def apps_scanned(self) -> bool:
        """True once the installed apps have been read from the TV at least once."""
        return self._apps_scanned_at is not None

    async def async_rescan_apps(self) -> None:
        """Scan apps on the next refresh (e.g. right after installing one)."""
        self._apps_scanned_at = None
        # An install stops the notifier: start it without waiting out a retry.
        self._async_reset_notifier_retry()
        await self.async_refresh()
