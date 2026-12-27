"""A local OCF cloud: the TV dials it over TLS (CoAP over TCP) and we read its state.

Once onboarding has pointed a TV's `/CoapCloudConfResURI` `cis` at this server
(and installed our CA and a cloud-UUID ACL entry), the TV signs up, signs in
and then answers the cloud's reads of `/sec/tv/*` (input, app, volume, power,
...), which it refuses on the local DTLS channel. See
docs/ocf-local-protocol.md section 14.

Only TVs that were allowed with `OcfCloud.allow` are served: sign-up and
sign-in must carry that TV's device id and access token (compared in constant
time); anything else gets 4.01 and the connection is closed. The TV drops and
re-dials the connection every few seconds, so each TV is a `CloudDevice` that
outlives its connections and keeps the last state.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import os
import ssl
import time
from collections import Counter, deque
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from aiosamstream.exceptions import OcfError, OcfNotConnectedError

from . import cbor
from .coap_tcp import (
    ABORT,
    CBOR_FORMAT,
    CHANGED,
    CONTENT,
    CONTENT_FORMAT,
    CSM,
    CSM_MAX_MESSAGE_SIZE,
    GET,
    OBSERVE,
    PING,
    PONG,
    POST,
    RELEASE,
    UNAUTHORIZED,
    URI_QUERY,
    VALID,
    CoapError,
    FrameReader,
    Message,
    code_text,
    encode,
    is_request,
    is_success,
    path_options,
    uint,
)
from .state import (
    AUDIO,
    CHANNEL,
    CONTENT_INFO,
    DEVICE_COMMAND,
    INPUT_SOURCE,
    LAUNCH_APP,
    MEDIA_OUTPUT,
    PICTURE_MODE,
    SOUND_MODE,
    STATE_RESOURCES,
    SWITCH,
    SWITCH_ART,
    VIRTUAL_REMOTE,
    OcfTvState,
    apply,
)

_LOGGER = logging.getLogger(__name__)

SIGN_UP = "/oic/account"
SIGN_IN = "/oic/account/session"
TOKEN_REFRESH = "/oic/account/tokenrefresh"
PUBLISH = "/oic/rd"
KEEP_ALIVE = "/oic/ping"
PROFILE = "/oic/account/profile/device"

AUTH_DEADLINE = 15.0  # a connection must sign in within this, or it is closed
IDLE_PING = 20.0  # send a ping after this much silence; the TV never closes for it
READ_INTERVAL = 5.0  # register for the state at most this often across reconnects
REFRESH_INTERVAL = 20.0  # re-read what the TV does not push, and prove it is there
MEDIA_SETTLE_SECONDS = 1.5  # allow the input or app switch to complete
REQUEST_TIMEOUT = 10.0
# A TV that accepted a keep-alive sends the next one minutes later; the same ping
# again within this means it did not take our answer.
PING_RETRY = 30.0
PINGS_SHOWN = 4  # keep-alive pings listed per connection
MAX_CONNECTIONS = 8
MAX_PENDING = 64
# Large enough for the biggest replies (/oic/res); at 1152 the Frame dropped
# the connection instead of answering it.
_CSM_SIZE = 1 << 16
# Long-lived: with 3600 or -1 the TV refreshed its token at every sign-in, and a
# refresh makes it sign out and dial again (a reconnect every second).
_TOKEN_EXPIRY = 365 * 24 * 3600

Listener = Callable[["CloudDevice"], None]


def _decode(payload: bytes) -> Any:
    if not payload:
        return None
    try:
        return cbor.loads(payload)
    except cbor.CborError:
        return None


def _signal_text(message: Message) -> str:
    """Show a signalling message (Release, Abort, ...) as text: reason and options.

    The payload is the sender's reason in plain UTF-8, not CBOR.
    """
    text = message.payload.decode("utf-8", errors="replace").strip()
    options = []
    for number, value in message.options:
        shown = value.decode("utf-8", errors="replace")
        options.append(
            f"{number}={shown if shown.isprintable() and shown else value.hex()}"
        )
    return " ".join(
        part
        for part in (text, f"options: {', '.join(options)}" if options else "")
        if part
    )


def _keep_alive_answer(device: CloudDevice, body: Any) -> tuple[int, Any]:
    """Answer the TV's POST to `/oic/ping`: (code, body).

    The TV sends two kinds: `{"inarray": [1, 8, 59]}` (its interval list) and
    `{"in": 8}` (the interval it chose). A TV that has not shown it refuses it
    gets 2.03 with no body, as before. Once it has (`ping_changed`, a Tizen 6.5 TV
    that hangs up on 2.03) both get 2.04 with the TV's own value sent back.

    What is verified: 2.03 with no body keeps a QN800C connected, and 2.04 `{}`
    made it hang up. A Tizen 6.5 TV hangs up 25-50 ms after 2.03 (#37). Whether
    that TV takes the echo is an experiment: TizenRT's `things_ping.c` counts only
    2.04 as success for the interval update, and IoTivity 1.2 answers 2.04 with
    `{"in": interval}`, per the #37 reporter's reading of the sources.
    """
    if not device.quirk:
        return VALID, None
    if isinstance(body, dict):
        values = body.get("inarray")
        if (
            isinstance(values, list)
            and values
            and all(type(v) is int and 1 <= v <= 60 for v in values)  # noqa: PLR2004
        ):
            return CHANGED, {"inarray": values}
        interval = body.get("in")
        if type(interval) is int:
            return CHANGED, {"in": interval}
    return CHANGED, None


def _field(body: Any, key: str) -> str:
    value = body.get(key) if isinstance(body, dict) else None
    return value if isinstance(value, str) else ""


# Not read by `read_all`: security, account and discovery plumbing.
_NOT_READ = ("/oic/sec/", "/oic/account", "/oic/rd", "/oic/res")
# Resources a Samsung TV listed in /oic/res (QN800C), for when the index cannot be
# read. Without logs, camera frames, provisioning and security resources.
KNOWN_HREFS: tuple[str, ...] = (
    # First: its `laststatus` is a ring of the TV's last ten cloud events, and the
    # Easy Setup reads later in `read_all` each write one that pushes the rest out.
    "/sec/provisioninginfo",
    "/oic/d",
    "/oic/p",
    "/sec/languagelist",
    "/autoreconnect/ap",
    "/sec/tv/switch/binary",
    "/sec/tv/contentinfo",
    "/sec/tv/remotecontrol",
    "/sec/tv/virtualremote",
    "/sec/tv/audio",
    "/sec/tv/mediaInput",
    "/sec/tv/mode/picture",
    "/sec/tv/mode/sound",
    "/sec/tv/deviceinfo",
    "/sec/tv/inputsource",
    "/sec/tv/inputsourcelist",
    "/sec/tv/channel",
    "/sec/tv/launchapp",
    "/sec/tv/launchnativeapp",
    "/sec/tv/ime",
    "/sec/tv/searchonweb",
    "/sec/tv/uicontrol",
    "/sec/tv/showmenu",
    "/sec/tv/optioncontrol",
    "/sec/tv/searchall",
    "/sec/tv/appdata/ambientapp",
    "/sec/tv/appdata/oobe",
    "/sec/tv/appdata/ssoservice",
    "/sec/tv/appdata/ub",
    "/sec/tv/appdata/contentsapp",
    "/sec/tv/appdata/aodBrowser",
    "/sec/tv/appdata/ambient-ua-agent",
    "/sec/tv/appdata/mobilebff",
    "/sec/tv/appdata/remote-server",
    "/sec/tv/appdata/mledmultiview",
    "/sec/tv/appdata/lighthomeapp",
    "/sec/tv/appdata/ezcalapp",
    "/sec/tv/appdata/stmap",
    "/sec/tv/appdata/csftservice",
    "/sec/tv/appdata/tlog-ua-agent",
    "/sec/tv/onsupport",
    "/capability/custom.ocfResourceVersion/main/0",
    "/sec/tv/msoinfo",
    "/sec/tv/virtualgamepad/info",
    "/sec/tv/tvonwithmobile/enable",
    "/sec/tv/iotHub",
    "/sec/tv/batteryinfo",
    "/sec/tv/plugin/first_launch",
    "/devicelog/connectioninfo",
    "/capability/sec.diagnosticsInformation/main/0",
    "/sec/tv/thingstatus",
    "/capability/sec.wifiConfiguration/main/0",
    "/capability/samsungim.fixedFindNode/main/0",
    "/capability/samsungim.findNodeGeolocation/main/0",
    "/sec/tv/tapview",
    "/sec/tv/switch/ambient",
    "/content/renderer",
    "/capability/bixbyCommand/main/0",
    "/sec/mde",
    "/sec/tv/category/tv",
    "/sec/tv/display/orientation",
    "/sec/tv/support/features",
    "/irblasterRemoteControl",
    "/irblasterRemoteDevice",
    "/energy/consumption/vs/0",
    "/energy/demandResponseLoadControl/vs/0",
    "/capability/custom.energyType/main/0",
    "/sound/detection/vs/0",
    "/sensor/state/vs/0",
    "/light/sensor/brightness/vs/0",
    "/capability/motion/vs/0",
    "/childdevices/lifecycle",
    "/sec/tv/connectioncontrol/info",
    "/sec/tv/camera/status",
    "/sec/tv/camera/context",
    "/sec/tv/ambient/info",
    "/sec/tv/light/control",
    "/sec/tv/automation/light/control",
    "/sec/tv/mediaOutput",
    "/sec/tv/switch/art",
    "/sec/tv/qsymphony",
    "/sec/tv/networkinfo",
    "/edgeclient/operation/vs/0",
    "/edgeclient/info/vs/0",
)


def _links(index: Any) -> list[dict[str, Any]]:
    """Flatten an `/oic/res` body (bare links, or baseline entries with `links`)."""
    out: list[dict[str, Any]] = []
    for item in index if isinstance(index, list) else [index]:
        if not isinstance(item, dict):
            continue
        nested = item.get("links")
        if isinstance(nested, list):
            out.extend(link for link in nested if isinstance(link, dict))
        elif "href" in item:
            out.append(item)
    return out


class CloudDevice:
    """One allowed TV: its last known state and its current connection, if any."""

    def __init__(
        self, token: str, notify: Listener, device_id: str | None = None
    ) -> None:
        """Remember the token the TV must present; its id is learned at sign-up."""
        self.device_id = device_id
        self._token = token
        self._notify = notify
        self.state = OcfTvState()
        self.host: str | None = None
        self.last_seen: float | None = None
        # Whether the input was reported on the connection the TV has now.
        self.media_current = False
        self._session: _Session | None = None
        self._connected = asyncio.Event()
        self._last_read = 0.0
        # Answers to the TV's own requests, by path: (CoAP code, body). For
        # finding what the TV expects of its cloud; unset paths get the defaults.
        self.replies: dict[str, tuple[int, Any]] = {}
        # Whether sign-in starts our OBSERVE reads of the state resources.
        self.observe_state = True
        # Set for a TV that refuses 2.03 to its keep-alive (Tizen 6.5, issue #37).
        self.ping_changed = False
        # Set for a TV known to want the usual answers (2023 and later): a mark
        # learned from a repeated ping is neither set nor acted on.
        self.standard_only = False
        self.profile: Any = None  # the device profile such a TV posted to us
        # Send this TV nothing of our own while set: no OBSERVE reads at sign-in, no
        # re-reads, no idle pings (issue #12). It still answers what the TV asks.
        self.quiet = False
        # Seconds between our re-reads while the TV is awake; slower spares a TV that
        # cannot take the default load (issue #12); None means REFRESH_INTERVAL.
        self.refresh_interval: float | None = None
        # Set (with `quiet`) while the TV sleeps and the caller wants it left alone:
        # its sign-in is then closed without any reply. See `resume`.
        self.asleep = False
        # Called with every journal line (event, detail), for a caller's own log.
        self.on_note: Callable[[str, str | None], None] | None = None
        # What happened with this TV's connection, oldest first, for a bug report
        # (UTC times, no addresses): connects, how each connection ended and what
        # went over it, and every change of the TV's power state we were told of.
        self.journal: deque[dict[str, Any]] = deque(maxlen=300)

    @property
    def quirk(self) -> bool:
        """Whether this TV gets the Tizen 6.5 keep-alive answer (#37)."""
        return self.ping_changed and not self.standard_only

    def note(self, event: str, detail: str | None = None) -> None:
        """Add one line to the journal."""
        self.journal.append(
            {
                # Not "at": diagnostics redact that key (it is the cloud token's).
                "time": datetime.now(UTC).isoformat(timespec="seconds"),
                "event": event,
                "detail": detail,
            }
        )
        if self.on_note is not None:
            self.on_note(event, detail)

    @property
    def connected(self) -> bool:
        """Whether the TV holds a signed-in connection right now."""
        return self._session is not None

    def drop(self) -> None:
        """Close the TV's connection; it dials again and re-syncs."""
        if self._session is not None:
            self._session.close("dropped on request")

    def resume(self) -> None:
        """Send to the TV again now it is awake, and read its state if that was skipped.

        A connection made while the TV was quiet or reported off never registered
        its OBSERVE reads, and the power state they would correct stays stale, so
        this registers them on the live connection whatever the state says.
        Harmless to call again: a connection registers once.
        """
        self.quiet = False
        self.asleep = False
        if self._session is not None:
            self._session.catch_up()

    def token_matches(self, token: str) -> bool:
        """Constant-time check of the token the TV presented."""
        return hmac.compare_digest(token.encode(), self._token.encode())

    def _attach(self, session: _Session) -> None:
        old = self._session
        if old is not None and old is not session:
            # The old connection's own end is never journaled (it is no longer
            # the current one), so say here how it went.
            old.close("replaced by a newer connection from the TV")
            self.note("replaced", old.summary())
        self._session = session
        self.host = session.peer
        self.last_seen = time.monotonic()
        # What it showed before is kept, but is not known to be current.
        self.media_current = False
        self._connected.set()
        self.note("connected")
        self._notify(self)

    def _detach(self, session: _Session, event: str = "disconnected") -> None:
        if self._session is session:
            self._session = None
            self.media_current = False
            self._connected.clear()
            self.note(event, session.summary())
            self._notify(self)

    def _update(self, href: str, body: Any) -> None:
        now_current = not self.media_current and href in (INPUT_SOURCE, CONTENT_INFO)
        self.media_current = self.media_current or now_current
        self.last_seen = time.monotonic()
        state = apply(self.state, href, body)
        if now_current or state != self.state:
            if state.power != self.state.power:
                self.note("tv power", f"{self.state.power} -> {state.power}")
            self.state = state
            self._notify(self)

    async def _wait_to_read(self) -> None:
        """Space out registrations when the TV re-dials in quick succession."""
        wait = self._last_read + READ_INTERVAL - time.monotonic()
        await asyncio.sleep(max(0.0, wait))
        self._last_read = time.monotonic()

    async def request(
        self,
        code: int,
        href: str,
        body: Any = None,
        *,
        timeout: float = REQUEST_TIMEOUT,  # noqa: ASYNC109
    ) -> tuple[int, Any]:
        """Send one request down the TV's connection: (response code, body).

        Waits for the TV to (re)connect within `timeout`, as it re-dials every
        few seconds.
        """
        try:
            async with asyncio.timeout(timeout):
                await self._connected.wait()
                session = self._session
                if session is None:
                    raise OcfNotConnectedError(self.device_id or "TV")
                reply = await session.request(code, href, body)
                if code == GET and self._session is not session:
                    msg = "OCF connection changed during read"
                    raise OcfNotConnectedError(msg)
                if (
                    code == POST
                    and href in (INPUT_SOURCE, LAUNCH_APP)
                    and self._session is session
                    and not self.quiet
                    and not self.asleep
                ):
                    session.refresh_media()
        except TimeoutError as err:
            msg = f"no answer from {self.device_id} for {href}"
            raise OcfNotConnectedError(msg) from err
        return reply.code, _decode(reply.payload)

    async def push(
        self,
        path: str,
        body: Any,
        *,
        timeout: float = REQUEST_TIMEOUT,  # noqa: ASYNC109
    ) -> list[str]:
        """Notify the TV on its own subscription to `path`; return what it holds.

        Waits for a connection that has subscribed (the TV re-dials often).
        """
        try:
            async with asyncio.timeout(timeout):
                while True:
                    await self._connected.wait()
                    session = self._session
                    if session is not None and session.push(path, body):
                        return sorted(session.subscriptions)
                    await asyncio.sleep(0.2)
        except TimeoutError as err:
            msg = f"{self.device_id} has no subscription to {path}"
            raise OcfNotConnectedError(msg) from err

    async def read_all(
        self,
        *,
        timeout: float = 3.0,  # noqa: ASYNC109
        reconnect_wait: float = 30.0,
    ) -> dict[str, Any]:
        """Read every resource the TV offers, for diagnostics and model discovery.

        The resources known from other models come first, then the TV's own
        index (`/oic/res`) and what only it lists. One at a time; the TV re-dials
        now and then, so a read cut short is tried once more after it is back,
        and only a TV that stays away ends the read. Security, account and
        discovery resources are skipped; one that cannot be read records why.
        """
        resources: dict[str, Any] = {}
        dropped: list[str] = []

        async def read(href: str) -> bool:
            return await self._read_one(
                href, resources, dropped, timeout, reconnect_wait
            )

        def finish(
            index: str, links: list[dict[str, Any]], more: list[str]
        ) -> dict[str, Any]:
            return {
                "index": index,
                "links": [
                    {key: link.get(key) for key in ("href", "rt", "if")}
                    for link in links
                ],
                "only_in_index": more,
                "dropped_after": dropped,
                "resources": resources,
            }

        for href in KNOWN_HREFS:
            if not await read(href):
                return finish("not read: the TV went away", [], [])
        going = await read("/oic/res")
        index = resources.pop("/oic/res")
        failed = isinstance(index, dict) and "error" in index
        links = [] if failed else _links(index)
        more = sorted(
            {
                ref
                for link in links
                if isinstance(ref := link.get("href"), str)
                and not ref.startswith(_NOT_READ)
            }
            - set(resources)
        )
        for href in more if going else ():
            if not await read(href):
                break
        return finish(index["error"] if failed else "ok", links, more)

    async def _read_one(
        self,
        href: str,
        resources: dict[str, Any],
        dropped: list[str],
        timeout: float,  # noqa: ASYNC109
        reconnect_wait: float,
    ) -> bool:
        """Store one resource for `read_all`; False when the TV did not come back."""
        for _attempt in range(2):
            try:
                code, body = await self.request(GET, href, timeout=timeout)
            except OcfError as err:
                resources[href] = {"error": str(err)}
                if self.connected:
                    return True
                dropped.append(href)
                if not await self.wait_connected(reconnect_wait):
                    return False
                continue
            resources[href] = body if is_success(code) else {"error": code_text(code)}
            return True
        return True

    async def wait_connected(self, wait: float) -> bool:
        """Wait for the TV to (re)connect; False if it does not within `wait`.

        A TV re-dials the cloud every so often, so a moment without a connection
        is normal.
        """
        try:
            async with asyncio.timeout(wait):
                await self._connected.wait()
        except TimeoutError:
            return False
        return True

    async def get(self, href: str) -> Any:
        """Read a resource; raise `OcfError` unless it answers 2.xx."""
        code, body = await self.request(GET, href)
        if not is_success(code):
            msg = f"{href} answered {code_text(code)}"
            raise OcfError(msg)
        self._update(href, body)
        return body

    async def post(self, href: str, body: dict[str, Any]) -> int:
        """Send a command and return its response code.

        The code is returned, not raised: Samsung's actuators often answer 4.00
        even though they carried the command out.
        """
        code, _ = await self.request(POST, href, body)
        return code

    async def set_sensor(self, name: str, *, enabled: bool) -> int:
        """Switch one of the TV's sensors: "Light" or "SoundRecognition".

        The TV takes the sensor's own entry (docs section 16): the SmartThings
        app's `{"name", "status"}` body is only accepted through its cloud route.
        """
        entry = {"name": name, "enabled": enabled, "deviceId": ""}
        return await self.post(
            "/sensor/state/vs/0", {"x.com.samsung.vd.sensorType": [entry]}
        )

    async def set_power(self, *, on: bool) -> int:
        """Turn the screen on or off (`oic.r.switch.binary`)."""
        return await self.post(SWITCH, {"value": on})

    async def set_volume(self, level: int) -> int:
        """Absolute volume, 0-100."""
        return await self.post(AUDIO, {"volume": max(0, min(100, level))})

    async def set_mute(self, *, muted: bool) -> int:
        """Mute or unmute."""
        return await self.post(AUDIO, {"mute": muted})

    async def select_input(self, source_id: str) -> int:
        """Switch to an input by its id (`dtv`, `HDMI1`, ...) from `input_sources`."""
        return await self.post(
            INPUT_SOURCE, {"x.com.samsung.tv.currentMode": source_id}
        )

    async def set_picture_mode(self, mode_id: str) -> int:
        """Picture mode by id, from `picture_modes`."""
        return await self.post(PICTURE_MODE, {"x.com.samsung.tv.currentMode": mode_id})

    async def set_sound_mode(self, mode_id: str) -> int:
        """Sound mode by id, from `sound_modes`."""
        return await self.post(SOUND_MODE, {"x.com.samsung.tv.currentMode": mode_id})

    async def set_sound_output(self, output_id: str) -> int:
        """Sound output (TV speaker, soundbar, ...) by id, from `sound_outputs`."""
        code, body = await self.request(
            POST, MEDIA_OUTPUT, {"curMediaOutput": output_id}
        )
        # Some TVs ignore this write (#48): keep their answer for the report.
        _LOGGER.debug("Sound output %r: %s %r", output_id, code_text(code), body)
        return code

    async def send_key(self, key: str) -> int:
        """Press a remote key such as `KEY_HOME`."""
        return await self.post(VIRTUAL_REMOTE, {"x.com.samsung.control.remote": key})

    async def launch_app(self, app_id: str) -> int:
        """Open an app by its Tizen id."""
        return await self.post(LAUNCH_APP, {"x.com.samsung.launchapp.appId": app_id})

    async def art_mode_on(self) -> int:
        """Frame: go to Art Mode (leaving it is the power key)."""
        return await self.post(SWITCH_ART, {"x.com.samsung.tv.requestor": "samstream"})

    async def restart_agent(self) -> None:
        """Restart the TV's SmartThings service, which re-dials the cloud.

        The TV then asks on screen whether to allow the reconnect, so only on
        request (Configure). It restarts before answering: a lost connection
        is success.
        """
        with contextlib.suppress(OcfNotConnectedError):
            await self.post(
                DEVICE_COMMAND, {"x.com.samsung.devicelog.command": "restartThing"}
            )


class _Session:
    """One TLS connection from a TV."""

    def __init__(
        self,
        cloud: OcfCloud,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        self._cloud = cloud
        self._reader = reader
        self._writer = writer
        peer = writer.get_extra_info("peername")
        self.peer: str = peer[0] if peer else "?"
        self._frames = FrameReader()
        self._pending: dict[bytes, asyncio.Future[Message]] = {}
        self._observed: dict[bytes, str] = {}
        # Resources the TV answered without agreeing to push their changes.
        self._unpushed: set[str] = set()
        self._reads: dict[str, bytes] = {}  # the token each of them is re-read with
        self._keeper: asyncio.Task[None] | None = None
        self._media_refresh: asyncio.TimerHandle | None = None
        # The TV's own OBSERVE requests to us, by path (e.g. /service/observe).
        self.subscriptions: dict[str, bytes] = {}
        self._observe_seq = 1
        self.device: CloudDevice | None = None
        self._opened = time.monotonic()
        # What went over this connection, for `summary`.
        self._sent = 0
        self._received = 0
        self._bytes_out = 0
        self._bytes_in = 0
        self._pings = 0
        self._last_ping: tuple[bytes, float] | None = None
        self._ping_answers: list[str] = []
        self._asked: Counter[str] = Counter()
        # Requests of ours (reads, commands) and which of them the TV never answered.
        self._requests = 0
        self._outstanding: set[bytes] = set()
        # Our OBSERVE reads of the state are registered (once per connection).
        self._registered = False
        self._signed_out = False
        # How this connection ended; the first reason given is kept.
        self._end: str | None = None

    def summary(self) -> str:
        """One line on this connection: its length, traffic and what the TV asked."""
        asked = ", ".join(f"{p} x{n}" for p, n in self._asked.most_common(6))
        unanswered = sorted(
            href for href, token in self._reads.items() if token in self._outstanding
        )
        named = f" ({', '.join(unanswered[:4])})" if unanswered else ""
        pings = "; ".join(self._ping_answers)
        return (
            f"lasted {time.monotonic() - self._opened:.0f} s; we sent "
            f"{self._sent} messages ({self._bytes_out} bytes, {self._pings} of them "
            f"pings; {self._requests} requests, {len(self._outstanding)} never "
            f"answered{named}), the TV sent {self._received} ({self._bytes_in} bytes); "
            f"the TV asked: {asked or 'nothing'}; "
            f"{f'its pings: {pings}; ' if pings else ''}"
            f"ended: {self._end or 'not yet'}"
        )

    def _note_end(self, reason: str) -> None:
        """Say how the connection ended (the first reason wins)."""
        if self._end is None:
            self._end = reason

    def close(self, reason: str = "closed by us") -> None:
        """Close the connection; `reason` is how it will be recorded as ended."""
        self._note_end(reason)
        self._cancel_media_refresh()
        self._writer.close()

    def _stop_keeper(self) -> None:
        if self._keeper is not None:
            self._keeper.cancel()
            self._keeper = None

    def _send(self, message: Message) -> None:
        _LOGGER.debug(
            "OCF cloud: -> %s %s %s %s",
            self.peer,
            code_text(message.code),
            message.path or message.token.hex(),
            len(message.payload),
        )
        if not self._writer.is_closing():
            data = encode(message)
            self._sent += 1
            self._bytes_out += len(data)
            self._writer.write(data)

    def _reply(
        self, request: Message, code: int, body: Any = None, *, observe: bool = False
    ) -> None:
        options: list[tuple[int, bytes]] = []
        if observe:
            options.append((OBSERVE, uint(self._observe_seq)))
            self._observe_seq += 1
        payload = b""
        if body is not None:
            options.append((CONTENT_FORMAT, bytes([CBOR_FORMAT])))
            payload = cbor.dumps(body)
        self._send(Message(code, request.token, tuple(options), payload))

    def push(self, path: str, body: Any) -> bool:
        """Send a notification on one of the TV's own subscriptions."""
        token = self.subscriptions.get(path)
        if token is None:
            return False
        self._reply(Message(CONTENT, token), CONTENT, body, observe=True)
        return True

    async def request(self, code: int, href: str, body: Any = None) -> Message:
        if len(self._pending) >= MAX_PENDING:
            msg = "too many requests in flight"
            raise OcfError(msg)
        token = os.urandom(4)
        options = path_options(href)
        payload = b""
        if body is not None:
            options.append((CONTENT_FORMAT, bytes([CBOR_FORMAT])))
            payload = cbor.dumps(body)
        future: asyncio.Future[Message] = asyncio.get_running_loop().create_future()
        self._pending[token] = future
        self._sent_request(token)
        try:
            self._send(Message(code, token, tuple(options), payload))
            return await future
        finally:
            self._pending.pop(token, None)

    def _sent_request(self, token: bytes) -> None:
        self._requests += 1
        self._outstanding.add(token)

    def _observe_state(self) -> None:
        """Register OBSERVE on the state resources; the first reply is the value."""
        if self._registered:
            return
        self._registered = True
        for href in STATE_RESOURCES:
            token = os.urandom(4)
            self._observed[token] = href
            self._sent_request(token)
            options = [(OBSERVE, b""), *path_options(href)]
            self._send(Message(GET, token, tuple(options)))

    def catch_up(self) -> None:
        """Register the OBSERVE reads now if this connection has not yet.

        For a TV that is awake again: whatever its stored power says, its
        first reply corrects it.
        """
        if self.device is not None and self.device.observe_state:
            self._observe_state()

    async def _keep_current(self, device: CloudDevice) -> None:
        """Subscribe to the state on this connection, then keep it current.

        Subscriptions live on one connection, so every signed-in one registers
        its own. The TV pushes only some resources (not volume, channel or the
        picture and sound modes), so those are read again every so often. So is
        the content info: its answers show the TV is still there while nothing
        changes, as it does not answer CoAP pings.
        """
        await device._wait_to_read()  # noqa: SLF001
        if not self._silent():
            self._observe_state()
        while not self._writer.is_closing():
            await asyncio.sleep(device.refresh_interval or REFRESH_INTERVAL)
            if self._silent():
                continue
            self._observe_state()  # no-op unless it was skipped while silent
            for href in STATE_RESOURCES:
                if href == CONTENT_INFO or href in self._unpushed:
                    self._read_again(href)

    def _tv_is_off(self) -> bool:
        """Tell whether the TV reported power off: then nothing is sent to it.

        A Frame left asking all night was dead in the morning (issue #12).
        """
        return self.device is not None and self.device.state.power is False

    def _silent(self) -> bool:
        """Whether nothing of our own is sent now: quiet, or the TV said it is off."""
        return (self.device is not None and self.device.quiet) or self._tv_is_off()

    def _cancel_media_refresh(self) -> None:
        if self._media_refresh is not None:
            self._media_refresh.cancel()
            self._media_refresh = None

    def refresh_media(self) -> None:
        """Re-read input/content/channel now and once the switch has settled."""
        self._cancel_media_refresh()
        self._read_media()
        self._media_refresh = asyncio.get_running_loop().call_later(
            MEDIA_SETTLE_SECONDS, self._read_media
        )

    def _read_media(self) -> None:
        if (
            self.device is None
            or self.device._session is not self  # noqa: SLF001
            or self.device.quiet
            or self.device.asleep
            or self._writer.is_closing()
        ):
            return
        for href in (INPUT_SOURCE, CONTENT_INFO, CHANNEL):
            self._read_again(href)

    def _read_again(self, href: str) -> None:
        token = self._reads.get(href)
        if token is None:
            token = self._reads[href] = os.urandom(4)
            self._observed[token] = href
        self._sent_request(token)
        self._send(Message(GET, token, tuple(path_options(href))))

    def _authorise(self, request: Message, body: Any, token_key: str) -> bool:
        device = self._cloud.match(_field(body, "di"), _field(body, token_key))
        if device is None:
            _LOGGER.warning("OCF cloud: refused a device from %s", self.peer)
            self._reply(request, UNAUTHORIZED)
            self.close("refused: wrong device id or token (4.01 sent)")
            return False
        self.device = device
        return True

    def _on_request(self, request: Message) -> None:
        path = request.path
        body = _decode(request.payload)
        if path not in (SIGN_UP, SIGN_IN, TOKEN_REFRESH):
            self._asked[path] += 1
        if path in (SIGN_UP, SIGN_IN, TOKEN_REFRESH):
            self._on_account(request, path, body)
            return
        if self.device is None:
            if any(d.host == self.peer for d in self._cloud.devices.values()):
                # A TV we know sometimes asks before signing in again (#37).
                # A 4.01 makes it forget its cloud, so close without a reply.
                self.close(f"{path} asked before sign-in (no reply sent)")
                return
            self._reply(request, UNAUTHORIZED)
            return
        # What the TV asks of its cloud (never the account paths: tokens).
        _LOGGER.debug(
            "OCF cloud: %s asks %s %s?%s%s %s",
            self.peer,
            request.code,
            path,
            "&".join(q.decode(errors="replace") for q in request.values(URI_QUERY)),
            " (observe)" if request.has(OBSERVE) else "",
            str(body)[:600],
        )
        if request.code == GET and request.has(OBSERVE):
            self.subscriptions[path] = request.token
        self._answer(self.device, request, path, body)

    def _answer(
        self, device: CloudDevice, request: Message, path: str, body: Any
    ) -> None:
        """Reply to what a signed-in TV asks of its cloud."""
        if path == PROFILE and request.code != GET:
            device.profile = body
        if path == KEEP_ALIVE and request.code != GET:
            self._check_ping_retry(device, request.payload)
        if path in device.replies:
            code, answer = device.replies[path]
            observe = request.code == GET and request.has(OBSERVE)
            self._reply(request, code, answer, observe=observe)
        elif (
            request.code == GET
            and path == PROFILE
            and device.ping_changed
            and device.profile is not None
        ):
            # A Tizen 6.5 TV hangs up on an empty profile; give it its own back.
            self._reply(request, CONTENT, device.profile, observe=request.has(OBSERVE))
        elif request.code == GET:
            # The TV's own sync GETs must be answered 2.05 (2.04 makes it drop us).
            self._reply(request, CONTENT, {}, observe=request.has(OBSERVE))
        elif path == KEEP_ALIVE:
            code, answer = _keep_alive_answer(device, body)
            self._note_ping(body, code)
            self._reply(request, code, answer)
        elif path == PUBLISH:
            self._reply(request, CHANGED, body if isinstance(body, dict) else {})
        else:
            self._reply(request, CHANGED, {})

    def _note_ping(self, body: Any, code: int) -> None:
        """Keep the first few keep-alive pings and our answers, for `summary`."""
        if len(self._ping_answers) >= PINGS_SHOWN or not isinstance(body, dict):
            return
        asked = {k: body[k] for k in ("in", "inarray") if k in body}
        self._ping_answers.append(f"{str(asked)[:40]} -> {code >> 5}.{code & 31:02d}")

    def _check_ping_retry(self, device: CloudDevice, ping: bytes) -> None:
        now = time.monotonic()
        last, self._last_ping = self._last_ping, (ping, now)
        if device.standard_only or device.ping_changed or last is None:
            return
        if last[0] == ping and now - last[1] < PING_RETRY:
            device.ping_changed = True
            device.note("keep-alive", "the TV repeated its ping; answering 2.04 now")

    def _on_account(self, request: Message, path: str, body: Any) -> None:
        """Sign-up, sign-in and token refresh: the only paths served before sign-in."""
        _LOGGER.debug(
            "OCF cloud: %s account %s keys=%s",
            self.peer,
            path,
            sorted(body) if isinstance(body, dict) else type(body).__name__,
        )
        if path == SIGN_UP:
            if self._authorise(request, body, "accesstoken"):
                self._reply(request, CHANGED, self._cloud.sign_up_reply(body))
        elif path == SIGN_IN:
            if self._authorise(request, body, "accesstoken") and self.device:
                self._on_sign_in(request, body, self.device)
        elif self._authorise(request, body, "refreshtoken"):  # token refresh
            token = _field(body, "refreshtoken")
            self._reply(
                request,
                CHANGED,
                {
                    "accesstoken": token,
                    "refreshtoken": token,
                    "tokentype": "bearer",
                    "expiresin": _TOKEN_EXPIRY,
                },
            )

    def _on_sign_in(self, request: Message, body: Any, device: CloudDevice) -> None:
        """`login` False is the TV signing out: answer, and no longer hold it."""
        if isinstance(body, dict) and body.get("login") is False:
            # Not a new sign-in (#12): it must not become the current connection,
            # start our reads, or count as a connection that ended.
            self._reply(request, CHANGED, {})
            self._signed_out = True
            self._stop_keeper()
            device._detach(self, "signed out")  # noqa: SLF001
            return
        if device.asleep:
            # A sleeping TV is left alone: no answer at all, and never 4.01, which
            # makes a TV forget its cloud.
            device.note("sign-in ignored", "the TV is asleep; closed without a reply")
            self.close("sign-in ignored while the TV is asleep (no reply sent)")
            return
        self._reply(request, CHANGED, {"expiresin": _TOKEN_EXPIRY})
        device._attach(self)  # noqa: SLF001
        if device.observe_state:
            self._stop_keeper()
            self._keeper = asyncio.create_task(self._keep_current(device))

    def _on_response(self, message: Message) -> None:
        self._outstanding.discard(message.token)
        future = self._pending.get(message.token)
        if future is not None:
            if not future.done():
                future.set_result(message)
            return
        href = self._observed.get(message.token)
        if (
            href
            and self.device
            and self.device._session is self  # noqa: SLF001
            and is_success(message.code)
        ):
            if not message.has(OBSERVE):
                self._unpushed.add(href)
            self.device._update(href, _decode(message.payload))  # noqa: SLF001

    def _dispatch(self, message: Message) -> None:
        signalling = message.code in (CSM, PING, PONG, RELEASE, ABORT)
        if not is_request(message.code):
            _LOGGER.debug(
                "OCF cloud: <- %s %s %s options=%s %s",
                self.peer,
                code_text(message.code),
                message.token.hex(),
                [(n, v[:40]) for n, v in message.options],
                _signal_text(message)
                if signalling
                else (_decode(message.payload) if message.payload else ""),
            )
        if message.code == PING:
            self._send(Message(PONG, message.token))
        elif message.code in (CSM, PONG):
            pass
        elif message.code in (RELEASE, ABORT):
            # A signalling payload is text (the reason), never CBOR.
            kind = "Release" if message.code == RELEASE else "Abort"
            self.close(
                f"the TV sent {code_text(message.code)} {kind}: "
                f"{_signal_text(message) or 'no reason given'}"
            )
        elif is_request(message.code):
            self._on_request(message)
        elif message.code >= 0x40:  # noqa: PLR2004
            self._on_response(message)

    async def _receive(self) -> None:
        deadline = time.monotonic() + AUTH_DEADLINE
        while not self._writer.is_closing():
            if self.device is None and time.monotonic() > deadline:
                self._note_end(f"no sign-in within {AUTH_DEADLINE:.0f} s")
                return
            try:
                async with asyncio.timeout(IDLE_PING):
                    chunk = await self._reader.read(8192)
            except TimeoutError:
                if self._silent():
                    continue
                self._pings += 1
                self._send(Message(PING, os.urandom(2)))
                continue
            if not chunk:
                self._note_end("the TV closed the connection (plain EOF)")
                return
            self._bytes_in += len(chunk)
            for message in self._frames.feed(chunk):
                self._received += 1
                self._dispatch(message)
            await self._writer.drain()

    async def run(self) -> None:
        size = (CSM_MAX_MESSAGE_SIZE, uint(_CSM_SIZE))
        self._send(Message(CSM, b"", (size,)))
        try:
            await self._receive()
        except CoapError as err:
            self._note_end(f"CoAP error: {err}")
            _LOGGER.debug("OCF cloud: dropping %s: %s", self.peer, err)
        except ssl.SSLError as err:
            self._note_end(f"TLS error: {err.reason or err}")
            _LOGGER.debug("OCF cloud: %s went away: %s", self.peer, err)
        except (ConnectionError, OSError) as err:
            self._note_end(f"{type(err).__name__}: {err}")
            _LOGGER.debug("OCF cloud: %s went away: %s", self.peer, err)
        finally:
            self._note_end("closed by us")
            self._cancel_media_refresh()
            self._stop_keeper()
            _LOGGER.debug(
                "OCF cloud: %s connection ended after %.1f s",
                self.peer,
                time.monotonic() - self._opened,
            )
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(OcfNotConnectedError(self.peer))
            if self.device is not None:
                self.device._detach(self)  # noqa: SLF001
                if self._signed_out:
                    self.device.note("ended after sign-out", self.summary())
            self._writer.close()
            with contextlib.suppress(ConnectionError, OSError):
                await self._writer.wait_closed()


class OcfCloud:
    """The cloud server; `allow` each TV, then `start`."""

    def __init__(
        self,
        ssl_context: ssl.SSLContext,
        *,
        cloud_uuid: str,
        ca_der: bytes,
        cis: str,
        listener: Listener | None = None,
    ) -> None:
        """`cis` is the address written to the TV, e.g. `coaps+tcp://10.0.0.2:5684`."""
        self._ssl = ssl_context
        self.cloud_uuid = cloud_uuid
        self._ca_der = ca_der
        self.cis = cis
        self._listener = listener
        self.devices: dict[str, CloudDevice] = {}  # by the caller's key
        self._server: asyncio.Server | None = None
        self._sessions: set[_Session] = set()
        self._bound: tuple[str | None, int] | None = None  # where `resume` listens
        self._paused = False

    def allow(self, key: str, token: str, device_id: str | None = None) -> CloudDevice:
        """Serve a TV under `key` (e.g. a config entry id).

        `token` is the access token onboarding wrote to the TV (`at`). The TV's
        OCF device id is learned at its first sign-up unless given.
        """
        if not token:
            msg = "an access token is required"
            raise ValueError(msg)
        self.forget(key)
        device = CloudDevice(token, self._notify, device_id)
        self.devices[key] = device
        return device

    def match(self, device_id: str, token: str) -> CloudDevice | None:
        """Find the allowed TV presenting this token; bind its id on first contact."""
        if not device_id:
            return None
        found = None
        for device in self.devices.values():  # every token is compared (timing)
            if device.token_matches(token):
                found = device
        if found is None:
            return None
        if found.device_id is None:
            if any(d.device_id == device_id for d in self.devices.values()):
                return None  # this TV already belongs to another key
            found.device_id = device_id
        return found if found.device_id == device_id else None

    def forget(self, key: str) -> None:
        """Stop serving a TV and drop its connection."""
        device = self.devices.pop(key, None)
        if device is not None and device._session is not None:  # noqa: SLF001
            device._session.close("the TV was removed")  # noqa: SLF001

    def _notify(self, device: CloudDevice) -> None:
        if self._listener is not None:
            self._listener(device)

    def sign_up_reply(self, body: Any) -> dict[str, Any]:
        """Build the sign-up answer, shaped like IoTivity's AccountManager.

        The TV stalls without `redirecturi`, `certificate` and `sid`.
        """
        token = _field(body, "accesstoken")
        return {
            "accesstoken": token,
            "refreshtoken": token,
            "tokentype": "bearer",
            "expiresin": _TOKEN_EXPIRY,
            "uid": _field(body, "uid") or "samstream",
            "redirecturi": self.cis,
            "certificate": self._ca_der,
            "sid": self.cloud_uuid,
        }

    @property
    def port(self) -> int | None:
        """The bound port (useful with port 0 in tests)."""
        if self._server is None or not self._server.sockets:
            return None
        return int(self._server.sockets[0].getsockname()[1])

    @property
    def paused(self) -> bool:
        """Whether `pause` closed the listener and `resume` has not reopened it."""
        return self._paused

    async def start(self, port: int, host: str | None = None) -> None:
        """Listen; raises `OSError` if the port is taken."""
        self._server = await asyncio.start_server(
            self._handle, host, port, ssl=self._ssl, ssl_handshake_timeout=10
        )
        self._bound = (host, self.port or port)
        self._paused = False

    async def _close_listener(self, reason: str) -> None:
        if self._server is not None:
            self._server.close()
            for session in list(self._sessions):
                session.close(reason)
            await self._server.wait_closed()
            self._server = None

    async def stop(self) -> None:
        """Close the listener and every connection."""
        self._paused = False
        await self._close_listener("the cloud was stopped")

    async def pause(self) -> None:
        """Close the listener and every connection, but keep the TVs allowed.

        For when every TV sleeps (#12): the TVs find a closed port instead of a
        cloud to sign in to. Unlike `stop` the `CloudDevice`s survive, so what
        holds them keeps working, and `resume` listens again.
        """
        if self._server is None:
            return
        await self._close_listener("local control paused while the TV sleeps")
        self._paused = True

    async def resume(self) -> None:
        """Listen again where `pause` stopped; raises `OSError` if the port is taken."""
        if not self._paused or self._server is not None or self._bound is None:
            return
        host, port = self._bound
        await self.start(port, host)

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        if len(self._sessions) >= MAX_CONNECTIONS:
            writer.close()
            return
        session = _Session(self, reader, writer)
        self._sessions.add(session)
        try:
            await session.run()
        finally:
            self._sessions.discard(session)
