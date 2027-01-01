"""The TV as a media player: power, volume, playback keys and apps."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Coroutine, Iterator, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from aiosamstream import (
    SAMSTREAM_APP_ID,
    OcfError,
    SamstreamAuthError,
    SamstreamConnectionError,
    SamstreamError,
    TvSource,
    youtube_id,
)
from aiosamstream.ipcontrol import IP_CONTROL_FAILED, IpControlRefusedError
from aiosamstream.ocf import OcfTvState
from aiosamstream.ocf.coap_tcp import GET, POST, code_text, code_value
from homeassistant.components import media_source
from homeassistant.components.camera import async_get_stream_source
from homeassistant.components.media_player import (  # type: ignore[attr-defined]
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
)
from homeassistant.components.media_player.browse_media import (
    BrowseMedia,
    async_process_play_media_url,
)
from homeassistant.components.media_player.const import (
    MediaClass,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, ServiceResponse, callback
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceValidationError,
    Unauthorized,
)
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.util.json import JsonValueType

from . import SamstreamConfigEntry
from .art_gallery import CONTENT_ID, upload_url
from .art_gallery import describe as describe_art
from .const import (
    CONF_CORNER,
    CONF_CORNER_ART_MODE,
    CONF_CORNER_FIT,
    CONF_CORNER_SECONDS,
    CONF_CORNER_SIZE,
    CONF_FRAME_POWER,
    CONF_RESUME,
    CONF_TEXT_POSITION,
    CONF_TEXT_SIZE,
    CONF_TV_CORNER,
    CORNERS,
    DEFAULT_CORNER_FIT,
    DEFAULT_CORNER_SECONDS,
    DEFAULT_CORNER_SIZE,
    DEFAULT_TEXT_POSITION,
    DEFAULT_TEXT_SIZE,
    DEFAULT_TV_CORNER,
    DOMAIN,
    MAX_CORNER_SECONDS,
    SOURCE_HOME,
    SOURCE_KEYS,
    TV_HOME_APP,
    TV_PLUS_APP,
    source_keys,
)
from .coordinator import SamstreamCoordinator
from .entity import SamstreamEntity
from .export_app import async_offer_export
from .installer import (
    async_install_package,
    async_start_notifier,
    async_uninstall_package,
    resolve_package_path,
)
from .keys import normalize_key
from .notifier import (
    NOTIFIER_APP_ID,
    async_camera_message,
    async_close_camera,
    async_notifier_alive,
    async_offer_corner_button,
    async_post_native,
    async_show_camera,
    async_show_image,
)
from .stream_relay import (
    GRID_MAX,
    GRID_MIN,
    arm_corner_preview,
    async_publish_stream,
    camera_input_options,
    grid_source,
    publish_corner_preview,
    revoke_corner_preview,
    tv_stream_url,
)
from .tv_buttons import (
    BUTTON_MAX_SECONDS,
    EVENT_ACTION,
    ButtonSpec,
    button_spec,
    offer_button,
    offer_corner,
)
from .tv_session import (
    command_asked,
    current_command,
    drop_button,
    set_command,
    signal_closed,
    signal_ended,
    signal_playing,
)
from .tv_settings import ensure_tv_secret, package_settings
from .tv_url import tv_base_url

_LOGGER = logging.getLogger(__name__)

PARALLEL_UPDATES = 1
# Wake-on-LAN to a launchable TV usually takes 5-15 s.
WAKE_WAIT_SECONDS = 25
# While waiting, Wake-on-LAN is sent again this often.
WOL_REPEAT_SECONDS = 8
# Standby shows within a few seconds of the Power key.
OFF_WAIT_SECONDS = 6
ART_MODE_WAIT = 5  # seconds to ask a Frame whether it shows art
# The TV's REST server drops out now and then (for a few seconds after an install).
LAUNCH_ATTEMPTS = 5
LAUNCH_RETRY_SECONDS = 2
# After reopening the previous app, wait before pressing Play to resume it.
RESUME_DELAY_SECONDS = 3
# A picture card opened over the Home screen can make the TV leave Home for the
# channel behind it (a Frame did, 2 s after the request). How long after the
# request the TV may leave because of the card (its picture is fetched first):
HOME_LEAVE_SECONDS = 12
# After the card's time is up, wait this long, then press Home.
HOME_RETURN_MARGIN_SECONDS = 4
# Changes of what is on screen this soon after the TV left Home are the same move.
HOME_SETTLE_SECONDS = 3
# After Samstream closes: let the TV finish leaving it before switching input.
INPUT_DELAY_SECONDS = 2
# Starting the notifier over sdb: this many health checks, half a second apart.
NOTIFIER_START_CHECKS = 10
NOTIFIER_START_SECONDS = 6
# Longest a corner attempt can take (notifier start included, with room for the
# notifier's own request timeouts): a corner picture address stays valid that
# long before the box is up.
CORNER_SHOW_WINDOW = 60
# `duration` counts from the first frame; if the app never reports one (a
# stream error, an old app), the return still comes this much later.
FIRST_FRAME_WAIT_SECONDS = 30
# A TV can ignore a launch while Samstream is still closing after Back: a camera
# opened this soon after it is launched again if the app has not asked for it.
CLOSING_SECONDS = 3
# How long the app gets to ask (a QN95A takes up to 3.6 s to start it).
APP_START_SECONDS = 5
# After a confirmed camera button, before `button_close` leaves the camera.
BUTTON_CLOSE_SECONDS = 2.0
# Local control: how long to wait for the TV to re-dial the cloud.
RECONNECT_WAIT_SECONDS = 30
# Media browser folder with the TV's apps.
APPS_FOLDER = "samstream://apps"
ART_FOLDER = "samstream://art"
ART_TYPE = "samstream_art"  # play_media type: show a Frame artwork by content id


def _once(
    fetch: Callable[[], Coroutine[Any, Any, str | None]],
) -> Callable[[], Awaitable[str | None]]:
    """Run `fetch` on the first call only; later calls get the same answer."""
    task: asyncio.Task[str | None] | None = None

    async def get() -> str | None:
        nonlocal task
        if task is None:
            task = asyncio.ensure_future(fetch())
        return await task

    return get


@dataclass
class _Interruption:
    """What the TV showed before Samstream took over, to go back to."""

    was_on: bool
    previous_app: str | None
    return_to_previous: bool
    # Press Play when going back: False when the app was already paused.
    resume: bool = True
    # The input under Samstream from local control, as an id `select_input`
    # takes ("dtv", "HDMI1").
    ocf_input: str | None = None
    # A Frame was in Art Mode: closing the app lands on Home, so go back to it.
    art_mode: bool = False
    # The HDMI input IP Control reported under Samstream, without local control.
    ip_input: str | None = None


@dataclass
class _HomeReturn:
    """A picture card went up while the TV was on Home: press Home once it is gone.

    Only if the TV left Home because of the card, and is still where the card
    sent it.
    """

    seconds: float  # how long the card stays
    left_to: tuple[str | None, str | None] | None = None  # screen the TV went to
    left_at: float = 0.0  # monotonic time it went there
    cancel_wait: CALLBACK_TYPE | None = None  # the wait for the TV to leave
    cancel_return: CALLBACK_TYPE | None = None  # the press of Home


# How long our own Play or Pause counts for more than the decoder, which needs
# about 1.5 seconds to show it.
OWN_KEY_SECONDS = 3

# The app the TV names (local control) while its Home screen is up.

# Sound output types (local control) where the TV volume does not apply (#5, #44,
# and QSYM: Q-Symphony with a soundbar, #48).
EXTERNAL_OUTPUT_TYPES = frozenset({"OPTICAL", "HDMI", "ARC", "EARC", "QSYM"})
# Between volume key presses when stepping to a level the TV refuses to set.
VOLUME_KEY_DELAY = 0.2
VOLUME_SETTLE = 0.5
FEATURES = (
    MediaPlayerEntityFeature.TURN_ON
    | MediaPlayerEntityFeature.TURN_OFF
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.SELECT_SOURCE
    | MediaPlayerEntityFeature.PLAY_MEDIA
    | MediaPlayerEntityFeature.BROWSE_MEDIA
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SamstreamConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the TV media player."""
    async_add_entities([SamstreamMediaPlayer(entry.runtime_data.coordinator)])


def _art_folder() -> BrowseMedia:
    return BrowseMedia(
        media_class=MediaClass.DIRECTORY,
        media_content_id=ART_FOLDER,
        media_content_type=ART_TYPE,
        title="Art",
        can_play=False,
        can_expand=True,
        children_media_class=MediaClass.IMAGE,
    )


def _tv_url_is_https(hass: HomeAssistant, entry: SamstreamConfigEntry) -> bool:
    """Tell whether the address the TV uses for Home Assistant is HTTPS."""
    try:
        url = tv_base_url(hass, entry)
    except NoURLAvailableError:
        return False
    return urlsplit(url).scheme == "https"


class SamstreamMediaPlayer(SamstreamEntity, MediaPlayerEntity):
    """Main entity of the TV device."""

    _attr_name = None
    _attr_device_class = MediaPlayerDeviceClass.TV

    def __init__(self, coordinator: SamstreamCoordinator) -> None:
        """Create the media player for the coordinator's TV."""
        super().__init__(coordinator, "media_player")
        self._interruption: _Interruption | None = None
        # A picture card over Home that may need the TV sent back to Home.
        self._home_return: _HomeReturn | None = None
        # App (or "" for none) on screen when we last sent Pause; None after Play.
        self._paused_app: str | None = None
        # Our last Play or Pause: the state it asked for, the app, and until when.
        self._own_key: tuple[str, str | None, float] | None = None
        self._cancel_return: CALLBACK_TYPE | None = None
        # The camera on screen: its play command, stream, and whether a frame showed.
        self._play_seq: int | None = None
        self._stream_url: str | None = None
        self._frame_seen = False
        self._duration: float | None = None
        # Set while the last camera went to the corner: when the TV removes it.
        self._corner_until: float | None = None
        # The corner box's one-off picture address (stream_relay.py), if any.
        self._corner_token: str | None = None
        # The app that was on screen under a corner box with a button, handed to
        # the full-screen camera that OK opens (the box itself is in front then).
        self._corner_front: str | None = None
        # Counts what Samstream put on the TV: a return still waiting to act is
        # dropped once something newer has taken the screen.
        self._takeovers = 0
        # What Back is returning to, while that return is still under way.
        self._returning: _Interruption | None = None
        # When the TV app last reported Back (monotonic).
        self._closed_at: float | None = None
        # Command awaiting its first frame, and when it was asked for (debug log).
        self._awaited_frame: tuple[int, float] | None = None

    async def async_added_to_hass(self) -> None:
        """Listen for the TV app reporting its first frame."""
        await super().async_added_to_hass()
        entry_id = self.coordinator.config_entry.entry_id
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_playing(entry_id), self._on_first_frame
            )
        )
        self.async_on_remove(
            async_dispatcher_connect(self.hass, signal_ended(entry_id), self._on_ended)
        )
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, signal_closed(entry_id), self._on_closed
            )
        )
        self.async_on_remove(self.coordinator.async_add_listener(self._screen_changed))

    async def async_will_remove_from_hass(self) -> None:
        """Drop a pending timed return and the corner box's picture address."""
        self._cancel_timed_return()
        self._drop_home_return()
        revoke_corner_preview(self.hass, self._corner_token)
        self._corner_token = None
        await super().async_will_remove_from_hass()

    @property
    def state(self) -> MediaPlayerState:
        """Playing or paused where the video decoder tells, else on or off."""
        data = self.coordinator.data
        if not data.is_on:
            return MediaPlayerState.OFF
        # Our own camera or message runs the decoder too: a doorbell must not
        # read as a film starting. Nor do the previews behind the Home screen.
        if self._interruption is not None or data.app_id in (
            SAMSTREAM_APP_ID,
            TV_HOME_APP,
        ):
            return MediaPlayerState.ON
        playback = data.playback.state if data.playback else None
        if playback == "playing":
            return MediaPlayerState.PLAYING
        if playback == "paused":
            return MediaPlayerState.PAUSED
        return MediaPlayerState.ON

    @property
    def app_id(self) -> str | None:
        """Tizen ID of the app on screen."""
        return self.coordinator.data.app_id

    @property
    def app_name(self) -> str | None:
        """Name of the app on screen."""
        return self.coordinator.data.app_name

    @property
    def source(self) -> str | None:
        """The app on screen, as a source; Home when the TV listed all its apps.

        With local control the TV names its input itself (Live TV, HDMI 2),
        which the remote-key guess cannot tell apart.
        """
        data = self.coordinator.data
        if (input_name := _ocf_input_name(data.ocf)) is not None:
            return input_name
        if data.app_name is None and data.ip_input is not None:
            return _ip_input_name(
                data.ip_input,
                self.coordinator.sources,
                self.coordinator.config_entry.options,
            )
        if data.app_name is None and data.is_on and self.coordinator.app_source == "tv":
            return SOURCE_HOME
        return data.app_name

    @property
    def media_content_type(self) -> MediaType | None:
        """A channel while Live TV is on (local control), an app otherwise."""
        ocf = self.coordinator.data.ocf
        if _on_channel(ocf):
            return MediaType.CHANNEL
        return MediaType.APP if self.coordinator.data.app_id else None

    @property
    def media_title(self) -> str | None:
        """The programme on Live TV, or the app's own title (local control)."""
        ocf = self.coordinator.data.ocf
        if ocf is None or ocf.content_input == "webapp":
            return None
        return ocf.content_title

    @property
    def media_channel(self) -> str | None:
        """Channel name (or number) on Live TV, as the TV reports it."""
        data = self.coordinator.data
        ocf = data.ocf
        if ocf is None:
            # IP Control knows only the number.
            return data.ip_channel if data.app_id in (None, TV_PLUS_APP) else None
        if not _on_channel(ocf):
            return None
        return ocf.channel_name or ocf.channel_number

    @property
    def entity_picture(self) -> str | None:
        """Logo of the app on screen, if the user added one (see logos.py)."""
        app_id = self.coordinator.data.app_id
        return self.coordinator.logos.get(app_id) if app_id else None

    @property
    def source_list(self) -> list[str]:
        """Home, the inputs (the TV's own list with local control), then the apps."""
        apps = sorted(self.coordinator.apps.values(), key=str.casefold)
        ocf = self.coordinator.data.ocf
        if ocf is not None and ocf.input_sources:
            return [SOURCE_HOME, *(name for _id, name in ocf.input_sources), *apps]
        if self.coordinator.sources:
            # The TV's own names ("PC", "HDMI1") for the inputs it lists.
            return [
                SOURCE_HOME,
                *(source.name for source in self.coordinator.sources),
                *apps,
            ]
        return [*source_keys(self.coordinator.config_entry.options), *apps]

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        """No exact volume while the sound goes to a soundbar or receiver."""
        if self._optical_output:
            return FEATURES & ~MediaPlayerEntityFeature.VOLUME_SET
        return FEATURES

    @property
    def _optical_output(self) -> bool:
        """The sound leaves on optical, HDMI ARC/eARC or Q-Symphony.

        The TV does not learn the external device's volume (optical reports 0,
        eARC keeps the TV speaker's value, #44), so only volume up, down and
        mute keys are offered; the keys reach the receiver through HDMI-CEC.
        """
        ocf = self.coordinator.data.ocf
        return ocf is not None and ocf.sound_output_type in EXTERNAL_OUTPUT_TYPES

    @property
    def volume_level(self) -> float | None:
        """Volume as 0..1."""
        if self._optical_output:
            return None
        volume = self.coordinator.data.volume
        return None if volume is None else volume / 100

    @property
    def is_volume_muted(self) -> bool | None:
        """Mute state from UPnP."""
        return self.coordinator.data.muted

    async def async_turn_on(self) -> None:
        """Wake from standby, or Wake-on-LAN when the TV is unreachable."""
        coordinator = self.coordinator
        coordinator.note_contact("command: turn on")
        macs = coordinator.wol_macs
        # First, so a failing power key cannot skip them; harmless to a TV that is on.
        for mac in macs[1:]:
            with contextlib.suppress(SamstreamError, OSError):
                await coordinator.tv.wake_on_lan(mac, coordinator.wol_target)
        await self._async_call(
            coordinator.tv.power_on(macs[0] if macs else None, coordinator.wol_target)
        )
        await coordinator.async_request_refresh()

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Mark Frames (the card's Art section) and name the sound output.

        `sound_output` and `sound_output_type` (local control) are the TV's own
        codes, the same in every TV language, so automations can rely on them.
        """
        attributes: dict[str, Any] = {"frame_tv": True} if self._has_art else {}
        if (playback := self.coordinator.data.playback) is not None:
            # The decoder line marked on this TV: playing/paused come from it.
            attributes["playback_line"] = playback.line
        ocf = self.coordinator.data.ocf
        if ocf is not None and ocf.sound_output:
            attributes["sound_output"] = ocf.sound_output
            if ocf.sound_output_type:
                attributes["sound_output_type"] = ocf.sound_output_type
        return attributes or None

    @property
    def _has_art(self) -> bool:
        return self._frame or self.coordinator.art_found

    @property
    def _frame(self) -> bool:
        info = self.coordinator.data.info
        return bool(info and info.frame_tv)

    def _power_off(self) -> Any:
        """Power key press for "off": a Frame goes to Art Mode unless set to off."""
        full = self._frame and (
            self.coordinator.config_entry.options.get(CONF_FRAME_POWER, "art") == "off"
        )
        return self.coordinator.tv.power_off(full=full)

    async def _async_nothing_to_turn_off(self) -> bool:
        """Say whether the power key would turn the TV back on, not off.

        The key is a toggle: it wakes a TV already in standby, and it takes a
        Frame out of Art Mode. When the TV cannot be asked, press it as before.
        """
        try:
            info = await self.coordinator.tv.device_info()
        except SamstreamError:
            return False
        if info.power_on is False:
            self.coordinator.async_mark_off()
            return True
        full_off = (
            self.coordinator.config_entry.options.get(CONF_FRAME_POWER, "art") == "off"
        )
        return self._frame and not full_off and bool(await self._async_in_art_mode())

    async def _async_in_art_mode(self) -> bool | None:
        """Art Mode from local control, else the art channel, else IP Control."""
        coordinator = self.coordinator
        ocf = coordinator.data.ocf
        if ocf is not None and ocf.art_mode is not None:
            return ocf.art_mode
        answer: bool | None = None
        try:
            async with asyncio.timeout(ART_MODE_WAIT), coordinator.tv.art() as art:
                answer = await art.get_art_mode()
        except (SamstreamError, TimeoutError) as err:
            _LOGGER.debug("No Art Mode from the art channel: %s", err)
        client = coordinator.ip_control
        # The art channel also says "no" for an empty reply: ask a second way.
        if answer or client is None or not coordinator.ip_control_usable:
            return answer
        try:
            async with asyncio.timeout(ART_MODE_WAIT):
                second = await client.art_mode()
        except (SamstreamError, TimeoutError) as err:
            _LOGGER.debug("No Art Mode over IP Control: %s", err)
            return answer
        return answer if second is None else second

    async def async_turn_off(self) -> None:
        """Standby (a Frame: Art Mode, or fully off when set so)."""
        self.coordinator.note_contact("command: turn off")
        if await self._async_nothing_to_turn_off():
            self.coordinator.note_contact("command: turn off", "already off or art")
            return
        await self._async_call(self._power_off())
        # The TV keeps answering for a few seconds while it shuts down.
        self.coordinator.async_mark_off()

    async def async_set_volume_level(self, volume: float) -> None:
        """Exact volume through UPnP."""
        level = round(volume * 100)
        level = await self._async_call(self._set_volume(level))
        self.coordinator.async_set_updated_data(
            replace(self.coordinator.data, volume=level)
        )

    async def _set_volume(self, level: int) -> int:
        """Set the volume and return it.

        Some outputs, such as a Bluetooth soundbar, report a volume but refuse
        SetVolume, or accept it and ignore it (#52): then step there with the
        volume keys.
        """
        rendering = self.coordinator.tv.rendering
        try:
            await rendering.set_volume(level)
        except SamstreamConnectionError:
            raise
        except SamstreamError as refused:
            try:
                current = await rendering.get_volume()
            except SamstreamError:
                raise refused from None
        else:
            try:
                current = await rendering.get_volume()
                if current != level:
                    # Give a TV that is slow to report it a moment before
                    # pressing keys, which would overshoot.
                    await asyncio.sleep(VOLUME_SETTLE)
                    current = await rendering.get_volume()
            except SamstreamError:
                return level
        if level == current:
            return level
        await self.coordinator.tv.send_keys(
            ["KEY_VOLUP" if level > current else "KEY_VOLDOWN"],
            repeats=abs(level - current),
            delay=VOLUME_KEY_DELAY,
        )
        return await rendering.get_volume()

    async def async_mute_volume(self, mute: bool) -> None:  # noqa: FBT001
        """Mute through UPnP (KEY_MUTE only toggles)."""
        await self._async_call(self.coordinator.tv.rendering.set_mute(mute=mute))
        self.coordinator.async_set_updated_data(
            replace(self.coordinator.data, muted=mute)
        )

    async def async_volume_up(self) -> None:
        """Volume key, so the TV shows its own volume bar."""
        await self._async_key("KEY_VOLUP")

    async def async_volume_down(self) -> None:
        """Volume key, so the TV shows its own volume bar."""
        await self._async_key("KEY_VOLDOWN")

    async def async_media_play(self) -> None:
        """Play key."""
        await self._async_key("KEY_PLAY")
        self._paused_app = None
        self._expect_playback("playing")

    async def async_media_pause(self) -> None:
        """Pause key."""
        await self._async_key("KEY_PAUSE")
        self._paused_app = self.coordinator.data.app_id or ""
        self._expect_playback("paused")

    async def async_media_play_pause(self) -> None:
        """Toggle by what the video decoder shows.

        Where it cannot tell, undo our own last key: the first press pauses; the
        next one plays, unless the app on screen changed in between (then it
        pauses again).
        """
        paused = await self._async_paused()
        if paused is None:
            paused = self._paused_app == (self.coordinator.data.app_id or "")
        if paused:
            await self.async_media_play()
        else:
            await self.async_media_pause()

    async def _async_paused(self) -> bool | None:
        """Ask the TV now: paused, playing, or None when it cannot tell."""
        if self._own_key is not None:
            state, app_id, until = self._own_key
            if app_id == self.coordinator.data.app_id and self.hass.loop.time() < until:
                return state == "paused"
        playback = await self.coordinator.async_current_playback()
        if playback is None or playback.state not in ("playing", "paused"):
            return None
        return playback.state == "paused"

    @callback
    def _expect_playback(self, state: str) -> None:
        """Show the result of our own key now; the next poll confirms it."""
        data = self.coordinator.data
        if data.playback is None or data.playback.state not in ("playing", "paused"):
            return
        until = self.hass.loop.time() + OWN_KEY_SECONDS
        self._own_key = (state, data.app_id, until)
        self.coordinator.async_set_updated_data(
            replace(data, playback=replace(data.playback, state=state))
        )

    async def async_media_stop(self) -> None:
        """Stop key."""
        await self._async_key("KEY_STOP")

    async def async_select_source(self, source: str) -> None:
        """Launch the app with this name; switch input by id (local control) or key."""
        wanted = _source_match(source)
        if await self._async_ocf_select(source):
            return
        if await self._async_ip_select(source):
            return
        if await self._async_listed_select(source):
            return
        for known, key in {
            **SOURCE_KEYS,
            **source_keys(self.coordinator.config_entry.options),
        }.items():
            # "HDMI1" and "hdmi 1" are the same input: TVs spell it both ways.
            if known == source or _source_match(known) == wanted:
                await self._async_call(self.coordinator.tv.send_keys([key]))
                return
        for app_id, name in self.coordinator.apps.items():
            if name == source or _source_match(name) == wanted:
                await self.async_launch_app(app_id)
                return
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="unknown_source",
            translation_placeholders={"source": source},
        )

    async def _async_ocf_select(self, source: str) -> bool:
        """Switch input over local control; if that fails, try IP Control."""
        ocf, device = self.coordinator.data.ocf, self.coordinator.ocf_device
        if ocf is None or device is None or source == SOURCE_HOME:
            return False
        wanted = _source_match(source)
        for source_id, name in ocf.input_sources:
            if name == source or _source_match(name) == wanted:
                try:
                    await self._async_call(_sent(device.select_input(source_id)))
                except HomeAssistantError:
                    if not await self._async_ip_select(source):
                        raise
                return True
        return False

    async def _async_listed_select(self, source: str) -> bool:
        """Switch to an input under the name the TV lists it."""
        wanted = _source_match(source)
        for listed in self.coordinator.sources:
            if listed.name == source or _source_match(listed.name) == wanted:
                await self._async_call(
                    self.coordinator.tv.launch_source(listed.source_id)
                )
                return True
        return False

    async def _async_ip_select(self, source: str) -> bool:  # noqa: PLR0911
        """Switch input over IP Control; False leaves it to the other ways."""
        coordinator = self.coordinator
        client = coordinator.ip_control
        wanted = _ip_input(source, coordinator.sources)
        if client is None or not coordinator.ip_control_usable or wanted is None:
            return False
        if coordinator.ip_backing_off:
            return False
        try:
            await client.select_input(wanted)
        except IpControlRefusedError as err:
            # -32002 is only "Failed": believe the TV if it lists a live device.
            powered = any(
                each.powered and _ip_input(each.name, coordinator.sources) == wanted
                for each in coordinator.sources
            )
            if err.code == IP_CONTROL_FAILED and not powered:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="input_not_connected",
                    translation_placeholders={"source": source},
                ) from err
            # A model or screen without this (a 2024 Frame, Art Mode).
            _LOGGER.debug("IP Control would not switch input: %s", err)
            return False
        except SamstreamAuthError:
            coordinator.async_ip_control_rejected()
            return False
        except SamstreamConnectionError as err:
            coordinator.async_ip_control_silent()
            _LOGGER.debug("IP Control did not switch input: %s", err)
            return False
        except SamstreamError as err:
            _LOGGER.debug("IP Control did not switch input: %s", err)
            return False
        coordinator.ip_answered = True
        # The app that was on screen is behind the input now.
        coordinator.async_set_updated_data(
            replace(coordinator.data, ip_input=wanted, app_id=None, app_name=None)
        )
        return True

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Launch an app, show Frame artwork, or play a file on the TV.

        `app` + Tizen app ID launches it; `samstream_art` + content ID shows that
        artwork on a Frame (the media browser's Art folder).

        Files are HA media library items (`media-source://…`, including TTS) or
        http(s) URLs. Samstream plays them full screen and, when the file ends,
        the TV returns to what was on before.
        """
        if media_type == MediaType.APP:
            await self.async_launch_app(media_id)
            return
        if media_type == ART_TYPE and CONTENT_ID.match(media_id):
            await self.async_select_art(media_id)
            return
        if not (media_source.is_media_source_id(media_id) or _is_http(media_id)):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unsupported_media_type",
                translation_placeholders={"media_type": str(media_type)},
            )
        url, mime = await self._async_media_url(media_id)
        kind = (mime or str(media_type)).split("/", 1)[0]
        audio = kind in {"audio", MediaType.MUSIC}
        extra = kwargs.get("extra") or {}
        title = extra.get("title") or _title_from(media_id)
        await self._async_take_over(
            {
                "action": "media",
                "title": title,
                "url": url,
                "kind": "audio" if audio else "video",
            },
            duration=None,
            return_to_previous=True,
        )

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """TV apps (launch), Frame artwork (show) and HA's media library."""
        if media_content_id == APPS_FOLDER:
            return self._browse_apps()
        if media_content_id == ART_FOLDER:
            return await self._async_browse_art()
        library = await media_source.async_browse_media(
            self.hass,
            media_content_id,
            content_filter=lambda item: item.media_content_type.startswith(
                ("video/", "audio/")
            ),
        )
        if media_content_id is not None:
            return library
        # Top level: the TV's apps next to the media library.
        return BrowseMedia(
            media_class=MediaClass.DIRECTORY,
            media_content_id="",
            media_content_type="",
            title=self.coordinator.config_entry.title,
            can_play=False,
            can_expand=True,
            children=[
                self._browse_apps(children=False),
                *([_art_folder()] if self._has_art else []),
                library,
            ],
        )

    async def _async_browse_art(self) -> BrowseMedia:
        """Browse the Frame's stored artwork as a thumbnail grid; play shows one."""
        listing = await self.async_list_art()
        items: list[dict[str, Any]] = listing["art"]  # type: ignore[assignment,index]
        folder = _art_folder()
        folder.children = [
            BrowseMedia(
                media_class=MediaClass.IMAGE,
                media_content_id=item["content_id"],
                media_content_type=ART_TYPE,
                title=item["content_id"],
                can_play=True,
                can_expand=False,
                thumbnail=item["thumbnail"],
            )
            for item in items
        ]
        return folder

    def _browse_apps(self, *, children: bool = True) -> BrowseMedia:
        apps = sorted(self.coordinator.apps.items(), key=lambda a: a[1].casefold())
        logos = self.coordinator.logos
        return BrowseMedia(
            media_class=MediaClass.DIRECTORY,
            media_content_id=APPS_FOLDER,
            media_content_type=MediaType.APPS,
            title="Apps",
            can_play=False,
            can_expand=True,
            children_media_class=MediaClass.APP,
            children=[
                BrowseMedia(
                    media_class=MediaClass.APP,
                    media_content_id=app_id,
                    media_content_type=MediaType.APP,
                    title=name,
                    can_play=True,
                    can_expand=False,
                    thumbnail=logos.get(app_id),
                )
                for app_id, name in apps
            ]
            if children
            else None,
        )

    async def async_launch_app(self, app_id: str) -> None:
        """Start or bring an app to the front (also the `launch_app` action)."""
        await self._async_call(self.coordinator.tv.launch_app(app_id))
        # Apps need ~3 s to come to the front; show it now, the next poll confirms.
        self.coordinator.async_set_updated_data(
            replace(
                self.coordinator.data,
                app_id=app_id,
                app_name=self.coordinator.apps.get(app_id, app_id),
            )
        )

    async def async_close_app(self, app_id: str) -> None:
        """Close an app (the `close_app` action); the TV returns to what was before."""
        await self._async_call(self.coordinator.tv.close_app(app_id))
        if self.coordinator.data.app_id == app_id:
            self.coordinator.async_set_updated_data(
                replace(self.coordinator.data, app_id=None, app_name=None)
            )

    def _arm_button(
        self, spec: ButtonSpec | None, camera: str, duration: float | None
    ) -> dict[str, Any]:
        """Replace the camera button and return its part of the TV command."""
        entry = self.coordinator.config_entry
        drop_button(self.hass, entry.entry_id)
        if spec is None:
            return {}
        seconds = BUTTON_MAX_SECONDS
        if duration:
            seconds = min(seconds, round(duration + FIRST_FRAME_WAIT_SECONDS))
        event = self._button_event(spec, camera)
        confirmed = self._close_after_press if spec.close else None
        return {
            "button": offer_button(self.hass, entry, spec, seconds, event, confirmed)
        }

    def _button_event(self, spec: ButtonSpec, camera: str) -> dict[str, Any]:
        """Return what `samstream_action` carries for a confirmed button."""
        return {
            "action": spec.action,
            "entity_id": self.entity_id,
            "device_id": self.registry_entry.device_id if self.registry_entry else None,
            "camera": camera,
        }

    @callback
    def _close_after_press(self) -> None:
        """Leave the camera shortly after its button was confirmed."""
        self.hass.async_create_task(self._async_close_camera(self._play_seq))

    async def _async_close_camera(self, seq: int | None) -> None:
        # Long enough to read "sent" on the TV.
        await asyncio.sleep(BUTTON_CLOSE_SECONDS)
        # Only that camera: a newer one, or one already left, is not ours.
        if seq is None or seq != self._play_seq:
            return
        try:
            await self.async_stop_stream()
        except HomeAssistantError as err:
            _LOGGER.warning("Could not close the camera after the button: %s", err)

    async def _async_corner_button(
        self,
        spec: ButtonSpec,
        box: str,
        seconds: int,
        full_screen: dict[str, Any],
        under: str | None = None,
    ) -> bool:
        """Put the button on the corner box.

        OK there opens the full screen; with `button_in_corner`, a second OK
        fires the button from the box, which then closes.
        """
        entry = self.coordinator.config_entry

        def on_ok() -> bool:
            # Only while that very box is still the one on the TV.
            if self._corner_token != box or not self._corner_showing():
                return False
            if spec.in_corner:
                self.hass.bus.async_fire(
                    EVENT_ACTION, self._button_event(spec, full_screen["camera"])
                )
                self.hass.async_create_task(self._async_close_corner())
                return True
            # The box holds the screen now: remember what was under it instead.
            self._corner_front = under
            self.hass.async_create_task(self.async_play_stream(**full_screen))
            return True

        if spec.in_corner:
            seconds = min(seconds, BUTTON_MAX_SECONDS)
        token = offer_corner(
            self.hass,
            entry,
            seconds,
            on_ok,
            https_only=spec.in_corner and spec.https_only,
        )
        base = get_url(self.hass, allow_external=False, allow_cloud=False)
        return await async_offer_corner_button(
            self.hass,
            entry.data[CONF_HOST],
            ensure_tv_secret(self.hass, entry),
            spec.label,
            f"{base.rstrip('/')}/api/samstream/select/{token}",
            **({"again": spec.confirm or spec.label} if spec.in_corner else {}),
        )

    async def async_play_stream(  # noqa: C901, PLR0913, PLR0915 - one argument per action field
        self,
        *,
        camera: str,
        label: str | None = None,
        message: str | None = None,
        duration: float | None = None,
        return_to_previous: bool = True,
        corner: bool | None = None,
        corner_position: str | None = None,
        corner_size: str | None = None,
        corner_orientation: str | None = None,
        corner_fit: str | None = None,
        corner_in_art_mode: bool | None = None,
        fit: str | None = None,
        hud: bool = True,
        live_badge: bool = True,
        tv_corner: str | None = None,
        button: str | None = None,
        button_action: str | None = None,
        button_confirm: str | None = None,
        button_pin: str | None = None,
        button_https_only: bool = False,
        button_close: bool = False,
        button_in_corner: bool = False,
    ) -> None:
        """Show a camera on the TV (the `play_stream` action).

        With something playing it appears in a corner over it, drawn by the
        notifier: nothing pauses and nothing is taken over. Otherwise (TV off,
        Home, Samstream already showing), with `corner` false, or when the
        notifier cannot be reached, Samstream opens it full screen.

        Camera entities only, not a free-form URL: a raw stream URL field
        would let any non-admin caller point Home Assistant's ffmpeg at an
        arbitrary host, which a camera entity's own access control already
        prevents.

        Remembers what was on screen (pausing that app) so `stop_stream`, or the
        end of `duration`, returns there. A second call while the camera shows
        keeps the original place to go back to.
        """
        # This call again, full screen: what OK on a corner button runs.
        full_screen: dict[str, Any] = {
            "camera": camera,
            "label": label,
            "message": message,
            "duration": duration,
            "return_to_previous": return_to_previous,
            "corner": False,
            "fit": fit,
            "hud": hud,
            "live_badge": live_badge,
            "button": button,
            "button_action": button_action,
            "button_confirm": button_confirm,
            "button_pin": button_pin,
            "button_https_only": button_https_only,
            "button_close": button_close,
            # Kept when a TV cannot take the button in the corner.
            "button_in_corner": False,
        }
        spec = button_spec(
            button,
            button_action,
            button_confirm,
            button_pin,
            https_only=button_https_only,
            close=button_close,
            in_corner=button_in_corner,
        )
        if button_in_corner and (spec is None or corner is not True or spec.pin):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="button_in_corner_needs"
            )
        if (
            spec
            and spec.https_only
            and not _tv_url_is_https(self.hass, self.coordinator.config_entry)
        ):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="button_needs_https"
            )
        # A button takes the full screen unless the corner is asked for by name.
        corner = False if spec and corner is not True else corner
        started = time.monotonic()
        _LOGGER.debug("%s: play_stream of %s started", self.entity_id, camera)
        with self._timed("camera stream source"):
            source = await async_get_stream_source(self.hass, camera)
        if not source:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="camera_no_stream",
                translation_placeholders={"camera": camera},
            )
        if label is None and (state := self.hass.states.get(camera)):
            label = state.name
        entry = self.coordinator.config_entry
        options = entry.options
        ensure_tv_secret(self.hass, entry)
        input_options = camera_input_options(self.hass, camera)
        # Where it comes from and what the camera asks of ffmpeg, without the query
        # (a token lives there), to tell raw and timestamped sources apart.
        parts = urlsplit(source)
        _LOGGER.debug(
            "%s: %s gave a %s stream %s%s, ffmpeg input options %s",
            self.entity_id,
            camera,
            parts.scheme,
            parts.path.rsplit("/", 1)[-1],
            "" if not parts.query else " (with a query)",
            input_options or "none",
        )
        if corner is None:
            corner = (
                options.get(CONF_CORNER, True)
                if tv_corner is None
                else tv_corner != "off"
            )
        if corner_position is None:
            corner_position = (
                tv_corner
                if tv_corner in CORNERS
                else options.get(CONF_TV_CORNER, DEFAULT_TV_CORNER)
            )
        text = {
            "text_position": options.get(CONF_TEXT_POSITION, DEFAULT_TEXT_POSITION),
            "text_size": options.get(CONF_TEXT_SIZE, DEFAULT_TEXT_SIZE),
        }

        # The corner decision and the takeover both need the app in front: ask
        # the TV once (on Home that is a request per installed app).
        async def current_app() -> str | None:
            with self._timed("foreground check"):
                return await self.coordinator.async_current_app()

        front = _once(current_app)
        if corner_in_art_mode is None:
            corner_in_art_mode = options.get(CONF_CORNER_ART_MODE, False)
        if corner and await self._async_something_playing(
            front, over_art=corner_in_art_mode
        ):
            size = _corner_box(options, corner_size, corner_orientation)
            corner_picture = corner_fit or options.get(
                CONF_CORNER_FIT, DEFAULT_CORNER_FIT
            )
            seconds = max(
                1,
                min(
                    MAX_CORNER_SECONDS,
                    round(
                        duration
                        or options.get(CONF_CORNER_SECONDS, DEFAULT_CORNER_SECONDS)
                    ),
                ),
            )
            # A one-off address for this box only, never stored (stream_relay.py).
            # Until the box is up it must outlast a notifier start; it is armed
            # for the box's own time once the TV shows it, revoked otherwise.
            token, picture_url = publish_corner_preview(
                self.hass,
                entry,
                source=source,
                camera=camera,
                input_options=input_options,
                size=size,
                fit=corner_picture,
                seconds=seconds + CORNER_SHOW_WINDOW,
            )
            view = {
                "corner": corner_position,
                "size": size,
                "seconds": str(seconds),
                "url": picture_url,
                "title": label or "",
                "message": message or "",
                **text,
            }
            shown = False
            try:
                with self._timed("corner attempt"):
                    shown = await self._async_show_corner(view)
            finally:
                if not shown:
                    revoke_corner_preview(self.hass, token)
            if shown:
                # Its time counts from now: the notifier may have needed a start.
                arm_corner_preview(self.hass, token, seconds)
                # The TV replaced the earlier box; its address goes too.
                revoke_corner_preview(self.hass, self._corner_token)
                self._corner_token = token
                drop_button(self.hass, entry.entry_id)
                if spec is None or await self._async_corner_button(
                    spec,
                    token,
                    seconds,
                    full_screen,
                    # An input under the box (Live TV, HDMI) is read again on
                    # OK, as usual: only an app is handed over.
                    None
                    if self._ocf_on_input() or self._ip_hdmi_on_screen()
                    else await front(),
                ):
                    self._log_elapsed("play_stream done, in the corner,", started)
                    return
                # This TV's notifier cannot take a button: full screen instead.
                await self._async_close_corner()
        _LOGGER.debug(
            "%s: full screen (corner %s)",
            self.entity_id,
            "asked, but not used: nothing else was playing or the box failed"
            if corner
            else "off",
        )
        with self._timed("stream publish"):
            name = await async_publish_stream(
                self.hass, entry, source, input_options, camera
            )
        stream_url = tv_stream_url(self.hass, entry, name)
        offered = self._arm_button(spec, camera, duration)
        await self._async_take_over(
            {
                "action": "play",
                "stream": {
                    "label": label or "",
                    "url": stream_url,
                    "type": "mse",
                    # Only when asked for: the default payload stays as it was.
                    **({"fit": fit} if fit else {}),
                    **({} if hud else {"hud": False}),
                    **({} if live_badge else {"live": False}),
                },
                "message": message or "",
                **text,
                **offered,
            },
            duration=duration,
            return_to_previous=return_to_previous,
            stream_url=stream_url,
            front=front,
            started=started,
        )
        self._log_elapsed("play_stream done, full screen,", started)

    async def async_play_grid(  # noqa: PLR0913
        self,
        *,
        cameras: list[str | dict[str, str]],
        fit: str = "contain",
        orientation: str = "landscape",
        audio_camera: str | None = None,
        label: str | None = None,
        message: str | None = None,
        duration: float | None = None,
        return_to_previous: bool = True,
        hud: bool = True,
        live_badge: bool = True,
    ) -> None:
        """Show two to four cameras at once, tiled in one picture (`play_grid`).

        Home Assistant's ffmpeg decodes every camera, fits each in its cell and
        sends the TV one stream, so the TV decodes a single video however many
        cameras there are. Always full screen and without sound.

        Each camera is an entity id or `{camera, fit}`; `fit` (`contain`, `cover`,
        `fill`) is how its picture fills its cell, and the top-level `fit` is the
        default for those that do not say. `orientation` `portrait` is for a TV
        mounted on its side: the grid is turned to fill it. Only one camera's
        sound can be heard: `audio_camera` names it (silent when left out).
        """
        started = time.monotonic()
        wanted = [
            (item, fit)
            if isinstance(item, str)
            else (item["camera"], item.get("fit", fit))
            for item in cameras
        ]
        ids = [camera for camera, _fit in wanted]
        if audio_camera is not None and audio_camera not in ids:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="grid_audio_camera",
                translation_placeholders={"camera": audio_camera},
            )
        if not GRID_MIN <= len(ids) <= GRID_MAX or len(set(ids)) != len(ids):
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="grid_cameras",
                translation_placeholders={"min": str(GRID_MIN), "max": str(GRID_MAX)},
            )
        tiles: list[tuple[str, list[str], str]] = []
        for camera, tile_fit in wanted:
            with self._timed(f"{camera} stream source"):
                source = await async_get_stream_source(self.hass, camera)
            if not source:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="camera_no_stream",
                    translation_placeholders={"camera": camera},
                )
            tiles.append((source, camera_input_options(self.hass, camera), tile_fit))
        entry = self.coordinator.config_entry
        ensure_tv_secret(self.hass, entry)
        name = await async_publish_stream(
            self.hass,
            entry,
            grid_source(
                tiles,
                portrait=orientation == "portrait",
                audio_tile=None if audio_camera is None else ids.index(audio_camera),
            ),
        )
        stream_url = tv_stream_url(self.hass, entry, name)
        options = entry.options
        await self._async_take_over(
            {
                "action": "play",
                "stream": {
                    "label": label or "",
                    "url": stream_url,
                    "type": "mse",
                    **({} if hud else {"hud": False}),
                    **({} if live_badge else {"live": False}),
                },
                "message": message or "",
                "text_position": options.get(CONF_TEXT_POSITION, DEFAULT_TEXT_POSITION),
                "text_size": options.get(CONF_TEXT_SIZE, DEFAULT_TEXT_SIZE),
            },
            duration=duration,
            return_to_previous=return_to_previous,
            stream_url=stream_url,
            started=started,
        )
        self._log_elapsed("play_grid done,", started)

    async def _async_something_playing(
        self, front: Callable[[], Awaitable[str | None]], *, over_art: bool = False
    ) -> bool:
        """Tell whether the TV shows something a camera should not replace.

        An app (playing or paused: the TV does not say), Live TV or an HDMI
        input. Without local control the TV cannot tell Home from an input, so
        "no app" counts too: the corner never interrupts anyone. `over_art` counts
        a Frame's Art Mode too, so the camera stays in a corner over the artwork.
        """
        if not self.coordinator.data.is_on or self._interruption is not None:
            return False
        ocf = self.coordinator.ocf_state()
        if ocf is not None and ocf.art_mode:
            return over_art
        # A corner camera still up means something was playing under it. An app
        # the TV itself names in front counts too: the REST `visible` flag can
        # miss it.
        if (
            self._corner_showing()
            or self._ocf_on_input() is not None
            or _ocf_names_an_app(ocf)
        ):
            return True
        try:
            app = await front()
        except SamstreamError:
            return True  # Unknown: do not take the screen over.
        if app is None:
            return ocf is None
        return app != SAMSTREAM_APP_ID

    async def _async_show_corner(self, view: dict[str, str]) -> bool:
        """Put the camera in a corner; False when the notifier cannot do it."""
        self._drop_home_return()
        entry = self.coordinator.config_entry
        host = entry.data[CONF_HOST]
        secret = ensure_tv_secret(self.hass, entry)
        shown = await async_show_camera(self.hass, host, secret, view)
        if not shown and not await async_notifier_alive(self.hass, host):
            # A notifier that does not come up soon must not hold the camera back.
            with self._timed("notifier start"), contextlib.suppress(TimeoutError):
                async with asyncio.timeout(NOTIFIER_START_SECONDS):
                    if await async_start_notifier(self.hass, entry):
                        for _ in range(NOTIFIER_START_CHECKS):
                            await asyncio.sleep(0.5)
                            if await async_notifier_alive(self.hass, host):
                                shown = await async_show_camera(
                                    self.hass, host, secret, view
                                )
                                break
        if not shown:
            _LOGGER.warning(
                "No corner camera on %s, showing it full screen. Update the "
                "Samstream app on the TV, or open Samstream there once",
                entry.title,
            )
            return False
        self._corner_until = self.hass.loop.time() + int(view["seconds"])
        return True

    def _corner_showing(self) -> bool:
        return (
            self._corner_until is not None
            and self.hass.loop.time() < self._corner_until
        )

    async def _async_close_corner(self) -> None:
        showing = self._corner_showing()
        # Whether or not the box is still up, its picture address goes now.
        revoke_corner_preview(self.hass, self._corner_token)
        self._corner_token = None
        self._corner_until = None
        if showing:
            entry = self.coordinator.config_entry
            await async_close_camera(
                self.hass, entry.data[CONF_HOST], ensure_tv_secret(self.hass, entry)
            )

    async def async_show_message(  # noqa: PLR0913 - one argument per action field
        self,
        *,
        message: str = "",
        title: str = "",
        severity: str = "info",
        sound: str | dict[str, Any] | None = None,
        duration: float | None = None,
        return_to_previous: bool = True,
    ) -> None:
        """Show a full-screen message on the TV (the `show_message` action)."""
        if not message and not title:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="message_required"
            )
        sound_url = None
        if sound:
            media_id = sound["media_content_id"] if isinstance(sound, dict) else sound
            sound_url, _mime = await self._async_media_url(str(media_id))
        await self._async_take_over(
            {
                "action": "notice",
                "title": title,
                "message": message,
                "severity": severity,
                "sound": sound_url,
            },
            duration=duration,
            return_to_previous=return_to_previous,
        )

    async def async_show_notification(  # noqa: PLR0913, PLR0917
        self,
        message: str,
        title: str = "",
        icon: str = "",
        image: str = "",
        image_size: str = "thumbnail",
        image_position: str | None = None,
        image_fit: str | None = None,
        chime: bool = True,  # noqa: FBT001, FBT002
        duration: float | None = None,
    ) -> None:
        """Show Samsung's own corner notification (`show_notification`).

        The notifier app posts it over whatever is playing, so unlike
        `show_message` nothing is interrupted. It never takes over the screen:
        if the notifier does not accept the post, the action fails. `icon` names
        a picture bundled with the notifier and `image` is an address the TV
        downloads; the image wins, and when it cannot be fetched the TV shows
        the icon instead. The notification's own thumbnail is small: a larger
        `image_size` shows the picture in a box of the corner camera's sizes
        instead (no Samsung chime), with the title and message as its caption.
        Over the Home screen that box can make the TV leave Home for the channel
        behind it: if it does, Home is pressed again once the box is gone.
        """
        entry = self.coordinator.config_entry
        secret = ensure_tv_secret(self.hass, entry)
        await self.coordinator.async_wake_notifier()
        if image and image_size != "thumbnail":
            options = entry.options
            seconds = duration or options.get(
                CONF_CORNER_SECONDS, DEFAULT_CORNER_SECONDS
            )
            was_home = self._on_home()
            view = {
                "corner": image_position
                or options.get(CONF_TV_CORNER, DEFAULT_TV_CORNER),
                "size": image_size,
                "seconds": str(max(1, min(MAX_CORNER_SECONDS, round(seconds)))),
                "url": image,
                "title": title,
                "message": message,
                "fit": image_fit or options.get(CONF_CORNER_FIT, DEFAULT_CORNER_FIT),
                "icon": icon,
                "chime": "on" if chime else "off",
            }
            if await async_show_image(self.hass, entry.data[CONF_HOST], secret, view):
                self._plan_home_return(
                    was_home=was_home, seconds=float(view["seconds"])
                )
                return
            # A notifier from before this existed (or one that is down) answers
            # no: the plain notification still tells the user.
            _LOGGER.debug(
                "%s: no picture box on the TV, using the plain notification",
                self.entity_id,
            )
        if not await async_post_native(
            self.hass,
            entry.data[CONF_HOST],
            secret,
            title or "Samstream",
            message,
            icon=icon,
            image=image,
        ):
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="notifier_unreachable"
            )

    async def _async_take_over(  # noqa: PLR0913 - what each caller can say
        self,
        command: dict[str, Any],
        *,
        duration: float | None,
        return_to_previous: bool,
        stream_url: str | None = None,
        front: Callable[[], Awaitable[str | None]] | None = None,
        started: float | None = None,
    ) -> None:
        """Queue `command`, open Samstream over what is on screen, plan the return.

        `duration` starts when the TV reports the command on screen (first camera
        frame, notice shown, video started).
        """
        entry = self.coordinator.config_entry
        ensure_tv_secret(self.hass, entry)
        # Samstream is about to fill the screen: no card to wait for, no Home to go to.
        self._drop_home_return()
        # ... and the corner camera goes.
        await self._async_close_corner()
        # The app pulls this when it starts (or within ~2 s if already open):
        # Samsung TVs ignore launch data for sideloaded apps.
        self._takeovers += 1
        seq = set_command(self.hass, entry, command)
        # Noted before the launch: an open app can show it before that returns.
        self._awaited_frame = (seq, started or time.monotonic())
        returning, self._returning = self._returning, None
        if self._interruption is None and returning is not None:
            # Back was just pressed and its app is not up again yet: the screen
            # now shows where the TV landed, not what the viewer was watching.
            self._interruption = returning
        if self._interruption is None:
            with self._timed("remember screen"):
                self._interruption = await self._async_remember_screen(
                    pause=return_to_previous, front=front
                )
        else:
            self._interruption.return_to_previous = return_to_previous
        try:
            if not self.coordinator.data.is_on:
                with self._timed("wake"):
                    await self.async_turn_on()
                    await self._async_wait_until_on()
                with self._timed("launch"):
                    await self._async_launch(SAMSTREAM_APP_ID)
                # Read volume and the rest now, not at the next poll (after the
                # launch, which must not wait for a whole poll).
                with self._timed("status refresh"):
                    await self.coordinator.async_request_refresh()
            else:
                with self._timed("launch"):
                    await self._async_launch(SAMSTREAM_APP_ID)
        except HomeAssistantError:
            self._interruption = None
            self._awaited_frame = None
            raise
        # Show Samstream now. Asking the TV this soon could still name the app
        # underneath (its `visible` flag lags a launch); the next poll confirms.
        self.coordinator.async_set_updated_data(
            replace(
                self.coordinator.data,
                is_on=True,
                app_id=SAMSTREAM_APP_ID,
                app_name=self.coordinator.apps.get(SAMSTREAM_APP_ID, "Samstream"),
            )
        )
        # The same camera already on screen only changes its text: no new frame.
        if not (
            self._frame_seen
            and stream_url is not None
            and stream_url == self._stream_url
        ):
            self._frame_seen = False
        self._play_seq, self._stream_url, self._duration = seq, stream_url, duration
        if (
            self._closed_at is not None
            and time.monotonic() - self._closed_at < CLOSING_SECONDS
        ):
            self.hass.async_create_task(self._async_relaunch_if_ignored(seq))
        self._cancel_timed_return()
        if duration:
            wait = 0 if self._frame_seen else FIRST_FRAME_WAIT_SECONDS
            self._schedule_return(duration + wait)

    async def _async_relaunch_if_ignored(self, seq: int) -> None:
        """Open Samstream again if the TV ignored the launch right after Back."""
        await asyncio.sleep(APP_START_SECONDS)
        if seq != self._play_seq or command_asked(
            self.hass, self.coordinator.config_entry, seq
        ):
            return
        _LOGGER.debug(
            "%s: the TV ignored the launch right after Back: trying again",
            self.entity_id,
        )
        with contextlib.suppress(HomeAssistantError, SamstreamError):
            await self._async_launch(SAMSTREAM_APP_ID)

    async def _async_media_url(self, media_id: str) -> tuple[str, str | None]:
        """Return a URL the TV can fetch (signed if it is HA's) and its MIME type."""
        mime = None
        if media_source.is_media_source_id(media_id):
            try:
                play = await media_source.async_resolve_media(
                    self.hass, media_id, self.entity_id
                )
            except media_source.Unresolvable as err:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="media_unresolvable",
                    translation_placeholders={"error": str(err)},
                ) from err
            media_id, mime = play.url, play.mime_type
        return async_process_play_media_url(self.hass, media_id), mime

    async def async_update_message(self, message: str) -> None:
        """Change the text of the camera or message on screen (`update_message`).

        The camera keeps playing. Without a camera on the TV nothing happens, so
        a slow automation (an AI description) cannot reopen a closed camera.
        """
        if self._corner_until is not None:
            if self._corner_showing():
                entry = self.coordinator.config_entry
                await async_camera_message(
                    self.hass,
                    entry.data[CONF_HOST],
                    ensure_tv_secret(self.hass, entry),
                    message,
                )
            return
        command = current_command(self.hass, self.coordinator.config_entry)
        if command is None or command.get("action") not in {"play", "notice"}:
            _LOGGER.debug("No camera on %s; message not shown", self.entity_id)
            return
        # Re-sent as the same play: an app that starts late still gets the camera.
        set_command(
            self.hass, self.coordinator.config_entry, {**command, "message": message}
        )

    async def async_stop_stream(self) -> None:
        """Leave the camera (the `stop_stream` action): back to what was before."""
        if self._corner_until is not None and self._interruption is None:
            # A corner camera took nothing over: there is only the box to remove.
            await self._async_close_corner()
            return
        self._cancel_timed_return()
        self._play_seq, self._stream_url, self._frame_seen = None, None, False
        self._awaited_frame = None
        interruption, self._interruption = self._interruption, None
        returning = interruption is not None and interruption.return_to_previous
        # Look before the app sees "stop": it closes itself then.
        in_front = await self._async_samstream_in_front() if returning else True
        set_command(self.hass, self.coordinator.config_entry, {"action": "stop"})
        if interruption is None or not interruption.return_to_previous:
            await self.async_close_app(SAMSTREAM_APP_ID)
            return
        if not in_front:
            # The viewer already left (Back, another app): do not pull them back.
            return
        if not interruption.was_on:
            # Close Samstream first: switching apps while turning off can
            # swallow the Power key.
            with contextlib.suppress(HomeAssistantError):
                await self.async_close_app(SAMSTREAM_APP_ID)
            await self._async_turn_off_verified()
        elif interruption.art_mode:
            with contextlib.suppress(HomeAssistantError):
                await self.async_close_app(SAMSTREAM_APP_ID)
            await self._async_return_to_art_mode()
        elif interruption.previous_app is not None:
            await self._async_launch(interruption.previous_app)
            if interruption.resume:
                await asyncio.sleep(RESUME_DELAY_SECONDS)
                with contextlib.suppress(SamstreamError):
                    await self.coordinator.tv.send_keys(["KEY_PLAY"])
        else:
            # Home or an input was underneath: closing the app returns to Home,
            # so switch back to the input if it is known.
            await self.async_close_app(SAMSTREAM_APP_ID)
            await self._async_return_to_input(interruption)
        await self.coordinator.async_request_refresh()
        if interruption.was_on:
            # Last, so an answer still naming Samstream does not stay up.
            self._show_handed_back(interruption)

    @callback
    def _show_handed_back(self, interruption: _Interruption) -> None:
        """Show what Samstream gave the screen back to; the next poll confirms."""
        app_id = interruption.previous_app
        self.coordinator.async_set_updated_data(
            replace(
                self.coordinator.data,
                app_id=app_id,
                app_name=self.coordinator.apps.get(app_id, app_id) if app_id else None,
            )
        )

    async def _async_return_to_art_mode(self) -> None:
        """Put a Frame back into Art Mode after the camera.

        The power key is what does it dependably (the art-app channel and the
        local-control switch are ignored by some newer Frames), and it only
        flips, so look first: the TV may already have gone back by itself.
        """
        await asyncio.sleep(INPUT_DELAY_SECONDS)
        await self.coordinator.async_request_refresh()
        ocf = self.coordinator.ocf_state()
        if ocf is not None and ocf.art_mode:
            return
        await self._async_call(self.coordinator.tv.power_off(full=False))

    async def _async_return_to_input(self, interruption: _Interruption) -> None:
        """Switch to the input that was under Samstream, if one is known."""
        device = self.coordinator.ocf_device
        if interruption.ocf_input and device is not None:
            await asyncio.sleep(INPUT_DELAY_SECONDS)
            try:
                await device.select_input(interruption.ocf_input)
            except SamstreamError as err:
                _LOGGER.debug("Could not select the input over local control: %s", err)
            else:
                return
        if interruption.ip_input:
            await asyncio.sleep(INPUT_DELAY_SECONDS)
            if await self._async_ip_select(interruption.ip_input):
                return
        if key := source_key(interruption.ocf_input or interruption.ip_input):
            with contextlib.suppress(SamstreamError):
                await self.coordinator.tv.send_keys([key])

    def _ip_hdmi_on_screen(self) -> str | None:
        """Return the HDMI input IP Control last reported, only without local control.

        Local control says more (Home, an app, Live TV), so it decides when it
        is on. The poll's own answer is used: asking again would hold up the
        camera. IP Control names an HDMI only on that input (read on a 2023
        QN800C: "TV" on Home, Live TV and an app).
        """
        if self.coordinator.ocf_state() is not None:
            return None
        if self.coordinator.data.app_id not in (
            None,
            SAMSTREAM_APP_ID,
            NOTIFIER_APP_ID,
        ):
            # Some TVs keep naming the last HDMI while an app is open (a 2021
            # QN95A says "HDMI2" over Plex): the app the poll saw wins, as in
            # `source`.
            return None
        value = self.coordinator.data.ip_input
        return value if value and value.startswith("HDMI") else None

    def _ocf_on_input(self) -> OcfTvState | None:
        """Return the TV's report if it has an input on screen (Live TV, HDMI)."""
        ocf = self.coordinator.ocf_state()
        if ocf is None or ocf.content_input in (None, "webapp"):
            return None
        return ocf

    async def _async_remember_screen(
        self,
        *,
        pause: bool,
        front: Callable[[], Awaitable[str | None]] | None = None,
    ) -> _Interruption:
        """Note what is on screen now and pause it (if it is an app)."""
        under, self._corner_front = self._corner_front, None
        if under not in (None, SAMSTREAM_APP_ID, NOTIFIER_APP_ID) and (
            self.coordinator.data.is_on
        ):
            # OK on a corner box: the box is in front, the app was under it.
            return await self._async_remember_app(under, pause=pause)
        if not self.coordinator.data.is_on:
            return _Interruption(
                was_on=False, previous_app=None, return_to_previous=pause
            )
        if (state := self.coordinator.ocf_state()) is not None and state.art_mode:
            # Art Mode counts as "on", but there is nothing to pause: remember it
            # so the return can put the Frame back (closing the app lands on Home).
            return _Interruption(
                was_on=True, previous_app=None, return_to_previous=pause, art_mode=True
            )
        if (ocf := self._ocf_on_input()) is not None:
            # No app to pause or reopen (the REST `visible` flag would still name
            # the last one): only the input to switch back to.
            return _Interruption(
                was_on=True,
                previous_app=None,
                return_to_previous=pause,
                ocf_input=ocf.input_source,
            )
        if (hdmi := self._ip_hdmi_on_screen()) is not None:
            # Same as above for a TV that only IP Control can read: the REST
            # `visible` flag would name the last app, and closing Samstream lands
            # on TV Plus (issue #29).
            return _Interruption(
                was_on=True, previous_app=None, return_to_previous=pause, ip_input=hdmi
            )
        try:
            previous = await (front or self.coordinator.async_current_app)()
        except SamstreamError:
            previous = None
        if previous == SAMSTREAM_APP_ID:
            previous = None
        return await self._async_remember_app(previous, pause=pause)

    async def _async_remember_app(
        self, previous: str | None, *, pause: bool
    ) -> _Interruption:
        """Note the app on screen (if any), pausing it unless already paused."""
        # Asked before Samstream takes over, whose own video would count. Where
        # the TV cannot tell, a pause sent through HA (card, automation) is the
        # one thing known. Paused stays paused afterwards.
        paused = None
        if previous is not None:
            with self._timed("playing or paused check"):
                paused = await self._async_paused()
            if paused is None:
                paused = self._paused_app == previous
        resume = (
            previous is not None
            and not paused
            and self.coordinator.config_entry.options.get(CONF_RESUME, True)
        )
        if resume and pause:
            with contextlib.suppress(SamstreamError), self._timed("pause key"):
                await self.coordinator.tv.send_keys(["KEY_PAUSE"])
        return _Interruption(
            was_on=True,
            previous_app=previous,
            return_to_previous=pause,
            resume=resume,
        )

    async def _async_samstream_in_front(self) -> bool:
        try:
            status = await self.coordinator.tv.app_status(SAMSTREAM_APP_ID)
        except SamstreamError:
            return True  # Unknown: act as asked.
        return status is None or status.visible

    @callback
    def _on_first_frame(self, seq: int) -> None:
        """Start `duration` now: the TV shows the camera."""
        if self._awaited_frame is not None and seq >= self._awaited_frame[0]:
            self._log_elapsed("first frame on the TV", self._awaited_frame[1])
            self._awaited_frame = None
        if self._play_seq is None or seq < self._play_seq or self._frame_seen:
            return
        self._frame_seen = True
        if self._duration and self._cancel_return is not None:
            self._cancel_timed_return()
            self._schedule_return(self._duration)

    @callback
    def _on_ended(self, seq: int) -> None:
        """Go back now: a video from the media library ended."""
        if seq != self._play_seq:
            return
        self._cancel_timed_return()
        self.hass.async_create_task(self._async_timed_return(None))

    @callback
    def _on_closed(self, seq: int) -> None:
        """Resume the app underneath: the viewer pressed Back on the TV."""
        if seq != self._play_seq or self._interruption is None:
            return
        interruption, self._interruption = self._interruption, None
        self._closed_at = time.monotonic()
        self._cancel_timed_return()
        self._play_seq, self._stream_url, self._frame_seen = None, None, False
        self._show_handed_back(interruption)
        if interruption.previous_app:
            if interruption.return_to_previous:
                self._returning = interruption
            self.hass.async_create_task(self._async_back_to_app(interruption))
        elif interruption.art_mode:
            self.hass.async_create_task(self._async_return_to_art_mode())
        elif interruption.was_on and interruption.return_to_previous:
            self.hass.async_create_task(self._async_return_to_input(interruption))

    async def _async_back_to_app(self, interruption: _Interruption) -> None:
        """Make sure the app underneath is back after Back, then resume it.

        Some TVs do not go back to it by themselves when Samstream exits: a
        2021 QN95A lands on Samsung TV Plus every time.
        """
        app_id = interruption.previous_app
        takeovers = self._takeovers
        await asyncio.sleep(INPUT_DELAY_SECONDS)
        try:
            front = await self.coordinator.async_current_app()
        except SamstreamError:
            front = app_id  # Unknown: leave the screen alone, as before.
        if takeovers != self._takeovers:
            return  # A new camera is on the TV: nothing may cover it.
        if app_id and front != app_id and interruption.return_to_previous:
            _LOGGER.debug(
                "%s: after Back the TV shows %s, not %s: opening it again",
                self.entity_id,
                front,
                app_id,
            )
            with contextlib.suppress(HomeAssistantError, SamstreamError):
                await self._async_launch(app_id)
        if takeovers == self._takeovers:
            self._returning = None
        if interruption.resume:
            await self._async_resume_after_back(takeovers)

    async def _async_resume_after_back(self, takeovers: int) -> None:
        await asyncio.sleep(RESUME_DELAY_SECONDS)
        if takeovers != self._takeovers:
            return
        with contextlib.suppress(SamstreamError):
            await self.coordinator.tv.send_keys(["KEY_PLAY"])
        await self.coordinator.async_request_refresh()

    def _on_home(self) -> bool:
        """Tell whether the Home screen is up (not Live TV, an input or an app)."""
        data = self.coordinator.data
        return data.is_on and data.app_id == TV_HOME_APP

    def _on_content_layer(self) -> bool:
        """Tell whether Samsung TV Plus or Live TV is on screen (what Home hides)."""
        data = self.coordinator.data
        return data.app_id == TV_PLUS_APP or (
            data.ocf is not None and data.ocf.content_input == "dtv"
        )

    def _screen_key(self) -> tuple[str | None, str | None]:
        """Name what is on screen: the app, or the input when no app is."""
        data = self.coordinator.data
        return data.app_id, data.ocf.input_source if data.ocf else None

    def _drop_home_return(self) -> None:
        """Forget the card over Home: nothing will press Home for it."""
        pending, self._home_return = self._home_return, None
        if pending is not None:
            for cancel in (pending.cancel_wait, pending.cancel_return):
                if cancel is not None:
                    cancel()

    def _plan_home_return(self, *, was_home: bool, seconds: float) -> None:
        """See whether the TV leaves Home for the picture card just accepted.

        The card is a window of its own, and over Home it can make the TV show
        the content layer behind it (a Frame went to Samsung TV Plus and stayed
        there). When it was on Home, and goes, Home is pressed again after the card,
        if the TV is then on Samsung TV Plus or Live TV and nowhere else.
        Another card while the first one's push still stands keeps the plan; any
        other case drops it, and a TV that was not on Home gets no Home press.
        """
        pending = self._home_return
        if (
            pending is not None
            and pending.left_to is not None
            and self._screen_key() == pending.left_to
        ):
            pending.seconds = seconds
            # This card is fetched first, and may open later than the last one.
            self._schedule_home_press(
                pending, seconds + HOME_LEAVE_SECONDS + HOME_RETURN_MARGIN_SECONDS
            )
            return
        self._drop_home_return()
        if not was_home:
            return
        pending = _HomeReturn(seconds=seconds)
        pending.cancel_wait = async_call_later(
            self.hass, HOME_LEAVE_SECONDS, self._home_was_kept
        )
        self._home_return = pending

    @callback
    def _home_was_kept(self, _now: datetime) -> None:
        """Forget the card: it did not move the TV off Home, so nothing to undo."""
        pending = self._home_return
        if pending is not None and pending.left_to is None:
            self._drop_home_return()

    @callback
    def _screen_changed(self) -> None:
        """Note the TV leaving Home for the card, or the viewer going elsewhere."""
        pending = self._home_return
        if pending is None:
            return
        if not self.coordinator.data.is_on or self._interruption is not None:
            self._drop_home_return()
            return
        key = self._screen_key()
        now = time.monotonic()
        if pending.left_to is None:
            if key[0] == TV_HOME_APP:
                return
            pending.left_to, pending.left_at = key, now
            if pending.cancel_wait is not None:
                pending.cancel_wait()
                pending.cancel_wait = None
            self._schedule_home_press(
                pending, pending.seconds + HOME_RETURN_MARGIN_SECONDS
            )
        elif key != pending.left_to:
            if key[0] != TV_HOME_APP and now - pending.left_at < HOME_SETTLE_SECONDS:
                pending.left_to = key  # the same move, still settling
            else:
                self._drop_home_return()  # back on Home, or the viewer chose something

    def _schedule_home_press(self, pending: _HomeReturn, delay: float) -> None:
        if pending.cancel_return is not None:
            pending.cancel_return()
        pending.cancel_return = async_call_later(
            self.hass, delay, self._async_press_home
        )

    async def _async_press_home(self, _now: datetime) -> None:
        """Bring the TV back to Home, if the card sent it away and it is still there."""
        pending, self._home_return = self._home_return, None
        if pending is None:
            return
        pending.cancel_return = None
        if pending.cancel_wait is not None:
            pending.cancel_wait()
        if (
            pending.left_to is None
            or not self.coordinator.data.is_on
            or self._interruption is not None
            or self._screen_key() != pending.left_to
            # Only the layer behind Home: never pull the viewer out of an app.
            or not self._on_content_layer()
        ):
            return
        _LOGGER.debug("%s: the card is gone, back to Home", self.entity_id)
        try:
            await self._async_key("KEY_HOME")
        except HomeAssistantError as err:
            _LOGGER.warning("Could not go back to Home after the card: %s", err)

    def _schedule_return(self, delay: float) -> None:
        self._cancel_return = async_call_later(
            self.hass, delay, self._async_timed_return
        )

    def _cancel_timed_return(self) -> None:
        if self._cancel_return is not None:
            self._cancel_return()
            self._cancel_return = None

    async def _async_timed_return(self, _now: datetime | None) -> None:
        self._cancel_return = None
        try:
            await self.async_stop_stream()
        except HomeAssistantError as err:
            _LOGGER.warning("Could not return from the camera: %s", err)

    async def _async_launch(self, app_id: str) -> None:
        """Open an app, retrying while the TV's REST server briefly drops out."""
        for _ in range(LAUNCH_ATTEMPTS - 1):
            try:
                await self.coordinator.tv.launch_app(app_id)
            except SamstreamConnectionError as err:
                _LOGGER.debug(
                    "%s: launch not accepted (%s), trying again",
                    self.entity_id,
                    type(err).__name__,
                )
                await asyncio.sleep(LAUNCH_RETRY_SECONDS)
            else:
                return
        await self._async_call(self.coordinator.tv.launch_app(app_id))

    @contextlib.contextmanager
    def _timed(self, step: str) -> Iterator[None]:
        """Log at debug level how long one step of showing something took."""
        start = time.monotonic()
        outcome = "failed after"
        try:
            yield
            outcome = "took"
        finally:
            _LOGGER.debug(
                "%s: %s %s %.2f s",
                self.entity_id,
                step,
                outcome,
                time.monotonic() - start,
            )

    def _log_elapsed(self, event: str, since: float) -> None:
        _LOGGER.debug(
            "%s: %s after %.2f s", self.entity_id, event, time.monotonic() - since
        )

    async def _async_wait_until_on(self) -> None:
        """After waking the TV, give it time to accept the launch."""
        coordinator = self.coordinator
        macs = coordinator.wol_macs
        for second in range(WAKE_WAIT_SECONDS):
            if await coordinator.tv.is_on():
                return
            if macs and second and second % WOL_REPEAT_SECONDS == 0:
                # A missed wake-up: Wake-on-LAN again (never turns it off).
                coordinator.note_contact("command: Wake-on-LAN again")
                for mac in macs:
                    with contextlib.suppress(SamstreamError, OSError):
                        await coordinator.tv.wake_on_lan(mac, coordinator.wol_target)
            await asyncio.sleep(1)
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="tv_did_not_wake"
        )

    async def _async_turn_off_verified(self) -> None:
        """Back to standby (Samstream woke the TV); check it, retry once."""
        tv = self.coordinator.tv
        if self._frame:
            # A Frame reports "on" in Art Mode too: a retry would flip it back.
            await self._async_call(self._power_off())
            return
        for _attempt in range(2):
            await self._async_call(tv.power_off())
            for _ in range(OFF_WAIT_SECONDS):
                await asyncio.sleep(1)
                if not await tv.is_on():
                    self.coordinator.async_mark_off()
                    return
        _LOGGER.warning("%s did not go back to standby", self.entity_id)

    async def _async_require_art(self) -> None:
        """Accept a Frame, or any TV whose art channel answers.

        Some TVs with Art Mode report `FrameTVSupport: false` (the 2026 S99H).
        """
        if self._frame or self.coordinator.art_found:
            return
        try:
            async with asyncio.timeout(ART_MODE_WAIT), self.coordinator.tv.art() as art:
                await art.get_art_mode()
        except (SamstreamError, TimeoutError) as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="not_a_frame"
            ) from err
        self.coordinator.art_found = True
        self.async_write_ha_state()

    async def async_select_art(self, content_id: str, matte: str | None = None) -> None:
        """Show one stored artwork on a Frame (the `select_art` action).

        `matte` (`none` or `<style>_<colour>`) changes its border first.
        """
        await self._async_require_art()
        await self._async_call(self.coordinator.tv.art_select(content_id, matte=matte))
        await self.coordinator.async_request_refresh()

    async def async_list_art(self, category: str | None = None) -> ServiceResponse:
        """Return a Frame's stored artwork with thumbnail links (`list_art`).

        Each item has its `content_id` (for `select_art`) and a signed
        `thumbnail` link valid for a day, so a dashboard can show a picker.
        `mattes` lists the borders the TV offers (styles, colours as RGB) and
        `upload_url` is where the card POSTs a cropped picture.
        """
        await self._async_require_art()
        tv = self.coordinator.tv

        async def _listing() -> tuple[list[dict[str, Any]], str | None, Any]:
            async with tv.art() as art:
                items = await art.available(category)
                return items, await art.current(), await art.mattes()

        items, current, (styles, colours) = await self._async_call(_listing())
        entry_id = self.coordinator.config_entry.entry_id
        return {
            "current": current,
            "art": describe_art(self.hass, entry_id, items),  # type: ignore[dict-item]
            "mattes": {
                "styles": styles,
                "colours": {name: list(rgb) for name, rgb in colours.items()},
            },
            "upload_url": upload_url(entry_id),
        }

    async def async_upload_art(
        self, path: str, *, show: bool = False
    ) -> ServiceResponse:
        """Upload an image to a Frame's "My Photos" (the `upload_art` action).

        `path` is an image file in the HA config dir. The new artwork's id is
        returned so it can be shown later; `show: true` switches to it at once.
        The user can also pick it from Art Mode on the TV.
        """
        await self._async_require_art()
        resolved = await resolve_package_path(self.hass, path)
        suffix = resolved.suffix.lower().lstrip(".")
        file_type = "jpg" if suffix in ("jpg", "jpeg") else "png"
        try:
            image = await self.hass.async_add_executor_job(resolved.read_bytes)
        except OSError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="art_file_unreadable",
                translation_placeholders={"path": path, "error": str(err)},
            ) from err
        content_id = await self._async_call(
            self.coordinator.tv.art_upload(image, file_type=file_type, show=show)
        )
        if show:
            await self.coordinator.async_request_refresh()
        return {"content_id": content_id}

    async def async_refresh_settings(self) -> ServiceResponse:
        """Read the TV's Quick Settings now (the `refresh_settings` action).

        Updates the Energy saving (TV menu) and TV settings sensors and returns
        what was read: per item its untranslated `value`, the `label` the TV
        shows, its `choices` and whether it is `dimmed`.
        """
        coordinator = self.coordinator
        settings = await self._async_call(coordinator.async_refresh_tv_settings())
        refreshed = coordinator.settings_refreshed
        return {
            "refreshed": refreshed.isoformat() if refreshed else None,
            "settings": {
                key: {
                    "value": setting.value,
                    "label": setting.label,
                    "choices": list(setting.choices),
                    "dimmed": setting.dimmed,
                    "placeholder": setting.placeholder,
                }
                for key, setting in sorted(settings.items())
            },
        }

    async def async_install_app(self, path: str | None = None) -> ServiceResponse:
        """Install Samstream over sdb (the `install_app` action).

        Without `path` the bundled app is signed with HA's certificates; a given
        package is re-signed when signing is set up, else installed as is.
        """
        package = await resolve_package_path(self.hass, path) if path else None
        result = await async_install_package(
            self.hass, self.coordinator.config_entry, package
        )
        log: list[JsonValueType] = list(result.lines)
        return {"app_id": result.app_id, "log": log}

    async def async_export_app(self, *, legacy: bool = False) -> ServiceResponse:
        """Offer the TV app as an unsigned download (the `export_app` action)."""
        user_id = self._context.user_id if self._context else None
        if user_id:
            user = await self.hass.auth.async_get_user(user_id)
            if user is None or not user.is_admin:
                raise Unauthorized(context=self._context)
        entry = self.coordinator.config_entry
        url = async_offer_export(
            self.hass,
            package_settings(self.hass, entry),
            entry.title,
            legacy=legacy,
        )
        return {"url": url}

    async def async_uninstall_app(self) -> ServiceResponse:
        """Remove both Samstream apps from the TV (the `uninstall_app` action)."""
        removed = await async_uninstall_package(
            self.hass, self.coordinator.config_entry
        )
        removed_ids: list[JsonValueType] = list(removed)
        return {"removed": removed_ids}

    async def async_local_control_request(
        self, *, method: str, resource: str, body: dict[str, Any] | None = None
    ) -> ServiceResponse:
        """Read or write one local-control resource (`local_control_request`)."""
        device = self.coordinator.ocf_device
        if device is None or not await device.wait_connected(RECONNECT_WAIT_SECONDS):
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="local_control_unavailable"
            )
        try:
            if method == "get":
                code, answer = await device.request(GET, resource)
            elif method == "reply":
                # Set (or with no body, clear) our answer to the TV's own
                # request for `resource`: body = {"code": "2.05", "body": ...}.
                if resource == "/samstream/drop":  # make the TV sign in again
                    device.drop()
                elif resource == "/samstream/observe_state":  # experiment switch
                    device.observe_state = bool((body or {}).get("body", True))
                elif body is None:
                    device.replies.pop(resource, None)
                else:
                    device.replies[resource] = (
                        code_value(str(body.get("code", "2.05"))),
                        body.get("body"),
                    )
                replies: list[JsonValueType] = [*sorted(device.replies)]
                return {"code": "set", "body": {"replies": replies}}
            elif method == "push":
                # Notify the TV on its own subscription (e.g. /service/observe).
                held = await device.push(resource, body or {})
                subscriptions: list[JsonValueType] = list(held)
                return {"code": "pushed", "body": {"subscriptions": subscriptions}}
            else:
                code, answer = await device.request(POST, resource, body or {})
        except OcfError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        return {"code": code_text(code), "body": _json_safe(answer)}

    async def async_send_text(self, *, text: str, done: bool = True) -> None:
        """Type into the TV's on-screen keyboard (the `send_text` action)."""
        await self._async_call(self.coordinator.tv.send_text(text, done=done))

    async def async_send_keys(
        self, *, keys: list[str], repeats: int = 1, delay: float = 0.4, hold: float = 0
    ) -> None:
        """Press remote keys in order (the `send_keys` action)."""
        await self._async_call(
            self.coordinator.tv.send_keys(
                [normalize_key(key) for key in keys],
                repeats=repeats,
                delay=delay,
                hold=hold,
            )
        )

    async def async_hold_key(self, key: str, seconds: float) -> None:
        """Press and hold a remote key (the `hold_key` action)."""
        await self._async_call(
            self.coordinator.tv.send_keys([normalize_key(key)], hold=seconds)
        )

    async def async_pointer(
        self,
        move_x: int = 0,
        move_y: int = 0,
        click: str | None = None,
        scroll: str | None = None,
        scroll_steps: int = 1,
    ) -> None:
        """Move the TV's pointer, click and/or scroll (the `pointer` action)."""
        tv = self.coordinator.tv
        if move_x or move_y:
            await self._async_call(tv.move_pointer(move_x, move_y))
        if click:
            await self._async_call(tv.click(click))
        if scroll:
            await self._async_call(tv.scroll(scroll, scroll_steps))

    async def async_open_url(self, *, url: str) -> None:
        """Open a link on the TV (the `open_url` action).

        A YouTube link opens the YouTube app on that video; any other URL opens
        the TV's web browser. Samstream opens the app from the inside (Tizen app
        control), because the TV ignores a remote launch that carries a URL.
        """
        video = youtube_id(url)
        if not video and not url.lower().startswith(("http://", "https://")):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="url_required"
            )
        if not self.coordinator.data.is_on:
            await self.async_turn_on()
            await self._async_wait_until_on()
            await self.coordinator.async_request_refresh()
        # Casting leaves Samstream behind another app: no camera return to keep.
        self._cancel_timed_return()
        self._interruption = None
        if video:
            # YouTube plays a chosen video over the Lounge protocol (HA-side);
            # the Samstream app is not involved.
            await self._async_call(self.coordinator.tv.cast_youtube(video))
            return
        # Any other URL opens in the TV browser, launched by the Samstream app
        # (Tizen app-control), because the TV ignores a remote launch with a URL.
        entry = self.coordinator.config_entry
        ensure_tv_secret(self.hass, entry)
        set_command(self.hass, entry, {"action": "open", "url": url})
        await self._async_launch(SAMSTREAM_APP_ID)

    async def async_art_mode(self) -> None:
        """Toggle Art Mode on a Frame TV (the `art_mode` action).

        The power key flips the Frame between normal TV and Art Mode without
        turning it fully off. Selecting the artwork needs SmartThings and is not
        possible over the local channel on newer Frames.
        """
        self.coordinator.note_contact("command: art mode key")
        await self._async_call(self.coordinator.tv.toggle_art_mode())
        await self.coordinator.async_request_refresh()

    async def _async_key(self, key: str) -> None:
        await self._async_call(self.coordinator.tv.send_keys([key]))
        await self.coordinator.async_request_refresh()


def _corner_box(
    options: Mapping[str, Any], size: str | None, orientation: str | None
) -> str:
    """Name the corner box the notifier draws: a size, tall for a doorbell (#31)."""
    size = size or options.get(CONF_CORNER_SIZE, DEFAULT_CORNER_SIZE)
    return f"{size}_portrait" if orientation == "portrait" else size


def _ocf_names_an_app(ocf: OcfTvState | None) -> bool:
    """Tell whether local control names an app in front (not Home or Samstream)."""
    return (
        ocf is not None
        and ocf.content_input == "webapp"
        and ocf.app_id not in (None, TV_HOME_APP, SAMSTREAM_APP_ID)
    )


def _ocf_input_name(ocf: OcfTvState | None) -> str | None:
    """Display name of the input on screen, None while an app is in front."""
    if ocf is None or ocf.content_input in (None, "webapp"):
        return None
    # Content and input arrive as separate reports. A current DTV programme
    # is stronger evidence than the previous HDMI input's cached name.
    current = "dtv" if ocf.content_input == "dtv" else ocf.input_source
    if current is None or (ocf.content_input == "hdmi" and current == "dtv"):
        return None
    for source_id, name in ocf.input_sources:
        if source_id == current:
            return name
    return "TV" if current == "dtv" else current


def _on_channel(ocf: OcfTvState | None) -> bool:
    return (
        ocf is not None
        and ocf.content_input not in (None, "webapp", "hdmi")
        and bool(ocf.channel_name or ocf.channel_number)
    )


async def _sent(command: Awaitable[int]) -> None:
    """Send an OCF write; the TV acts even when it answers an error code."""
    await command


def _json_safe(value: Any) -> JsonValueType:
    """CBOR answers may hold bytes; a service response must be JSON."""
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_safe(v) for v in value]
    if value is None or isinstance(value, str | int | float | bool):
        return value
    return str(value)


def _is_http(media_id: str) -> bool:
    return media_id.startswith(("http://", "https://"))


def _title_from(media_id: str) -> str:
    """File name without folders, query or extension, as a fallback title."""
    name = media_id.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[0] if "." in name else name


def _ip_input(source: str, listed: tuple[TvSource, ...]) -> str | None:
    """Return IP Control's word for a source ("PC" -> "HDMI1"), if it has one."""
    wanted = _source_match(source)
    for each in listed:
        if each.name == source or _source_match(each.name) == wanted:
            wanted = _source_match(each.source_id.rsplit("@", 1)[-1])
            break
    if wanted in {"hdmi1", "hdmi2", "hdmi3", "hdmi4"}:
        return wanted.upper()
    return "TV" if wanted in {"tv", "livetv"} else None


def _ip_input_name(
    value: str, listed: tuple[TvSource, ...], options: Mapping[str, Any]
) -> str:
    """Return the name in the source list for an input IP Control reports."""
    for each in listed:
        if _ip_input(each.name, listed) == value:
            return each.name
    for name in source_keys(options):
        if _ip_input(name, ()) == value:
            return name
    return value


def _source_match(name: str) -> str:
    """Return a source name without case, spaces or punctuation, to compare."""
    return "".join(ch for ch in name.casefold() if ch.isalnum())


def source_key(source: str | None) -> str | None:
    """Remote key for an input the TV app reported ("TV1" -> KEY_TV)."""
    if not source:
        return None
    if source.startswith("TV"):
        return "KEY_TV"
    if source.startswith("HDMI") and source[4:].isdigit():
        return f"KEY_HDMI{source[4:]}"
    return None
