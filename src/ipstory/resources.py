"""Number resources as inclusive integer ranges.

Everything (IPv4, IPv6, ASN) is a (family, start, end) triple. Registries publish arbitrary
ranges that are not always CIDR aligned, so CIDR is only a display and index format here.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

IPV4, IPV6, ASN = 4, 6, 1
FAMILY_NAMES = {IPV4: "ipv4", IPV6: "ipv6", ASN: "asn"}
FAMILY_IDS = {name: fam for fam, name in FAMILY_NAMES.items()}
BITS = {IPV4: 32, IPV6: 128, ASN: 32}


def encode(family: int, value: int) -> int | bytes:
	"""Database key. IPv6 exceeds SQLite's 64-bit integers; big-endian blobs sort numerically."""
	return value.to_bytes(16, "big") if family == IPV6 else value


def decode(value: int | bytes) -> int:
	return int.from_bytes(value, "big") if isinstance(value, bytes) else value


def parse_ip(text: str) -> tuple[int, int]:
	"""Return (family, integer). Accepts ARIN's zero-padded IPv4, which `ipaddress` rejects.

	ARIN pads decimal octets ("009.009.009.000"); they are not octal.
	"""
	text = text.strip()
	if ":" in text:
		return IPV6, int(ipaddress.IPv6Address(text))
	octets = text.split(".")
	if len(octets) != 4 or not all(o.isascii() and o.isdigit() for o in octets):
		raise ValueError(f"not an IP address: {text!r}")
	return IPV4, int(ipaddress.IPv4Address(".".join(str(int(o)) for o in octets)))


def format_ip(family: int, value: int) -> str:
	return str(ipaddress.IPv6Address(value) if family == IPV6 else ipaddress.IPv4Address(value))


def to_cidrs(start: int, end: int, bits: int) -> Iterator[tuple[int, int]]:
	"""Minimal (network, prefix length) cover of an inclusive range."""
	while start <= end:
		size = (start & -start) if start else 1 << bits
		size = min(size, 1 << ((end - start + 1).bit_length() - 1))
		yield start, bits - (size.bit_length() - 1)
		start += size


@dataclass(frozen=True, slots=True, order=True)
class Resource:
	family: int
	start: int
	end: int

	def __post_init__(self) -> None:
		if not 0 <= self.start <= self.end < (1 << BITS[self.family]):
			raise ValueError(f"invalid {FAMILY_NAMES[self.family]} range {self.start}-{self.end}")

	@property
	def size(self) -> int:
		return self.end - self.start + 1

	def cidrs(self) -> list[tuple[int, int]]:
		return list(to_cidrs(self.start, self.end, BITS[self.family]))

	def __str__(self) -> str:
		if self.family == ASN:
			return f"AS{self.start}" if self.start == self.end else f"AS{self.start}-AS{self.end}"
		blocks = to_cidrs(self.start, self.end, BITS[self.family])
		net, plen = next(blocks)
		if next(blocks, None) is None:
			return f"{format_ip(self.family, net)}/{plen}"
		return f"{format_ip(self.family, self.start)}-{format_ip(self.family, self.end)}"


def parse_resource(text: str) -> Resource:
	"""Parse user input: 9.9.9.9, 9.0.0.0/8, 9/8, 10.0.0.5-10.0.1.7, 2001:db8::/32, AS9168, AS1-AS5."""
	raw = text.strip()
	if m := re.fullmatch(r"(?:asn?\s*)?(\d+)(?:\s*-\s*(?:asn?\s*)?(\d+))?", raw, re.IGNORECASE):
		first = int(m[1])
		return Resource(ASN, first, int(m[2]) if m[2] else first)
	try:
		if "-" in raw:
			(fam, start), (fam2, end) = (parse_ip(p) for p in raw.split("-", 1))
			if fam != fam2:
				raise ValueError("mixed address families")
			return Resource(fam, start, end)
		if "/" in raw:
			address, _, length = raw.partition("/")
			if ":" not in address:
				address += ".0" * (3 - address.count("."))
			fam, value = parse_ip(address)
			plen = int(length)
			if not 0 <= plen <= BITS[fam]:
				raise ValueError("prefix length out of range")
			host = (1 << (BITS[fam] - plen)) - 1
			return Resource(fam, value & ~host, value | host)
		fam, value = parse_ip(raw)
		return Resource(fam, value, value)
	except ValueError as exc:
		raise ValueError(
			f"cannot understand resource {text!r}: {exc}. "
			"Use an address, a prefix, a start-end range, or an AS number such as AS9168."
		) from None


def merge(ranges: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
	"""Union of inclusive ranges, coalescing overlapping and adjacent ones."""
	out: list[tuple[int, int]] = []
	for start, end in sorted(ranges):
		if out and start <= out[-1][1] + 1:
			if end > out[-1][1]:
				out[-1] = (out[-1][0], end)
		else:
			out.append((start, end))
	return out


def unique_size(ranges: Iterable[tuple[int, int]]) -> int:
	return sum(end - start + 1 for start, end in merge(ranges))


def subtract(start: int, end: int, holes: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
	"""Parts of an inclusive range not covered by any hole."""
	out = []
	for hole_start, hole_end in merge(holes):
		if hole_end < start or hole_start > end:
			continue
		if hole_start > start:
			out.append((start, hole_start - 1))
		start = hole_end + 1
	if start <= end:
		out.append((start, end))
	return out
