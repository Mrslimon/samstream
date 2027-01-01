"""The host's ARP table: which MAC answers at an address (Linux only)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

ARP_FILE = Path("/proc/net/arp")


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
