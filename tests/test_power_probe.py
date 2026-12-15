"""TEMPORARY power test for issue #32: the pure parts, then one guided run."""

import asyncio
import json
import socket
import struct
from collections.abc import Generator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import yaml
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.samstream import power_probe as pp
from custom_components.samstream.const import DOMAIN

COMPONENT = Path(pp.__file__).parent
ENTITY = "media_player.65_neo_qled_8k"


# ---------------------------------------------------------------- pure parts


def test_connect_errors_are_told_apart() -> None:
    assert pp.classify_connect_error(TimeoutError()) == "timeout"
    assert pp.classify_connect_error(ConnectionRefusedError()) == "refused"
    assert pp.classify_connect_error(ConnectionResetError()) == "reset"
    assert pp.classify_connect_error(socket.gaierror(-2, "x")) == "dns_error"
    assert pp.classify_connect_error(OSError(113, "no route")) == "unreachable"
    assert pp.classify_connect_error(ValueError()) == "error"
    wrapped = RuntimeError("outer")
    wrapped.__cause__ = ConnectionRefusedError()
    assert pp.classify_connect_error(wrapped) == "refused"


def _sample(  # noqa: PLR0913
    t: float,
    *,
    rest: bool = True,
    power: str | None = "on",
    port: bool = True,
    coord: bool | None = True,
    ocf: bool | None = None,
) -> pp.Sample:
    return {
        "t": t,
        "rest": {"ok": rest, "power_state": power if rest else None},
        "tcp": {
            "8002": {"r": "open" if port else "timeout"},
            "9197": {"r": "open" if port else "timeout"},
        },
        "coord": {"is_on": coord},
        "ocf": None if ocf is None else {"power": ocf},
    }


def test_change_is_found_only_when_it_lasts() -> None:
    base = pp.signature(_sample(0))
    sigs = [
        (0.0, base),
        (1.0, pp.signature(_sample(1, rest=False))),  # one flaky sample
        (2.0, base),
        (3.0, pp.signature(_sample(3, power="standby"))),
        (4.0, pp.signature(_sample(4, power="standby"))),
    ]
    assert pp.find_change(sigs, base, 0.0) == 3.0
    assert pp.find_change(sigs, base, 0.0, consecutive=1) == 1.0
    assert pp.find_change(sigs[:4], base, 0.0) is None
    assert pp.find_change(sigs, base, 3.5) is None  # only one sample after 3.5
    assert pp.looks_on(base)
    assert not pp.looks_on(pp.signature(_sample(0, power="standby")))
    assert not pp.looks_on(pp.signature(_sample(0, rest=False)))
    # A TV that sends no PowerState and answers counts as on.
    assert pp.looks_on(pp.signature(_sample(0, power=None)))


def test_verdict_says_when_each_channel_stopped_and_flapped() -> None:
    samples = [_sample(float(t)) for t in range(10)]
    # Off press at t=10: the port closes first, REST 3 s later, then REST flaps.
    for t in range(10, 40):
        port = t < 11
        rest = t < 13 or t in (20, 21, 30)
        samples.append(_sample(float(t), rest=rest, port=port, coord=t < 15 or t == 25))
    marks = {
        "on_prompt": 0.0,
        "off_prompt": 9.0,
        "off_ref": 10.0,
        "off_ref_source": "detected",
        "series_end": 39.0,
    }
    flips = [
        {"t": 0.0, "is_on": True},
        {"t": 15.0, "is_on": False},
        {"t": 25.0, "is_on": True},
        {"t": 26.0, "is_on": False},
    ]
    verdict = pp.analyse(samples, marks, flips)
    off = verdict["after_off"]
    assert off["tcp_8002"]["first_down_after_s"] == 1.0
    assert off["rest_answers"]["first_down_after_s"] == 3.0
    assert off["rest_answers"]["first_up_after_s"] == 10.0
    assert off["rest_answers"]["change_count"] == 5
    assert off["rest_answers"]["at_end"] is False
    assert off["samstream_says_on"]["first_down_after_s"] == 5.0
    assert off["dns"]["at_start"] is None  # no data for a channel: no claim
    assert verdict["samstream"]["first_off_after_s"] == 5.0
    assert verdict["samstream"]["back_on_count"] == 1
    text = "\n".join(verdict["summary"])
    assert "rest_answers went down 3.0 s" in text
    assert "turned off 5.0 s after" in text


def test_verdict_without_an_off_step_still_works() -> None:
    verdict = pp.analyse([_sample(0.0)], {"on_prompt": 0.0}, [])
    assert verdict["summary"][-1] == "The off step was never reached."


def test_redaction_hides_secrets_and_keeps_what_helps() -> None:
    redactor = pp.Redactor("tv.example.com", salt="s")
    data = {
        "token": "abc",
        "ocf_owner_psk": "psk",
        "ap_ssid": "MyWifi",
        "TokenAuthSupport": "true",
        "has_token": True,
        "wifiMac": "AA:BB:CC:11:22:33",
        "id": "uuid:0bd6ef7e-6af1-4d55-9d94-0123456789ab",
        "serialNumber": "S123456",
        "addr": "8.8.8.8 and 192.168.1.20",
        "firmwareVersion": "1.2.3.4",
        "host": "tv.example.com",
        "error": "cannot reach tv.example.com:8001",
        "long": "A" * 50,
        "n": 5,
        "list": [{"usn": "uuid:0bd6ef7e-6af1-4d55-9d94-0123456789ab::upnp"}],
    }
    out = redactor.data(data)
    assert out["token"] == "<redacted>"
    assert out["ocf_owner_psk"] == "<redacted>"
    assert out["ap_ssid"] == "<redacted>"
    assert out["TokenAuthSupport"] == "true"
    assert out["has_token"] is True
    assert out["wifiMac"] == "AA:BB:CC:xx:xx:xx"
    assert out["id"].startswith("uuid:uuid-")
    assert "0bd6ef7e" not in json.dumps(out)
    assert out["serialNumber"].startswith("h:")
    assert out["addr"] == "<public-ip> and 192.168.1.20"
    assert out["firmwareVersion"] == "1.2.3.4"
    assert out["host"].endswith(".example.com")
    assert not out["host"].startswith("tv.")
    assert out["error"] == f"cannot reach {out['host']}:8001"
    assert out["long"] == "<long-value>"
    assert out["n"] == 5
    assert redactor.data(data) == out  # stable
    assert redactor.host("192.168.1.11") == "192.168.1.11"
    assert redactor.host("1.1.1.1") == "<public-ip>"


def test_a_short_host_name_does_not_mangle_other_text() -> None:
    redactor = pp.Redactor("samsung", salt="s")
    assert redactor.string("urn:samsung.com:device") == "urn:samsung.com:device"


def test_parse_arp() -> None:
    table = (
        "IP address       HW type     Flags       HW address            Mask     Device\n"  # noqa: E501
        "192.168.1.11     0x1         0x2         aa:bb:cc:11:22:33     *        eth0\n"
        "192.168.1.12     0x1         0x0         00:00:00:00:00:00     *        eth0\n"
    )
    found = pp.parse_arp(table, "192.168.1.11")
    assert found["complete"] is True
    assert found["device"] == "eth0"
    assert pp.parse_arp(table, "192.168.1.12")["complete"] is False
    assert pp.parse_arp(table, "192.168.1.99") == {"present": False, "complete": False}


def test_parse_ssdp_and_upnp_description() -> None:
    reply = (
        b"HTTP/1.1 200 OK\r\nST: upnp:rootdevice\r\nUSN: uuid:abc::upnp:rootdevice\r\n"
        b"LOCATION: http://192.168.1.11:9197/dmr\r\nCACHE-CONTROL: max-age=1800\r\n"
        b"X-Other: 1\r\n\r\n"
    )
    parsed = pp.parse_ssdp(reply)
    assert parsed["st"] == "upnp:rootdevice"
    assert parsed["location"] == "http://192.168.1.11:9197/dmr"
    assert "x-other" not in parsed
    xml = (
        "<root><device><friendlyName>TV</friendlyName><modelName>QN800C</modelName>"
        "<serviceList><service><serviceType>urn:a:1</serviceType></service>"
        "</serviceList></device></root>"
    )
    description = pp.parse_upnp_description(xml)
    assert description["modelName"] == "QN800C"
    assert description["services"] == ["urn:a:1"]


def test_mdns_query_and_reply_parsing() -> None:
    query = pp.build_mdns_query()
    assert query[:12] == struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0)
    assert query.endswith(struct.pack(">HH", 12, 0x8001))
    name = b"\x09_services\x07_dns-sd\x04_udp\x05local\x00"
    target = b"\x08_airplay\x04_tcp\xc0\x1e"  # then a pointer to "_udp.local"
    reply = (
        struct.pack(">HHHHHH", 0, 0x8400, 0, 1, 0, 0)
        + name
        + struct.pack(">HHIH", 12, 1, 120, len(target))
        + target
    )
    parsed = pp.parse_dns_reply(reply)
    assert parsed["records"] == 1
    assert "_airplay._tcp._udp.local" in parsed["names"]
    assert pp.parse_dns_reply(b"\x00\x01")["truncated"] is True


def test_changed_fields_and_flatten() -> None:
    old = pp.flatten({"device": {"PowerState": "on", "name": "TV"}})
    new = pp.flatten({"device": {"PowerState": "standby", "name": "TV"}})
    assert pp.changed_fields(old, new) == {"device.PowerState": '"standby"'}
    assert pp.changed_fields(old, {}) == {
        "device.PowerState": None,
        "device.name": None,
    }


def test_ping_result_says_when_ping_is_not_allowed() -> None:
    ok = pp.ping_result(0, "64 bytes from 1.2.3.4: icmp_seq=1 ttl=64 time=3.2 ms", 40)
    assert ok["ok"] is True
    assert ok["ms"] == 3.2
    down = pp.ping_result(1, "1 packets transmitted, 0 received", 2000)
    assert down["ok"] is False
    assert "first_line" in down
    blocked = pp.ping_result(2, "ping: socket: Operation not permitted", 5)
    assert blocked.get("unavailable") is True


def test_a_channel_that_never_answered_is_not_called_down() -> None:
    samples = [_sample(float(t)) for t in range(30)]  # ping and ssdp never present
    marks = {
        "on_prompt": 0.0,
        "off_prompt": 9.0,
        "off_ref": 10.0,
        "off_ref_source": "detected",
        "series_end": 29.0,
    }
    for sample in samples:
        sample["ping"] = {"ok": False}
    summary = pp.analyse(samples, marks, [])["summary"]
    ping = [line for line in summary if line.startswith("OFF: ping")]
    assert ping
    assert "no answer at any time" in ping[0]
    assert "already down" not in ping[0]


def test_power_state_report_notes_a_missing_key() -> None:
    samples = [
        {"t": 1.0, "rest": {"ok": True, "power_key": False, "power_state": None}},
        {"t": 5.0, "rest": {"ok": True, "power_key": True, "power_state": "on"}},
        {"t": 20.0, "rest": {"ok": True, "power_key": False, "power_state": None}},
    ]
    report = pp.power_state_report(samples, {"on_prompt": 0.0, "off_prompt": 10.0})
    assert report["phases"]["before_on"]["rest_answers"] == 0
    assert report["phases"]["after_on"]["power_state_values"] == {
        "<absent>": 1,
        "on": 1,
    }
    assert report["phases"]["after_off"]["power_state_values"] == {"<absent>": 1}


def test_capture_name_and_entry_hash() -> None:
    from datetime import UTC, datetime  # noqa: PLC0415

    name = pp.capture_name(datetime(2026, 12, 15, 8, 30, 5, tzinfo=UTC))
    assert name == "samstream_power_probe_20261215T083005Z.json"
    assert pp.entry_hash("abc") == pp.entry_hash("abc") != pp.entry_hash("abd")


def test_action_is_described_everywhere() -> None:
    services = yaml.safe_load((COMPONENT / "services.yaml").read_text("utf-8"))
    assert "power_probe" in services
    icons = json.loads((COMPONENT / "icons.json").read_text("utf-8"))
    assert "power_probe" in icons["services"]
    for name in ("strings.json", "translations/en.json", "translations/ar.json"):
        texts = json.loads((COMPONENT / name).read_text("utf-8"))
        assert {"name", "description"} <= set(texts["services"]["power_probe"]), name


# ----------------------------------------------------------------- a full run


class FakeTv:
    """What the probes see: the TV is on or off, and that is all."""

    def __init__(self) -> None:
        self.on = False
        # The reported fault: the page answers and says nothing of power.
        self.stuck_answering = False
        self.upnp_open = False

    async def rest(self, *, keep_body: bool = False) -> Any:
        if not (self.on or self.stuck_answering):
            return {"ok": False, "error": "x", "kind": "timeout", "ms": 3}, None
        if self.stuck_answering:
            body: dict[str, Any] = {"device": {"name": "TV"}}
            out: dict[str, Any] = {"ok": True, "http": 200, "power_key": False}
            out["power_state"] = None
        else:
            body = {"device": {"PowerState": "on", "name": "TV"}}
            out = {"ok": True, "http": 200, "power_key": True, "power_state": "on"}
        if keep_body:
            out["body"] = body
        return out, body

    async def tcp(self, _host: str, port: int, *_args: Any) -> dict[str, Any]:
        stuck_open = port == 8002 or self.upnp_open
        is_open = stuck_open if self.stuck_answering else self.on
        return {"r": "open" if is_open else "timeout", "ms": 1}


FAST = pp.Timing(
    tick_fast=0.02,
    tick_slow=0.05,
    tick_wait_on=0.03,
    fast_after=0.3,
    on_wait=5.0,
    on_wait_already_on=0.2,
    on_settle=0.05,
    off_detect_cap=2.0,
    off_series=1.0,
    off_cap=4.0,
    off_snapshot_after=0.1,
    ws_checkpoints=(0.2, 0.5),
    ping_every=0.1,
    ssdp_every=0.1,
    overall=20.0,
    poll=0.01,
)


@pytest.fixture
def tv_probes(
    hass: HomeAssistant, tmp_path: Path
) -> Generator[tuple[FakeTv, MagicMock, MagicMock]]:
    """Replace every probe that would touch the network; return notification mock."""
    fake = FakeTv()
    notices = MagicMock()
    ws_tv = MagicMock()
    ws_tv.token = "token"
    ws_tv.pair = AsyncMock(return_value="token")
    ws_tv.close = AsyncMock()
    description = AsyncMock(return_value={"ok": True, "modelName": "X"})
    with (
        patch.object(pp.ProbeRun, "_probe_rest", fake.rest),
        patch.object(pp, "probe_tcp", fake.tcp),
        patch.object(pp, "probe_ping", AsyncMock(return_value={"ok": False})),
        patch.object(pp, "probe_ssdp", AsyncMock(return_value={"replies": 0})),
        patch.object(pp, "probe_mdns", AsyncMock(return_value={"replies": 0})),
        patch.object(pp, "SamsungTV", return_value=ws_tv),
        patch.object(pp.ProbeRun, "_upnp_description", description),
        patch.object(pp.ProbeRun, "_upnp_state", AsyncMock(return_value={"volume": 1})),
        patch.object(pp, "ARP_FILE", tmp_path / "no-arp"),
        patch.object(pp.persistent_notification, "async_create", notices),
        patch.object(pp, "async_post_native", AsyncMock(return_value=True)),
        patch.object(pp, "async_playback", AsyncMock(return_value=None)),
        patch.object(pp, "async_notifier_alive", AsyncMock(return_value=False)),
    ):
        hass.config.config_dir = str(tmp_path)
        yield fake, notices, ws_tv


async def _wait_for(check: Any, seconds: float = 10.0) -> None:
    async with asyncio.timeout(seconds):
        while not check():  # noqa: ASYNC110
            await asyncio.sleep(0.01)


async def test_a_guided_run_writes_one_redacted_file(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    tv_probes: tuple[FakeTv, MagicMock, MagicMock],
    tmp_path: Path,
) -> None:
    fake, notices, _ws_tv = tv_probes
    before = dict(setup_entry.data)
    run = pp.ProbeRun(hass, setup_entry, FAST)
    run.start()

    # The user turns the TV on after the first message, and off after the second.
    await _wait_for(lambda: "on_prompt" in run.marks)
    await asyncio.sleep(0.15)
    fake.on = True
    await _wait_for(lambda: "off_prompt" in run.marks)
    await asyncio.sleep(0.2)
    fake.on = False
    assert run._task is not None  # noqa: SLF001
    await asyncio.wait_for(run._task, 20)  # noqa: SLF001

    assert run.status == "finished"
    assert run.marks["baseline_already_on"] is False
    assert run.marks["on_detected_by"] == "the probes saw it"
    assert run.marks["off_ref_source"] == "detected"
    files = list(tmp_path.glob("samstream_power_probe_*.json"))  # noqa: ASYNC240
    assert files == [run.path]
    capture = json.loads(run.path.read_text("utf-8"))
    assert capture["status"] == "finished"
    assert capture["entry"] == pp.entry_hash(setup_entry.entry_id)
    assert set(capture["snapshots"]) == {"now", "on", "off10", "off_end"}
    assert capture["snapshots"]["on"]["looks_on"] is True
    assert capture["snapshots"]["on"]["websocket"]["result"] == "ms.channel.connect"
    assert capture["snapshots"]["off10"]["looks_on"] is False
    assert capture["snapshots"]["off10"]["upnp_state"]["skipped"]
    assert capture["snapshots"]["off10"]["wake_on_lan"]["sent"] is False
    assert len(capture["websocket_checks"]) >= 1
    verdict = capture["verdict"]
    assert verdict["after_off"]["tcp_8002"]["first_down_after_s"] is not None
    assert verdict["after_on"]["tcp_8002"]["first_up_after_s"] is not None
    assert len(capture["samples"]) > 20
    text = run.path.read_text("utf-8")
    for secret in (setup_entry.data["mac"], "aa:bb:cc:00:11:22"):
        assert secret not in text
    assert run.capture is not None
    assert run.capture["status"] == "finished"

    # Only reads: no key, no Wake-on-LAN, no power command, nothing stored.
    mock_tv.send_keys.assert_not_called()
    mock_tv.power_on.assert_not_called()
    mock_tv.power_off.assert_not_called()
    mock_tv.wake_on_lan.assert_not_called()
    assert dict(setup_entry.data) == before

    messages = [call.args[1] for call in notices.call_args_list]
    assert any("Step 1 of 2" in m for m in messages)
    assert any("Step 2 of 2" in m for m in messages)
    assert str(run.path) in messages[-1]
    assert "Download" in messages[-1]


async def test_a_tv_that_looks_on_and_never_changes_still_finishes(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    tv_probes: tuple[FakeTv, MagicMock, MagicMock],
    tmp_path: Path,
) -> None:
    """The reported fault: nothing the TV exposes changes when it is switched off."""
    fake, _, _ = tv_probes
    fake.on = True
    quick = pp.Timing(**{**FAST.__dict__, "off_detect_cap": 0.4, "off_series": 0.5})
    run = pp.ProbeRun(hass, setup_entry, quick)
    run.start()
    assert run._task is not None  # noqa: SLF001
    await asyncio.wait_for(run._task, 20)  # noqa: SLF001
    assert run.status == "finished"
    assert run.marks["baseline_already_on"] is True
    assert run.marks["off_ref_source"] == "fallback"
    capture = json.loads(run.path.read_text("utf-8"))
    assert any("never went down" in line for line in capture["verdict"]["summary"])


async def test_a_tv_that_answers_while_off_is_still_followed_to_its_real_on(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    tv_probes: tuple[FakeTv, MagicMock, MagicMock],
    tmp_path: Path,
) -> None:
    """Issue #32: the page answers with no PowerState even with the screen off."""
    fake, _, _ = tv_probes
    fake.stuck_answering = True
    patient = pp.Timing(**{**FAST.__dict__, "on_wait_already_on": 3.0})
    run = pp.ProbeRun(hass, setup_entry, patient)
    run.start()
    await _wait_for(lambda: "on_prompt" in run.marks)
    await asyncio.sleep(0.2)
    fake.upnp_open = True  # the only thing that changes when the TV is switched on
    await _wait_for(lambda: "off_prompt" in run.marks)
    assert run.marks["baseline_already_on"] is True
    assert run.marks["on_detected_by"] == "the probes saw it"
    assert run.marks["off_prompt"] > run.marks["on_prompt"] + 0.2
    assert run._task is not None  # noqa: SLF001
    await asyncio.wait_for(run._task, 20)  # noqa: SLF001
    capture = json.loads(run.path.read_text("utf-8"))
    lines = capture["verdict"]["summary"]
    assert any("PowerState" in line and "<absent>" in line for line in lines)
    assert lines[0].startswith("PowerState")


async def test_probe_failures_never_stop_the_run(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    tv_probes: tuple[FakeTv, MagicMock, MagicMock],
    tmp_path: Path,
) -> None:
    fake, _, ws_tv = tv_probes
    fake.on = True
    ws_tv.pair = AsyncMock(side_effect=RuntimeError("boom"))
    with (
        patch.object(pp, "probe_ssdp", AsyncMock(side_effect=OSError("down"))),
        patch.object(pp, "async_post_native", AsyncMock(side_effect=OSError("x"))),
    ):
        run = pp.ProbeRun(
            hass,
            setup_entry,
            pp.Timing(**{**FAST.__dict__, "off_detect_cap": 0.2, "off_series": 0.3}),
        )
        run.start()
        assert run._task is not None  # noqa: SLF001
        await asyncio.wait_for(run._task, 20)  # noqa: SLF001
    assert run.status == "finished"
    capture = json.loads(run.path.read_text("utf-8"))
    assert "error" in capture["snapshots"]["now"]["websocket"]
    assert "error" in capture["snapshots"]["now"]["ssdp"]


async def test_running_the_action_again_stops_the_first_run(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    tv_probes: tuple[FakeTv, MagicMock, MagicMock],
    tmp_path: Path,
) -> None:
    _fake, notices, _ws = tv_probes
    first = await hass.services.async_call(
        DOMAIN,
        "power_probe",
        {"entity_id": ENTITY},
        blocking=True,
        return_response=True,
    )
    assert first[ENTITY]["status"] == "started"
    assert first[ENTITY]["stopped_an_earlier_run"] is False
    run1 = hass.data[pp.DATA_RUNS][setup_entry.entry_id]
    await _wait_for(lambda: "on_prompt" in run1.marks)
    await asyncio.sleep(0.05)
    second = await hass.services.async_call(
        DOMAIN,
        "power_probe",
        {"entity_id": ENTITY},
        blocking=True,
        return_response=True,
    )
    assert second[ENTITY]["stopped_an_earlier_run"] is True
    assert run1.status == "stopped: cancelled"
    assert json.loads(run1.path.read_text("utf-8"))["status"] == "stopped: cancelled"
    run2 = hass.data[pp.DATA_RUNS][setup_entry.entry_id]
    assert run2 is not run1
    await _wait_for(lambda: "on_prompt" in run2.marks)
    # The stopped run's own notice must not replace the new run's first step.
    assert "Step 1 of 2" in notices.call_args.args[1]
    await run2.async_cancel()
    assert run2.status == "stopped: cancelled"


async def test_the_capture_is_attached_to_diagnostics(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    setup_entry: MockConfigEntry,
    mock_tv: MagicMock,
    tmp_path: Path,
) -> None:
    hass.config.config_dir = str(tmp_path)
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, setup_entry)
    assert diagnostics["power_probe"] is None

    # After a restart only the file is left: the newest one for this TV is used.
    mine = pp.entry_hash(setup_entry.entry_id)
    (tmp_path / "samstream_power_probe_20261215T000000Z.json").write_text(
        json.dumps({"entry": mine, "ip": "192.168.1.11", "status": "old"})
    )
    (tmp_path / "samstream_power_probe_20261216T000000Z.json").write_text(
        json.dumps({"entry": mine, "ip": "192.168.1.11", "status": "new"})
    )
    (tmp_path / "samstream_power_probe_20261217T000000Z.json").write_text(
        json.dumps({"entry": "someone-else", "status": "other tv"})
    )
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, setup_entry)
    assert diagnostics["power_probe"]["status"] == "new"
    # The capture is not run through the integration's own key blanking.
    assert diagnostics["power_probe"]["ip"] == "192.168.1.11"

    # A run in memory wins over any file.
    run = pp.ProbeRun(hass, setup_entry)
    run.capture = {"entry": mine, "status": "memory"}
    hass.data.setdefault(pp.DATA_RUNS, {})[setup_entry.entry_id] = run
    diagnostics = await get_diagnostics_for_config_entry(hass, hass_client, setup_entry)
    assert diagnostics["power_probe"]["status"] == "memory"
