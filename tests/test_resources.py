import ipaddress
import random

import pytest

from ipstory.resources import (
	ASN,
	IPV4,
	IPV6,
	Resource,
	encode,
	merge,
	parse_ip,
	parse_resource,
	subtract,
	to_cidrs,
	unique_size,
)


@pytest.mark.parametrize(
	"text, expected",
	[
		("9.0.0.0/8", "9.0.0.0/8"),
		("9/8", "9.0.0.0/8"),
		("9.1.2.3/8", "9.0.0.0/8"),
		("9.252.0.1", "9.252.0.1/32"),
		("10.0.0.0-10.0.1.255", "10.0.0.0/23"),
		("144.208.116.0 - 144.208.123.255", "144.208.116.0-144.208.123.255"),
		("2001:db8::/32", "2001:db8::/32"),
		("0.0.0.0/0", "0.0.0.0/0"),
		("AS9168", "AS9168"),
		("as 9168", "AS9168"),
		("AS1-AS5", "AS1-AS5"),
	],
)
def test_parse_and_format(text, expected):
	assert str(parse_resource(text)) == expected


@pytest.mark.parametrize("text", ["", "9.0.0/40", "300.1.1.1", "10.0.0.9-10.0.0.1", "AS4294967296", "::1-1.1.1.1", "x"])
def test_bad_resources_are_rejected(text):
	with pytest.raises(ValueError):
		parse_resource(text)


def test_zero_padded_octets_are_decimal():
	# ARIN writes 9.9.9.0 as "009.009.009.000"; 010 would be 8 if read as octal.
	assert parse_ip("009.010.099.000") == (IPV4, int(ipaddress.ip_address("9.10.99.0")))


def test_cidr_cover_matches_standard_library():
	rng = random.Random(1)
	for _ in range(300):
		a, b = sorted(rng.randrange(1 << 32) for _ in range(2))
		nets = ipaddress.summarize_address_range(ipaddress.IPv4Address(a), ipaddress.IPv4Address(b))
		assert list(to_cidrs(a, b, 32)) == [(int(n.network_address), n.prefixlen) for n in nets]


def test_ipv6_keys_sort_numerically():
	values = [0, 1, 255, 256, 1 << 64, (1 << 128) - 1]
	assert sorted(encode(IPV6, v) for v in values) == [encode(IPV6, v) for v in values]


def test_range_arithmetic():
	assert merge([(5, 9), (1, 3), (4, 4), (20, 30), (25, 26)]) == [(1, 9), (20, 30)]
	assert unique_size([(0, 255), (0, 255), (128, 511)]) == 512
	assert subtract(0, 10, [(2, 3), (3, 5), (9, 20)]) == [(0, 1), (6, 8)]
	assert subtract(0, 10, [(0, 10)]) == []


def test_asn_range_size():
	assert Resource(ASN, 1, 5).size == 5
