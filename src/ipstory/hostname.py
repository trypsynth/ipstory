"""Turning a host name such as example.com into an address. Uses the network, through the system's resolver."""

from __future__ import annotations

import re
import socket

from .fetch import FetchError
from .resources import parse_ip

# At least one dot, and a last label that starts with a letter, so that mistyped addresses stay errors.
_LABEL = r"[^\W_](?:[\w-]*[^\W_])?"
_HOSTNAME = re.compile(rf"(?:[\w-]+\.)+(?!\d){_LABEL}\.?")


def is_hostname(text: str) -> bool:
	return len(text) <= 253 and bool(_HOSTNAME.fullmatch(text))


def resolve(name: str) -> list[str]:
	"""Every address of a name: IPv4 first, because most transfers are IPv4, else in the resolver's order."""
	try:
		found = socket.getaddrinfo(name, None, type=socket.SOCK_STREAM)
	except (OSError, UnicodeError) as exc:
		raise FetchError(f"could not find an address for {name}: {exc}") from None
	addresses = dict.fromkeys(str(entry[4][0]).split("%")[0] for entry in found)
	if not addresses:
		raise FetchError(f"could not find an address for {name}")
	return sorted(addresses, key=lambda a: parse_ip(a)[0])
