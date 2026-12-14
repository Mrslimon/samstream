"""The DTLS 1.2 ECDHE-PSK client's crypto: PRF, owner-PSK, and the CBC record.

The full handshake is exercised against the real TV (it needs a live secure
endpoint); here we pin the deterministic crypto against an independent stdlib
implementation and check the record layer round-trips.
"""

import hashlib
import hmac as _hmac
import socket

import pytest
from aiosamstream import OcfError
from aiosamstream.ocf import dtls


def _ref_prf(secret: bytes, label: bytes, seed: bytes, length: int) -> bytes:
    """TLS 1.2 P_SHA256, re-implemented with stdlib to cross-check `dtls.prf`."""
    full = label + seed
    out = b""
    block = full
    while len(out) < length:
        block = _hmac.new(secret, block, hashlib.sha256).digest()
        out += _hmac.new(secret, block + full, hashlib.sha256).digest()
    return out[:length]


def test_prf_matches_independent_implementation() -> None:
    cases = [
        (b"\x9b\xbeCk", b"master secret", b"\x00" * 64, 48),
        (b"secret-key-bytes", b"key expansion", b"\x11" * 64, 96),
        (b"k", b"client finished", b"\xaa" * 32, 12),
    ]
    for secret, label, seed, length in cases:
        result = dtls.prf(secret, label, seed, length)
        assert len(result) == length
        assert result == _ref_prf(secret, label, seed, length)


def test_owner_psk_derivation_is_the_two_pass_prf() -> None:
    master = bytes(range(48))
    client_random = bytes(range(32))
    server_random = bytes(range(32, 64))
    obt = bytes.fromhex("5f3d8a211c7b4e629a407e2b1d6c8f33")
    server = bytes.fromhex("a63c3d4d5237a42671309d7e14d09624")

    key_block = _ref_prf(master, b"key expansion", server_random + client_random, 96)
    expected = _ref_prf(key_block, b"oic.sec.doxm.rdp", obt + server, 16)
    owner = dtls.derive_owner_psk(master, client_random, server_random, obt, server)

    assert len(owner) == 16
    assert owner == expected


def test_cbc_record_round_trips() -> None:
    client = dtls.DtlsPskClient("192.0.2.1", 1, b"id", b"\x00" * 16)
    key, mac = b"\x11" * 16, b"\x22" * 32
    client._keys = {  # noqa: SLF001
        "client_key": key,
        "server_key": key,
        "client_mac": mac,
        "server_mac": mac,
    }
    content = b"\x40\x01ping /oic/res over dtls" * 3
    fragment = client._encrypt(23, 1, 7, content)  # noqa: SLF001
    # IV (16) + whole cipher blocks, nothing left in the clear.
    assert len(fragment) % 16 == 0
    assert content not in fragment
    assert client._decrypt(23, 1, 7, fragment) == content  # noqa: SLF001


def test_bad_mac_is_rejected() -> None:
    client = dtls.DtlsPskClient("192.0.2.1", 1, b"id", b"\x00" * 16)
    key, mac = b"\x11" * 16, b"\x22" * 32
    client._keys = {  # noqa: SLF001
        "client_key": key,
        "server_key": key,
        "client_mac": mac,
        "server_mac": mac,
    }
    fragment = bytearray(client._encrypt(23, 1, 0, b"tamper me"))  # noqa: SLF001
    fragment[-1] ^= 0x01
    with pytest.raises(OcfError):
        client._decrypt(23, 1, 0, bytes(fragment))  # noqa: SLF001


def test_client_hello_frames_a_valid_handshake_header() -> None:
    client = dtls.DtlsPskClient("192.0.2.1", 1, b"id", b"\x00" * 16)
    client._client_random = b"\x00" * 32  # noqa: SLF001
    message = client._client_hello(b"")  # noqa: SLF001
    assert message[0] == 1  # ClientHello
    length = int.from_bytes(message[1:4], "big")
    assert length == len(message) - 12  # body follows the 12-byte DTLS header
    assert int.from_bytes(message[6:9], "big") == 0  # fragment_offset
    assert int.from_bytes(message[9:12], "big") == length  # fragment_length


class _FakeSocket:
    """A UDP socket stand-in: answers each send with `reply`, or times out."""

    def __init__(self, reply: bytes | None) -> None:
        self._reply = reply
        self._pending = False

    def sendto(self, data: bytes, _addr: tuple[str, int]) -> None:
        self._pending = self._reply is not None

    def recvfrom(self, _size: int) -> tuple[bytes, tuple[str, int]]:
        if not self._pending or self._reply is None:
            raise TimeoutError
        self._pending = False
        return self._reply, ("192.0.2.1", 1)

    def close(self) -> None:
        pass


def _run_handshake_against(reply: bytes | None) -> str:
    client = dtls.DtlsPskClient("192.0.2.1", 1, b"id", b"\0" * 16)
    client._sock = _FakeSocket(reply)  # type: ignore[assignment]  # noqa: SLF001
    with pytest.raises(OcfError) as caught:
        client.handshake()
    return str(caught.value)


def test_silent_tv_is_named_in_the_error() -> None:
    message = _run_handshake_against(None)
    assert "no HelloVerifyRequest" in message
    assert "nothing came back" in message


def test_refusing_tv_alert_is_named_in_the_error() -> None:
    # DTLS 1.2 record: alert (21), epoch 0, seq 0, length 2: fatal handshake_failure.
    alert = bytes([21, 0xFE, 0xFD, 0, 0]) + bytes(6) + b"\x00\x02" + b"\x02\x28"
    message = _run_handshake_against(alert)
    assert "no HelloVerifyRequest" in message
    assert "alert 0228" in message


def test_host_name_is_resolved_for_matching_replies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *_: [(2, 2, 17, "", ("192.0.2.7", 0))]
    )
    assert dtls.resolve_ipv4("tv.lan") == "192.0.2.7"


def test_unresolvable_host_name_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        raise OSError

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    assert dtls.resolve_ipv4("tv.lan") == "tv.lan"
