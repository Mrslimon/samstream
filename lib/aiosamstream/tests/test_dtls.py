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


def _run_handshake_against(reply: bytes | None) -> str:
    """Point the client at a local UDP socket that answers with `reply` (or not)."""
    server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.1", 0))
    server.settimeout(0.05)
    port = server.getsockname()[1]
    client = dtls.DtlsPskClient("127.0.0.1", port, b"id", b"\x00" * 16)
    client.connect()
    client._sock.settimeout(0.05)  # noqa: SLF001
    original_send = client._send  # noqa: SLF001

    def send_and_answer(data: bytes) -> None:
        original_send(data)
        if reply is not None:
            try:
                _, peer = server.recvfrom(4096)
            except TimeoutError:
                return
            server.sendto(reply, peer)

    client._send = send_and_answer  # type: ignore[method-assign]  # noqa: SLF001
    try:
        with pytest.raises(OcfError) as caught:
            client.handshake()
    finally:
        client.close()
        server.close()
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
