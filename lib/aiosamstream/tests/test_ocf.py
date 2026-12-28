"""The local OCF cloud: codecs, certificates, state, and a fake TV over TLS."""

import asyncio
import contextlib
import datetime as dt
import json
import socket
import ssl
from collections.abc import AsyncIterator
from typing import Any

import pytest
from aiosamstream import OcfError, OcfNotConnectedError
from aiosamstream.ocf import (
    CloudDevice,
    OcfCloud,
    OcfTvState,
    cbor,
    cloud,
    generate_identity,
    issue_server_certificate,
    load_identity,
    server_ssl_context,
)
from aiosamstream.ocf.coap_tcp import (
    ABORT,
    CHANGED,
    CONTENT,
    CSM,
    GET,
    OBSERVE,
    PING,
    PONG,
    POST,
    RELEASE,
    UNAUTHORIZED,
    VALID,
    CoapError,
    FrameReader,
    Message,
    encode,
    path_options,
)
from aiosamstream.ocf.state import AUDIO, CHANNEL, CONTENT_INFO, INPUT_SOURCE, apply
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

pytestmark = pytest.mark.enable_socket

TV = "x.com.samsung.tv."
PROVISIONING = "/sec/provisioninginfo"
DEVICE_ID = "a63c3d4d-5237-a426-7130-9d7e14d09624"
TOKEN = "per-tv-secret"
IDENTITY = generate_identity()

# Bodies as the QN800C sent them through the local cloud.
BODIES: dict[str, dict[str, Any]] = {
    CONTENT_INFO: {
        f"{TV}input": "webapp",
        f"{TV}title": "YouTube",
        f"{TV}subtitle": "9Ur5IzDKqV.TizenYouTube",
    },
    INPUT_SOURCE: {
        f"{TV}supportedModes": [
            {f"{TV}name": "TV", f"{TV}id": "dtv"},
            {f"{TV}name": "HDMI 1", f"{TV}id": "HDMI1"},
        ],
        f"{TV}currentMode": "dtv",
    },
    AUDIO: {"volume": 19, "mute": False},
    "/sec/tv/switch/binary": {"value": True},
    "/sec/tv/channel": {f"{TV}channelNumber": "154", f"{TV}channelName": "Al-Majd3"},
    "/sec/tv/mode/sound": {
        f"{TV}supportedModes": [{f"{TV}name": "عادي", f"{TV}id": "modeStandard"}],
        f"{TV}currentMode": "modeStandard",
    },
    "/sec/tv/networkinfo": {"rssi": 3, "ch": 36},
}


# --- codecs ----------------------------------------------------------------


def test_cbor_round_trip() -> None:
    value = {
        "a": [1, -5, 300, 70000, 2**40],
        "b": b"\x00\x01",
        "t": "عادي",
        "x": None,
        "y": True,
        "f": 1.5,
    }
    assert cbor.loads(cbor.dumps(value)) == value


def test_cbor_rejects_hostile_input() -> None:
    with pytest.raises(cbor.CborError):
        cbor.loads(b"\x81" * 100 + b"\x00")  # nested past MAX_DEPTH
    with pytest.raises(cbor.CborError):
        cbor.loads(b"\x5a\xff\xff\xff\xff")  # 4 GB byte string, 0 bytes present
    assert cbor.loads(b"\x62\xff\xfe") == "��"  # bad UTF-8 is replaced


def test_frame_round_trip_and_split_reads() -> None:
    message = Message(
        POST,
        b"\x01\x02\x03\x04",
        (*path_options("/sec/tv/audio?if=oic.if.a"), (OBSERVE, b"")),
        cbor.dumps({"volume": 3} | {f"k{i}": "v" * 20 for i in range(30)}),
    )
    raw = encode(message)
    reader = FrameReader()
    assert reader.feed(raw[:3]) == []
    [decoded] = reader.feed(raw[3:] + encode(Message(PING, b"\x09")))[:1]
    assert decoded.path == "/sec/tv/audio"
    assert decoded.values(15) == [b"if=oic.if.a"]
    assert decoded.has(OBSERVE)
    assert cbor.loads(decoded.payload)["volume"] == 3


def test_frame_limits() -> None:
    with pytest.raises(CoapError):
        FrameReader(max_frame=100).feed(encode(Message(POST, b"", (), b"x" * 200)))
    with pytest.raises(CoapError):
        FrameReader().feed(b"\x0f\x01")  # token length 15


# --- state -------------------------------------------------------------------


def test_state_from_bodies() -> None:
    state = OcfTvState()
    for href, body in BODIES.items():
        state = apply(state, href, body)
    assert state.power is True
    assert (state.volume, state.muted) == (19, False)
    assert state.input_source == "dtv"
    assert state.input_sources == (("dtv", "TV"), ("HDMI1", "HDMI 1"))
    assert (state.content_input, state.content_title) == ("webapp", "YouTube")
    assert state.app_id == "9Ur5IzDKqV.TizenYouTube"
    assert (state.channel_number, state.channel_name) == ("154", "Al-Majd3")
    assert state.sound_modes == (("modeStandard", "عادي"),)
    assert (state.wifi_rssi, state.wifi_channel) == (3, 36)
    # The app's icon path carries the ID the REST API uses.
    assert state.store_app_id is None
    icon = "/opt/share/webappservice/apps_icon/all/111299001912/304x304.png"
    app = {**BODIES[CONTENT_INFO], f"{TV}thumbnailpath": icon}
    assert apply(state, CONTENT_INFO, app).store_app_id == "111299001912"
    # Live TV: the subtitle is programme text, not an app id.
    live = apply(state, CONTENT_INFO, {f"{TV}input": "dtv", f"{TV}subtitle": "News"})
    assert live.app_id is None
    assert apply(state, AUDIO, "garbage") is state
    assert apply(state, "/oic/d", {"n": "TV"}) is state


# --- certificates --------------------------------------------------------------


def test_identity_import_checks_the_key() -> None:
    again = load_identity(IDENTITY.ca_der, IDENTITY.ca_key_pem, IDENTITY.cloud_uuid)
    assert again.ca_der == IDENTITY.ca_der
    other = generate_identity()
    with pytest.raises(ValueError, match="does not match"):
        load_identity(IDENTITY.ca_cert_pem, other.ca_key_pem, IDENTITY.cloud_uuid)
    with pytest.raises(ValueError, match="badly formed"):
        load_identity(IDENTITY.ca_cert_pem, IDENTITY.ca_key_pem, "not-a-uuid")


# --- the cloud, with a fake TV over TLS ---------------------------------------


class FakeTV:
    """Dials the cloud like the TV: sign up, sign in, answer reads and commands."""

    def __init__(self, port: int, token: str = TOKEN) -> None:
        self.port = port
        self.token = token
        self.commands: list[tuple[str, Any]] = []
        self.observed: list[str] = []
        self.sign_up: dict[str, Any] = {}
        self.closed = asyncio.Event()
        self.reply_to_posts = True
        self.pushes: set[str] = set()  # reads it agrees to push changes of

    async def connect(self) -> None:
        context = ssl.create_default_context(cadata=IDENTITY.ca_der)
        context.check_hostname = False  # the TV checks the chain, not the name
        self.reader, self.writer = await asyncio.open_connection(
            "127.0.0.1", self.port, ssl=context
        )
        self.frames = FrameReader()
        self.inbox: asyncio.Queue[Message] = asyncio.Queue()
        self.task = asyncio.create_task(self._read())

    async def _read(self) -> None:
        while chunk := await self.reader.read(65536):
            for message in self.frames.feed(chunk):
                await self._on(message)
        self.closed.set()

    async def _on(self, message: Message) -> None:
        if message.code in (CSM, PONG):
            return
        if message.code >= 0x40:
            await self.inbox.put(message)
            return
        if message.code == GET:
            self.observed.append(message.path)
            body = BODIES.get(message.path)
            if body is None:
                self.send(Message(0x84, message.token))  # 4.04
            else:
                pushed = message.has(OBSERVE) and message.path in self.pushes
                options = ((OBSERVE, b""),) if pushed else ()
                self.send(Message(CONTENT, message.token, options, cbor.dumps(body)))
        elif message.code == POST:
            self.commands.append((message.path, cbor.loads(message.payload)))
            if self.reply_to_posts:
                self.send(Message(0x80, message.token))  # 4.00, as Samsung does

    def send(self, message: Message) -> None:
        self.writer.write(encode(message))

    async def call(self, path: str, body: dict[str, Any]) -> Message:
        self.send(Message(POST, b"\x07", tuple(path_options(path)), cbor.dumps(body)))
        return await asyncio.wait_for(self.inbox.get(), 5)

    async def sign_in(self) -> None:
        reply = await self.call(
            "/oic/account",
            {
                "di": DEVICE_ID,
                "accesstoken": self.token,
                "uid": "u",
                "authprovider": "x",
            },
        )
        assert reply.code == CHANGED
        self.sign_up = cbor.loads(reply.payload)
        reply = await self.call(
            "/oic/account/session",
            {"di": DEVICE_ID, "accesstoken": self.token, "login": True},
        )
        assert reply.code == CHANGED

    async def close(self) -> None:
        self.writer.close()
        self.task.cancel()


@pytest.fixture
async def ocf_cloud() -> AsyncIterator[tuple[OcfCloud, CloudDevice, list[CloudDevice]]]:
    chain, key = issue_server_certificate(IDENTITY, "127.0.0.1")
    updates: list[CloudDevice] = []
    server = OcfCloud(
        await asyncio.to_thread(server_ssl_context, chain, key),
        cloud_uuid=IDENTITY.cloud_uuid,
        ca_der=IDENTITY.ca_der,
        cis="coaps+tcp://127.0.0.1:5684",
        listener=updates.append,
    )
    device = server.allow("entry", TOKEN)
    await server.start(0, "127.0.0.1")
    yield server, device, updates
    await server.stop()


async def _until(check: Any) -> None:
    async with asyncio.timeout(5):
        while not check():  # noqa: ASYNC110 - polling state the server owns
            await asyncio.sleep(0.01)


async def test_tv_signs_in_and_reports_state(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, updates = ocf_cloud
    assert server.port
    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    assert tv.sign_up["sid"] == IDENTITY.cloud_uuid
    assert tv.sign_up["certificate"] == IDENTITY.ca_der
    assert tv.sign_up["redirecturi"] == "coaps+tcp://127.0.0.1:5684"
    await _until(lambda: device.state.volume == 19 and device.state.power)
    assert device.connected
    assert device.host == "127.0.0.1"
    assert device.state.app_id == "9Ur5IzDKqV.TizenYouTube"
    assert set(tv.observed) == set(cloud.STATE_RESOURCES)
    assert updates

    # Commands go down the TV's connection; 4.00 is returned, not raised.
    assert await device.set_volume(150) == 0x80
    await device.set_mute(muted=True)
    await device.select_input("HDMI1")
    await device.send_key("KEY_HOME")
    assert tv.commands == [
        (AUDIO, {"volume": 100}),
        (AUDIO, {"mute": True}),
        (INPUT_SOURCE, {f"{TV}currentMode": "HDMI1"}),
        ("/sec/tv/virtualremote", {"x.com.samsung.control.remote": "KEY_HOME"}),
    ]
    assert (await device.get(AUDIO))["volume"] == 19
    with pytest.raises(OcfError):
        await device.get("/sec/tv/missing")
    await tv.close()
    await _until(lambda: not device.connected)

    # The journal tells a bug report what the connection did.
    events = [entry["event"] for entry in device.journal]
    # "time", not "at": diagnostics redact "at" (the cloud token's key).
    assert all("time" in entry and "at" not in entry for entry in device.journal)
    assert events[0] == "connected"
    assert "tv power" in events
    assert events[-1] == "disconnected"
    ended = device.journal[-1]["detail"]
    assert "we sent" in ended
    assert "the TV asked:" in ended
    assert "never answered" in ended
    assert "ended: the TV closed the connection (plain EOF)" in ended


async def test_unknown_token_is_refused(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    tv = FakeTV(server.port, token="wrong")
    await tv.connect()
    reply = await tv.call("/oic/account", {"di": DEVICE_ID, "accesstoken": "wrong"})
    assert reply.code == UNAUTHORIZED
    await asyncio.wait_for(tv.closed.wait(), 5)
    assert not device.connected


async def test_requests_before_sign_in_are_refused(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, _, _ = ocf_cloud
    assert server.port
    tv = FakeTV(server.port)
    await tv.connect()
    reply = await tv.call("/oic/rd", {"links": []})
    assert reply.code == UNAUTHORIZED
    await tv.close()


async def test_known_tv_asking_before_sign_in_gets_no_reply(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    device.host = "127.0.0.1"  # it signed in from here before
    tv = FakeTV(server.port)
    await tv.connect()
    call = asyncio.ensure_future(tv.call("/oic/rd", {"links": []}))
    await asyncio.wait_for(tv.closed.wait(), 5)
    assert not call.done() or call.exception() is not None
    call.cancel()


async def test_rejected_certificate_is_logged(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    server, _, _ = ocf_cloud
    assert server.port
    strict = ssl.create_default_context()  # does not trust our CA

    def connect() -> None:  # a blocking client sends its TLS alert before closing
        with socket.create_connection(("127.0.0.1", server.port), 5) as raw:
            strict.wrap_socket(raw, server_hostname="127.0.0.1")

    with pytest.raises(ssl.SSLError):
        await asyncio.to_thread(connect)
    await _until(lambda: "failed to start" in caplog.text)


async def test_request_without_tv_times_out(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    _, device, _ = ocf_cloud
    with pytest.raises(OcfNotConnectedError):
        await device.request(GET, AUDIO, timeout=0.05)


# --- edge cases ------------------------------------------------------------------


def test_cbor_edge_cases() -> None:
    assert cbor.loads(bytes.fromhex("f93e00")) == 1.5  # half float
    assert cbor.loads(bytes.fromhex("fa3fc00000")) == 1.5  # single float
    assert cbor.loads(bytes.fromhex("f7")) is None  # undefined
    assert cbor.loads(bytes.fromhex("9f0102ff")) == [1, 2]  # indefinite array
    assert cbor.loads(bytes.fromhex("bf6161 01ff".replace(" ", ""))) == {"a": 1}
    assert cbor.loads(bytes.fromhex("7f61616162ff")) == "ab"  # indefinite text
    assert cbor.loads(bytes.fromhex("5f41014102ff")) == b"\x01\x02"
    assert cbor.loads(bytes.fromhex("c11a514b67b0")) == 1363896240  # tagged
    for bad in ("1c", "f8", "df", "9fff"[:2], "a1"):
        with pytest.raises(cbor.CborError):
            cbor.loads(bytes.fromhex(bad))
    with pytest.raises(cbor.CborError):
        cbor.dumps(object())


def test_large_frames_and_options() -> None:
    for size in (20, 400, 70000):
        message = Message(POST, b"\x01", ((11, b"p" * 300), (2000, b"v")), b"x" * size)
        [decoded] = FrameReader().feed(encode(message))
        assert decoded.payload == message.payload
        assert decoded.values(2000) == [b"v"]
    with pytest.raises(CoapError):
        encode(Message(POST, b"123456789"))
    with pytest.raises(CoapError):
        FrameReader().feed(bytes([0x30, POST, 0xF0, 0, 0]))  # reserved nibble 15
    with pytest.raises(CoapError):
        FrameReader().feed(bytes([0x20, POST, 0x15, 0]))  # option runs past frame
    reader = FrameReader()
    assert reader.feed(bytes([0xD0])) == []  # extended length not in yet
    assert reader.feed(b"") == []


def _old_ca() -> tuple[bytes, bytes]:
    """A CA as earlier releases made it: valid from yesterday."""
    identity = generate_identity()
    key = serialization.load_pem_private_key(identity.ca_key_pem, password=None)
    assert isinstance(key, ec.EllipticCurvePrivateKey)
    cert = x509.load_pem_x509_certificate(identity.ca_cert_pem)
    builder = (
        x509.CertificateBuilder()
        .subject_name(cert.subject)
        .issuer_name(cert.issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(dt.datetime.now(dt.UTC) - dt.timedelta(days=1))
        .not_valid_after(cert.not_valid_after_utc)
    )
    for extension in cert.extensions:
        builder = builder.add_extension(extension.value, extension.critical)
    old = builder.sign(key, hashes.SHA256())
    return old.public_bytes(serialization.Encoding.PEM), identity.ca_key_pem


def test_certificates_start_in_1970() -> None:
    chain, _ = issue_server_certificate(IDENTITY, "192.0.2.1")
    for cert in x509.load_pem_x509_certificates(chain):
        assert cert.not_valid_before_utc.year == 1970


def test_an_older_ca_is_re_dated_and_still_trusted() -> None:
    old_pem, key_pem = _old_ca()
    identity = load_identity(old_pem, key_pem, IDENTITY.cloud_uuid)
    new = x509.load_pem_x509_certificate(identity.ca_cert_pem)
    old = x509.load_pem_x509_certificate(old_pem)
    assert new.not_valid_before_utc.year == 1970
    assert new.subject == old.subject
    assert new.public_key() == old.public_key()
    # Loading it again changes nothing.
    again = load_identity(identity.ca_cert_pem, key_pem, identity.cloud_uuid)
    assert again.ca_cert_pem == identity.ca_cert_pem

    # A TV paired before the update still holds the old CA.
    server = server_ssl_context(*issue_server_certificate(identity, "127.0.0.1"))
    client = ssl.create_default_context(cadata=old_pem.decode())
    to_server, to_client = ssl.MemoryBIO(), ssl.MemoryBIO()
    ends = [
        client.wrap_bio(to_client, to_server, server_hostname="127.0.0.1"),
        server.wrap_bio(to_server, to_client, server_side=True),
    ]
    for _ in range(4):
        for end in ends:
            with contextlib.suppress(ssl.SSLWantReadError):
                end.do_handshake()
    assert ends[0].getpeercert()


def test_certificate_for_a_host_name() -> None:
    chain, key = issue_server_certificate(IDENTITY, "ha.local")
    assert b"BEGIN CERTIFICATE" in chain
    assert b"PRIVATE KEY" in key


async def test_session_extras(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    reply = await tv.call(
        "/oic/account/tokenrefresh", {"di": DEVICE_ID, "refreshtoken": TOKEN}
    )
    assert cbor.loads(reply.payload)["accesstoken"] == TOKEN
    reply = await tv.call("/oic/rd", {"links": [{"href": "/oic/d"}]})
    assert cbor.loads(reply.payload) == {"links": [{"href": "/oic/d"}]}
    reply = await tv.call("/oic/ping", {"in": 8})
    # 2.03 with no body, as IoTivity: 2.04 made the TV hang up.
    assert (reply.code, reply.payload) == (VALID, b"")
    # The TV's own sync GET (with Observe) is answered 2.05 with a sequence number.
    tv.send(Message(GET, b"\x08", ((OBSERVE, b""), *path_options("/service/observe"))))
    reply = await asyncio.wait_for(tv.inbox.get(), 5)
    assert (reply.code, reply.has(OBSERVE)) == (CONTENT, True)
    tv.send(Message(PING, b"\x09"))
    await _until(lambda: device.state.volume == 19)
    await device.set_power(on=False)
    await device.set_picture_mode("modeMovie")
    await device.set_sound_mode("modeAmplify")
    await device.launch_app("111299001912")
    assert [path for path, _ in tv.commands] == [
        "/sec/tv/switch/binary",
        "/sec/tv/mode/picture",
        "/sec/tv/mode/sound",
        "/sec/tv/launchapp",
    ]
    # An observe notification later on updates the state.
    token = next(t for t, h in _observed(server).items() if h == AUDIO)
    tv.send(Message(CONTENT, token, (), cbor.dumps({"volume": 7, "mute": True})))
    await _until(lambda: device.state.volume == 7)
    assert device.state.muted is True
    # A second connection from the same TV replaces the first.
    second = FakeTV(server.port)
    await second.connect()
    await second.sign_in()
    await asyncio.wait_for(tv.closed.wait(), 5)
    assert device.connected
    assert device.device_id == DEVICE_ID  # learned at sign-up
    server.forget("entry")
    await asyncio.wait_for(second.closed.wait(), 5)
    assert "entry" not in server.devices


async def test_tv_that_refuses_the_keep_alive_answer(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    profile = {"devices": [{"di": DEVICE_ID}]}
    path = "/oic/account/profile/device"

    async def read_profile(tv: FakeTV) -> Any:
        tv.send(Message(GET, b"\x07", tuple(path_options(path))))
        return cbor.loads((await asyncio.wait_for(tv.inbox.get(), 5)).payload)

    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    await tv.call(path, profile)
    # Until the TV shows it refuses 2.03, it is answered as before.
    assert await read_profile(tv) == {}
    reply = await tv.call("/oic/ping", {"inarray": [1, 8, 59]})
    assert reply.code == VALID
    reply = await tv.call("/oic/ping", {"in": 8})
    assert (reply.code, reply.payload) == (VALID, b"")
    assert not device.ping_changed
    # The same ping again: the TV did not take 2.03; from here both of its pings
    # get 2.04 with the TV's own value sent back (#37).
    reply = await tv.call("/oic/ping", {"in": 8})
    assert (reply.code, cbor.loads(reply.payload)) == (CHANGED, {"in": 8})
    assert device.ping_changed
    assert device.journal[-1]["event"] == "keep-alive"

    # Its next connection is answered that way from the start.
    again = FakeTV(server.port)
    await again.connect()
    await again.sign_in()
    reply = await again.call("/oic/ping", {"inarray": [1, 8, 59]})
    assert (reply.code, cbor.loads(reply.payload)) == (CHANGED, {"inarray": [1, 8, 59]})
    reply = await again.call("/oic/ping", {"in": 8})
    assert (reply.code, cbor.loads(reply.payload)) == (CHANGED, {"in": 8})
    assert await read_profile(again) == profile
    # What is not a valid interval list is answered 2.04 with no body, as in b7.
    for body in ({"inarray": [1, 99]}, {"inarray": []}, {"inarray": ["8"]}, {"x": 1}):
        reply = await again.call("/oic/ping", body)
        assert (reply.code, reply.payload) == (CHANGED, b"")


async def test_a_new_tv_never_gets_the_other_keep_alive_answer(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    device.standard_only = True
    device.ping_changed = True  # learned and saved before the year counted (#37)
    device.profile = {"devices": [{"di": DEVICE_ID}]}
    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    path = tuple(path_options("/oic/account/profile/device"))
    tv.send(Message(GET, b"\x07", path))  # the saved profile is still served
    served = await asyncio.wait_for(tv.inbox.get(), 5)
    assert cbor.loads(served.payload) == device.profile
    for _ in range(2):  # a repeat does not switch it either
        reply = await tv.call("/oic/ping", {"in": 8})
        assert (reply.code, reply.payload) == (VALID, b"")
    assert not device.quirk
    await tv.close()
    await _until(lambda: device.journal[-1]["event"] == "disconnected")
    assert "its pings: {'in': 8} -> 2.03" in device.journal[-1]["detail"]


async def test_every_connection_subscribes_after_a_quick_redial(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server, _, _ = ocf_cloud
    assert server.port
    monkeypatch.setattr(cloud, "READ_INTERVAL", 0.3)
    first = FakeTV(server.port)
    await first.connect()
    await first.sign_in()
    await _until(lambda: set(first.observed) == set(cloud.STATE_RESOURCES))
    second = FakeTV(server.port)
    await second.connect()
    await second.sign_in()  # within READ_INTERVAL: delayed, never skipped
    await _until(lambda: set(second.observed) == set(cloud.STATE_RESOURCES))
    await second.close()


async def test_unpushed_state_is_read_again(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    monkeypatch.setattr(cloud, "REFRESH_INTERVAL", 0.02)
    tv = FakeTV(server.port)
    tv.pushes = {CONTENT_INFO, INPUT_SOURCE}
    await tv.connect()
    await tv.sign_in()
    await _until(lambda: tv.observed.count(AUDIO) >= 3)
    # Content info is read again even though it is pushed: it shows the TV is there.
    assert tv.observed.count(CONTENT_INFO) >= 2
    assert tv.observed.count(INPUT_SOURCE) == 1
    seen = device.last_seen
    assert seen is not None
    await _until(lambda: (device.last_seen or 0) > seen)  # same state, still there
    # Re-reads reuse one token per resource.
    count = len(_observed(server))
    reads = tv.observed.count(AUDIO)
    await _until(lambda: tv.observed.count(AUDIO) >= reads + 3)
    assert len(_observed(server)) == count
    await tv.close()
    await _until(lambda: not device.connected)


def _observed(server: OcfCloud) -> dict[bytes, str]:
    [session] = [s for s in server._sessions if s.device]  # noqa: SLF001
    return session._observed  # noqa: SLF001


async def test_a_tv_that_is_off_is_not_read_again(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    monkeypatch.setattr(cloud, "REFRESH_INTERVAL", 0.02)
    monkeypatch.setitem(BODIES, cloud.SWITCH, {"value": False})
    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    await _until(lambda: device.state.power is False and AUDIO in tv.observed)
    await asyncio.sleep(0.2)
    reads = tv.observed.count(AUDIO)
    await asyncio.sleep(0.2)
    assert tv.observed.count(AUDIO) == reads
    device._update(cloud.SWITCH, {"value": True})  # noqa: SLF001
    await _until(lambda: tv.observed.count(AUDIO) > reads)
    await tv.close()


async def test_release_and_pending_requests(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    tv.reply_to_posts = False
    pending = asyncio.create_task(device.post(AUDIO, {"mute": True}))
    await _until(lambda: tv.commands)
    tv.send(Message(0xE4, b""))  # Release: the cloud closes the connection
    with pytest.raises(OcfNotConnectedError):
        await pending
    await asyncio.wait_for(tv.closed.wait(), 5)


async def test_connection_cap_and_allow_checks(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server, _, _ = ocf_cloud
    assert server.port
    with pytest.raises(ValueError, match="access token"):
        server.allow("other", "")
    # Another TV with the same token cannot take over a bound one.
    server.devices["entry"].device_id = DEVICE_ID
    assert server.match("ffffffff-0000-0000-0000-000000000000", TOKEN) is None
    assert server.match("", TOKEN) is None
    other = server.allow("other", "second-token")
    assert server.match(DEVICE_ID, "second-token") is None  # id bound elsewhere
    assert other.device_id is None
    monkeypatch.setattr(cloud, "MAX_CONNECTIONS", 0)
    tv = FakeTV(server.port)
    await tv.connect()
    await asyncio.wait_for(tv.closed.wait(), 5)


async def test_silent_connection_is_closed(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server, _, _ = ocf_cloud
    assert server.port
    monkeypatch.setattr(cloud, "AUTH_DEADLINE", 0.05)
    monkeypatch.setattr(cloud, "IDLE_PING", 0.02)
    tv = FakeTV(server.port)
    await tv.connect()
    await asyncio.wait_for(tv.closed.wait(), 5)


async def test_garbage_frame_drops_the_connection(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, _, _ = ocf_cloud
    assert server.port
    tv = FakeTV(server.port)
    await tv.connect()
    tv.writer.write(b"\x0f\x01")  # token length 15
    await asyncio.wait_for(tv.closed.wait(), 5)


def test_sensor_resources() -> None:
    from aiosamstream.ocf import state as s  # noqa: PLC0415

    log = {
        "ap_rssi": -66,
        "ap_freq": 5180,
        "ap_protocol": "802.11ac",
        "ap_disconnect_count": 0,
    }
    state = OcfTvState()
    for href, body in {
        s.CONNECTION_INFO: {"x.com.samsung.devicelog.connectioninfo": json.dumps(log)},
        s.LIGHT_SENSOR: {"brightness.level": 1, "brightness.lux": 12},
        s.SOUND_DETECTION: {
            "x.com.samsung.vd.soundDetected": "dogBarking",
            "x.com.samsung.vd.supportedSoundTypes": ["noSound", "dogBarking"],
        },
        s.CAMERA: {"disableReason": "cameraDisconnect"},
        s.ENERGY: {"energySavingOperation": False},
        s.BATTERY: {"rt": ["x"], "x.com.samsung.tv.batteryLevel": 80},
    }.items():
        state = apply(state, href, body)
    assert (state.wifi_dbm, state.wifi_frequency) == (-66, 5180)
    assert state.wifi_protocol == "802.11ac"
    assert state.wifi_disconnects == 0
    assert (state.illuminance, state.brightness_level) == (12.0, 1)
    assert state.sound_detected == "dogBarking"
    assert state.sound_types == ("noSound", "dogBarking")
    assert state.camera_connected is False
    assert state.energy_saving is False
    assert state.remote_battery == 80
    # Malformed bodies change nothing they do not own.
    assert (
        apply(state, s.CONNECTION_INFO, {"x.com.samsung.devicelog.connectioninfo": "{"})
        == state
    )
    assert apply(state, s.BATTERY, {"level": 300}) == state
    assert apply(state, s.CAMERA, {}).camera_connected is None


def test_links_flattens_both_res_shapes() -> None:
    from aiosamstream.ocf.cloud import _links  # noqa: PLC0415

    bare = [{"href": "/sec/tv/audio", "rt": ["x.com.samsung.tv.audio"]}, "junk"]
    baseline = [{"di": "x", "links": [{"href": "/a"}, {"href": "/b"}, 3]}]
    assert [link["href"] for link in _links(bare)] == ["/sec/tv/audio"]
    assert [link["href"] for link in _links(baseline)] == ["/a", "/b"]
    assert _links(None) == []


def _reading_device(
    answers: dict[str, Any], *, drops_at: str | None = None
) -> tuple[CloudDevice, list[str]]:
    """A device whose requests answer from `answers`; `drops_at` ends the session."""
    device = CloudDevice("token", lambda _d: None)
    device._session = object()  # type: ignore[assignment]  # noqa: SLF001
    asked: list[str] = []

    async def request(_code: int, href: str, **_kw: Any) -> tuple[int, Any]:
        asked.append(href)
        if href == drops_at:
            device._session = None  # noqa: SLF001
            msg = "192.168.1.22"
            raise OcfNotConnectedError(msg)
        if href in answers:
            return CONTENT, answers[href]
        return 0x80, None  # 4.00

    device.request = request  # type: ignore[method-assign]
    return device, asked


async def test_read_all_known_resources_then_the_index() -> None:
    from aiosamstream.ocf.cloud import KNOWN_HREFS  # noqa: PLC0415

    device, asked = _reading_device(
        {
            "/capability/motion/vs/0": {"motion": "inactive"},
            "/oic/res": [{"href": "/extra"}, {"href": "/oic/sec/cred"}],
            "/extra": {"x": 1},
        }
    )
    result = await device.read_all()
    # The provisioning log first: the Easy Setup reads would push its entries out.
    assert KNOWN_HREFS[0] == PROVISIONING
    assert asked[: len(KNOWN_HREFS)] == list(KNOWN_HREFS)
    assert asked[len(KNOWN_HREFS) :] == ["/oic/res", "/extra"]  # never /oic/sec/
    assert result["index"] == "ok"
    assert result["only_in_index"] == ["/extra"]
    assert result["resources"]["/capability/motion/vs/0"] == {"motion": "inactive"}
    assert result["resources"]["/oic/d"] == {"error": "4.00"}


async def test_read_all_waits_for_the_tv_to_dial_back() -> None:
    device, asked = _reading_device(
        {"/capability/motion/vs/0": {"motion": "active"}, "/oic/d": {"n": "TV"}},
        drops_at=PROVISIONING,
    )
    session = device._session  # noqa: SLF001

    async def back_after_a_moment(_wait: float) -> bool:
        device._session = session  # noqa: SLF001
        return True

    device.wait_connected = back_after_a_moment  # type: ignore[method-assign]
    result = await device.read_all()
    # Cut short once, read again after the TV came back, then the rest.
    assert asked[:2] == [PROVISIONING, PROVISIONING]
    assert result["dropped_after"] == [PROVISIONING, PROVISIONING]
    assert result["resources"]["/capability/motion/vs/0"] == {"motion": "active"}


async def test_read_all_stops_when_the_tv_stays_away() -> None:
    device, asked = _reading_device({}, drops_at=PROVISIONING)
    result = await device.read_all(reconnect_wait=0.01)
    assert asked == [PROVISIONING]
    assert result["index"] == "not read: the TV went away"
    assert result["resources"][PROVISIONING] == {"error": "192.168.1.22"}


def test_motion_from_any_motion_key() -> None:
    from aiosamstream.ocf import state as s  # noqa: PLC0415

    state = OcfTvState()
    assert apply(state, s.MOTION, {"rt": ["x"], "if": ["y"]}) == state  # Frame, idle
    assert apply(state, s.MOTION, {"motion": "active"}).motion is True
    assert (
        apply(state, s.MOTION, {"x.com.samsung.vd.motion": "inactive"}).motion is False
    )
    assert apply(state, s.MOTION, {"motionDetected": True}).motion is True
    sensors = {
        "x.com.samsung.vd.sensorType": [
            {"name": "Light", "enabled": False},
            {"name": "SoundRecognition", "enabled": True},
            {"name": "CameraMotion", "enabled": True},
        ]
    }
    after = apply(state, s.SENSOR_STATES, sensors)
    assert after.motion_sensor_enabled is True
    assert after.light_sensor_enabled is False
    assert after.sound_sensor_enabled is True


def test_art_mode_orientation_and_accessibility() -> None:
    from aiosamstream.ocf import state as s  # noqa: PLC0415

    state = OcfTvState()
    assert state.art_mode is None
    art = {"x.com.samsung.tv.input": "webapp", "x.com.samsung.tv.subtitle": "art"}
    assert apply(state, CONTENT_INFO, art).art_mode is True
    hub = {**art, "x.com.samsung.tv.subtitle": "com.samsung.tv.csfs"}
    assert apply(state, CONTENT_INFO, hub).art_mode is False
    assert (
        apply(state, s.ORIENTATION, {"orientation": 1, "status": -1}).orientation == 1
    )
    menu = {
        "x.com.samsung.tv.accessibility": [
            {"menuid": "grayscale", "value": "1"},
            {"menuid": "highcontrast", "value": "0"},
            "junk",
        ]
    }
    read = apply(state, s.SHOW_MENU, menu)
    assert read.accessibility_on("grayscale") is True
    assert read.accessibility_on("highcontrast") is False
    assert read.accessibility_on("voiceguide_on") is None


# --- #12 and #37: quiet, sign-out, sleeping TVs, how a connection ended -------------


async def test_a_quiet_tv_is_sent_no_reads_until_resumed(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    monkeypatch.setattr(cloud, "READ_INTERVAL", 0.2)
    device.quiet = True
    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    await _until(lambda: device.connected)
    await asyncio.sleep(0.6)  # the registration would be due
    assert tv.observed == []  # not one of the 19 OBSERVE reads
    # Awake again: the reads are registered on the live connection, once.
    device.resume()
    device.resume()
    await _until(lambda: set(tv.observed) == set(cloud.STATE_RESOURCES))
    assert len(tv.observed) == len(cloud.STATE_RESOURCES)
    await tv.close()


async def test_a_tv_that_reported_off_is_read_once_it_is_awake(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    monkeypatch.setattr(cloud, "READ_INTERVAL", 0.2)
    # Stale from the last connection: nothing would ever correct it.
    device.state = apply(device.state, "/sec/tv/switch/binary", {"value": False})
    assert device.state.power is False
    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    await asyncio.sleep(0.6)
    assert tv.observed == []
    device.resume()  # the poll saw it on
    await _until(lambda: device.state.power is True)
    assert set(tv.observed) == set(cloud.STATE_RESOURCES)
    await tv.close()


async def test_signing_out_detaches_the_session(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    await _until(lambda: device.connected)
    reply = await tv.call(
        "/oic/account/session",
        {"di": DEVICE_ID, "accesstoken": TOKEN, "login": False},
    )
    assert (reply.code, cbor.loads(reply.payload)) == (CHANGED, {})
    assert not device.connected
    assert "signed out" in [entry["event"] for entry in device.journal]
    await tv.close()
    await _until(lambda: device.journal[-1]["event"] == "ended after sign-out")
    # No reads were started for it, and the end is still recorded.
    assert "ended: the TV closed the connection" in device.journal[-1]["detail"]


async def test_a_newer_connection_replaces_the_old_one_and_says_so(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    first = FakeTV(server.port)
    await first.connect()
    await first.sign_in()
    second = FakeTV(server.port)
    await second.connect()
    await second.sign_in()
    await asyncio.wait_for(first.closed.wait(), 5)
    replaced = [e for e in device.journal if e["event"] == "replaced"]
    assert len(replaced) == 1
    assert "ended: replaced by a newer connection" in replaced[0]["detail"]
    await second.close()


@pytest.mark.parametrize(
    ("code", "reason"),
    [(RELEASE, "7.04 Release: bye now"), (ABORT, "7.05 Abort: bye now")],
)
async def test_the_journal_says_how_the_tv_ended_the_connection(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
    code: int,
    reason: str,
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    # A signalling payload is text, not CBOR; the option is a hold-off.
    tv.send(Message(code, b"", ((4, b"\x05"),), b"bye now"))
    await asyncio.wait_for(tv.closed.wait(), 5)
    await _until(lambda: not device.connected)
    detail = device.journal[-1]["detail"]
    assert f"ended: the TV sent {reason}" in detail
    assert "options: 4=" in detail
    await tv.close()


async def test_pause_keeps_the_tvs_and_resume_listens_again(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    port = server.port
    tv = FakeTV(port)
    await tv.connect()
    await tv.sign_in()
    await _until(lambda: device.connected)
    await server.pause()
    assert server.paused
    assert server.port is None
    await asyncio.wait_for(tv.closed.wait(), 5)
    assert server.devices == {"entry": device}  # the TV is still allowed
    # The session's end line is written a moment after the TV sees the close.
    await _until(
        lambda: any(
            "local control paused" in str(entry.get("detail"))
            for entry in device.journal
        )
    )
    with pytest.raises(OSError):  # noqa: PT011 - a closed port, whatever the OS says
        await asyncio.open_connection("127.0.0.1", port)
    await server.resume()
    assert not server.paused
    assert server.port == port
    again = FakeTV(port)
    await again.connect()
    await again.sign_in()
    await _until(lambda: device.connected)
    await again.close()


async def test_a_sleeping_tvs_sign_in_is_closed_without_a_reply(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    device.asleep = device.quiet = True
    tv = FakeTV(server.port)
    await tv.connect()
    # The sign-up is answered (it is not a sign-in); the sign-in gets nothing.
    reply = await tv.call(
        "/oic/account", {"di": DEVICE_ID, "accesstoken": TOKEN, "uid": "u"}
    )
    assert reply.code == CHANGED
    tv.send(
        Message(
            POST,
            b"\x08",
            tuple(path_options("/oic/account/session")),
            cbor.dumps({"di": DEVICE_ID, "accesstoken": TOKEN, "login": True}),
        )
    )
    await asyncio.wait_for(tv.closed.wait(), 5)
    assert tv.inbox.empty()  # no 2.04, and never 4.01
    assert not device.connected
    assert device.journal[-1]["event"] == "sign-in ignored"
    # Awake again, it signs in as usual.
    device.resume()
    again = FakeTV(server.port)
    await again.connect()
    await again.sign_in()
    await _until(lambda: device.connected)
    await again.close()


async def test_every_journal_line_reaches_the_callers_hook(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    seen: list[tuple[str, str | None]] = []
    device.on_note = lambda event, detail: seen.append((event, detail))
    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    await _until(lambda: device.connected)
    await tv.close()
    await _until(lambda: not device.connected)
    assert seen[0][0] == "connected"
    assert seen[-1][0] == "disconnected"


async def test_reconnect_keeps_values_until_a_fresh_report(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    first = FakeTV(server.port)
    await first.connect()
    await first.sign_in()
    await _until(lambda: device.state.content_input == "webapp" and device.state.power)
    assert device.media_current
    await first.close()
    await _until(lambda: not device.connected)
    assert not device.media_current

    device.quiet = True
    second = FakeTV(server.port)
    await second.connect()
    await second.sign_in()
    assert device.connected
    # No entity blinks: the old values stay, marked as not yet confirmed.
    assert device.last_seen is not None
    assert device.state.content_input == "webapp"
    assert not device.media_current
    device.resume()
    await _until(lambda: device.media_current)
    await second.close()


async def test_input_command_refreshes_media_without_waiting_for_keeper(
    ocf_cloud: tuple[OcfCloud, CloudDevice, list[CloudDevice]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    server, device, _ = ocf_cloud
    assert server.port
    monkeypatch.setattr(cloud, "MEDIA_SETTLE_SECONDS", 0.05)
    tv = FakeTV(server.port)
    await tv.connect()
    await tv.sign_in()
    await _until(lambda: device.state.power is True)
    await _until(lambda: CHANNEL in tv.observed)
    before = {
        href: tv.observed.count(href) for href in (INPUT_SOURCE, CONTENT_INFO, CHANNEL)
    }
    # The raw POST path is also used by Home Assistant's local_control_request.
    await device.request(POST, INPUT_SOURCE, {f"{TV}currentMode": "HDMI1"})
    await _until(
        lambda: all(
            tv.observed.count(href) >= count + 2 for href, count in before.items()
        )
    )
    await tv.close()
