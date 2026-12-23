"""Invented registry files with the same format quirks as the real ones.

No record here is real. Addresses come from private and documentation ranges and every organization is made up, because
some registries restrict copying their data. docs/DATA_SOURCES.md describes the quirks being imitated.
"""

import json

MERGER, TRANSFER = "MERGER_ACQUISITION", "RESOURCE_TRANSFER"
MARSHALS = "Example Marshals Service in accordance with the Final Order of Forfeiture"
RIPE = "RIPE NCC"


def record(date, source, recipient, *blocks, kind=TRANSFER, route=("ARIN", "ARIN"), original=None, **extra):
	"""One record in the common format. A block is a (first, last) pair."""

	def ranges(pairs):
		return [{"start_address": a, "end_address": b} for a, b in pairs]

	nets = {"transfer_set": ranges(blocks)}
	if original:
		nets["original_set"] = ranges([original])
	return {
		**({"ip4nets": nets} if blocks else {}),
		"source_organization": {"name": source, "country_code": "US"} if source else {"name": None},
		"recipient_organization": {"name": recipient, "country_code": "US"},
		"source_rir": route[0],
		"recipient_rir": route[1],
		"transfer_date": date,
		"type": kind,
		**extra,
	}


def pad(address):
	return ".".join(f"{int(part):03}" for part in address.split("."))


def arin(date, source, recipient, first, last, **options):
	"""ARIN pads octets with zeros and sometimes leaves the recipient out."""
	original = options.pop("original", (first, last))
	out = record(
		date, source, recipient, (pad(first), pad(last)), original=(pad(original[0]), pad(original[1])), **options
	)
	if recipient is None:
		del out["recipient_organization"]
	return out


def ripe(date, *args, **options):
	"""RIPE NCC gives every record the same time of day."""
	return record(f"{date}T19:00:00Z", *args, **{"route": (RIPE, RIPE), **options})


def lacnic(date, source, recipient, first, last, route):
	"""LACNIC uses a list of address groups, and its own timestamp style."""
	out = record(f"{date} 05:00:00.000-0800", source, recipient, (first, last), original=(first, last), route=route)
	return {**out, "ip4nets": [out["ip4nets"]], "ip6nets": [], "asns": []}


def asns(*pairs):
	return {"transfer_set": [{"start": a, "end": b} for a, b in pairs]}


OLD_SALE = arin("2017-09-13T18:00:46Z", "Oldcorp", "Ninequad", "10.9.9.0", "10.9.9.255")

ARIN = [
	# A block passes through a fraud case, and part of it is then sold to another region.
	arin("2019-05-23T20:12:54Z", "Shellco Network", "Fraudco, LLC.", "172.16.32.0", "172.16.63.255", kind=MERGER),
	arin("2024-05-08T22:10:30Z", "Fraudco, LLC.", MARSHALS, "172.16.32.0", "172.16.63.255", kind=MERGER),
	arin(
		"2026-12-16T15:17:49Z",
		"EX-USMS",
		"Buyer Labs LTD",
		"172.16.56.0",
		"172.16.63.255",
		route=("ARIN", RIPE),
		original=("172.16.48.0", "172.16.63.255"),
	),
	# A legacy /8 is sold in pieces.
	OLD_SALE,
	arin(
		"2023-12-06T14:54:12Z",
		"Oldcorp",
		"Bigcloud Limited",
		"10.145.0.0",
		"10.145.255.255",
		route=("ARIN", RIPE),
		original=("10.10.0.0", "10.255.255.255"),
	),
	arin("2026-12-15T22:26:38Z", "Oldcorp", "Rocketnet Services, Inc.", "10.252.0.0", "10.255.255.255"),
	# One deal listed at two sizes.
	arin("2015-01-21T17:00:00Z", "Chemco", "Shopco Technologies Inc.", "100.64.0.0", "100.95.255.255"),
	arin("2015-01-21T17:00:00Z", "Chemco", "Shopco Technologies Inc.", "100.64.0.0", "100.79.255.255"),
	arin("2015-01-21T17:00:00Z", "Chemco", "Shopco Technologies Inc.", "100.80.0.0", "100.95.255.255"),
	# One record listed twice.
	arin("2014-03-01T10:00:00Z", "Dupco", "Eastcloud", "198.18.0.0", "198.18.255.255"),
	arin("2014-03-01T10:00:00Z", "Dupco", "Eastcloud", "198.18.0.0", "198.18.255.255"),
	# A range that is not one CIDR block.
	arin("2016-05-17T10:00:00Z", "Telco Online", "Telco Business", "192.168.0.0", "192.168.57.255", kind=MERGER),
	# APNIC disagrees about where this came from.
	arin("2025-10-23T10:00:00Z", "Hostco", "Nextera Pte Ltd", "203.0.113.0", "203.0.113.255", route=("ARIN", "APNIC")),
	# The receiving registry names the recipient as source.
	arin("2022-12-28T10:00:00Z", "Shopco, Inc", "Shopco, Inc.", "198.19.0.0", "198.19.255.255", route=(RIPE, "ARIN")),
	# Dated two weeks later than LACNIC's report.
	arin("2025-03-06T10:00:00Z", "Vetel S.A.", "Globecable Inc.", "192.0.2.0", "192.0.2.255", route=("LACNIC", "ARIN")),
	record("2020-02-02T10:00:00Z", "Sixco", "Sevenco", asns=asns((64496, 64496))),
	record(
		"2021-02-02T10:00:00Z",
		"Sixco",
		"Sevenco",
		ip6nets={
			"transfer_set": [
				{"start_address": "2001:0DB8::", "end_address": "2001:0DB8:FFFF:" + ":".join(["FFFF"] * 5)}
			]
		},
	),
]

LEASED = ("198.51.100.0", "198.51.100.255")

RIPENCC = [
	# The source is hidden for space arriving from another registry.
	ripe("2026-12-16", None, "Buyer Labs LTD", ("172.16.56.0", "172.16.63.255"), route=("ARIN", RIPE)),
	ripe("2023-12-06", None, "Bigcloud Limited", ("10.145.0.0", "10.145.255.255"), route=("ARIN", RIPE)),
	ripe("2022-12-28", "Honeyco Europe S.A.", None, ("198.19.0.0", "198.19.255.255"), route=(RIPE, "ARIN")),
	# The same space is passed on nine times, but its returns are never listed.
	*(ripe(f"{year}-04-13", "Lessor Khat", "Tenant One LLC", LEASED) for year in (2018, 2019, 2020)),
	*(ripe(f"{year}-04-21", "Lessor Khat", "Tenant Two (Ltd)", LEASED) for year in (2021, 2022, 2023, 2024, 2025)),
	ripe("2026-05-06", "Lessor Khat", "Tenant Three", LEASED),
	ripe("2020-06-29", "Telino Example", "Studio Digital SAS", asns=asns((64500, 64500)), kind=MERGER),
	ripe("2026-12-17", "Studio Digital SAS", "Studio SAS", asns=asns((64500, 64500)), kind=MERGER),
	ripe(
		"2024-01-01",
		"Sechs GmbH",
		"Sieben GmbH",
		ip6nets={
			"transfer_set": [{"start_address": "2001:db8:1::", "end_address": "2001:db8:1:ffff:ffff:ffff:ffff:ffff"}]
		},
	),
]

APNIC = [
	record(
		"2025-10-23T06:00:00Z", "HOSTN", "Nextera Pte. Ltd.", ("203.0.113.0", "203.0.113.255"), route=(RIPE, "APNIC")
	),
	# AS numbers are strings here.
	record(
		"2018-01-01T06:00:00Z",
		"Pacific One",
		"Pacific Two",
		route=("APNIC", "APNIC"),
		asns=asns(("64505", "64505"), ("64507", "64508")),
	),
]

LACNIC = [
	lacnic("2025-02-20", "Vetel S.A.", "GLOBECABLE INC", "192.0.2.0", "192.0.2.255", ("LACNIC", "ARIN")),
	lacnic("2024-02-20", "Sur Uno", "Nord One", "172.20.0.0", "172.20.3.255", ("LACNIC", "RIPE")),
	lacnic("2024-03-20", "Sur Dos", "Nord Two", "172.20.4.0", "172.20.7.255", ("LACNIC", "RIPENCC")),
]

AFRINIC = [
	record(
		"2021-11-11T16:49:25Z",
		"Savanna Online",
		"Echo Savanna",
		("172.24.0.0", "172.24.7.255"),
		("172.24.32.0", "172.24.35.255"),
		kind=MERGER,
		route=("AFRINIC", "AFRINIC"),
		asns=asns((64510, 64510)),
	)
]

ARIN_2017 = [
	OLD_SALE,
	# Later withdrawn.
	arin("2012-12-20T23:01:00Z", "Bankco", None, "172.31.0.0", "172.31.15.255", route=("ARIN", "APNIC")),
	# The registry name was spelled differently.
	arin(
		"2016-01-01T10:00:00Z", "Early Seller", "Early Buyer", "172.30.0.0", "172.30.0.255", route=("ARIN", "RIPE_NCC")
	),
]

# LACNIC's field names of 2016 to 2019.
LACNIC_2016 = [
	{
		"source_organization": {"name": "Sur Tres", "country_code": "AR"},
		"recipient_organization": {"name": "Sur Cuatro", "country_code": "TT"},
		"source_rir": "LACNIC",
		"recipient_rir": "LACNIC",
		"completion_date": "2016-11-10T00:00:00-03:54",
		"x_prev_registration_date": "2011-09-22T00:00:00-03:54",
		"type": {"description": "Policy 2.3.2.18 Intra-RIR Transfer", "signifier": "2.3.2.18"},
		"ipv4nets": {"transfer_set": [{"start": "172.28.208.0", "end": "172.28.223.255"}]},
	}
]

FILES = {
	"arin": ARIN,
	"ripencc": RIPENCC,
	"apnic": APNIC,
	"lacnic": LACNIC,
	"afrinic": AFRINIC,
	"arin-2017": ARIN_2017,
	"lacnic-2016": LACNIC_2016,
}

DELEGATED = b"""2|nro|20261221|6|19821213|20261221|+0000
nro|*|ipv4|*|5|summary
arin|US|ipv4|10.0.0.0|9502720|19881216|assigned|holder-1|e-stats
ripencc|GB|ipv4|10.145.0.0|65536|19981216|assigned|holder-2|e-stats
arin|US|ipv4|10.146.0.0|6946816|19881216|assigned|holder-1|e-stats
arin|US|ipv4|10.252.0.0|262144|20261215|assigned|holder-3|e-stats
ripencc|GB|ipv4|172.16.56.0|2048|20150116|assigned|holder-4|e-stats
ripencc|FR|asn|64500|1|20090115|assigned|holder-5|e-stats
ripencc|FR|ipv6|2001:db8:1::|48|20090115|assigned|holder-5|e-stats
"""

DELEGATED_2003 = b"""2|arin|20031120|1|00000000|20031119|-0500
arin|*|ipv4|*|1|summary
arin|US|ipv4|10.0.0.0|16777216|19881216|assigned
"""

# Goes next to the test database, where a user's own groups would be.
GROUPS = f"""
[[group]]
name = "Oldcorp Group"
search = ["Oldcorp"]
members = [{{ name = "Oldcorp" }}, {{ name = "Oldcorp Cloud", relation = "affiliate" }}]

[[group]]
name = "Shopco"
members = [{{ name = "Shopco, Inc." }}, {{ name = "Shopco Technologies Inc.", relation = "affiliate" }}]

[[group]]
name = "Example Marshals"
search = ["EX-USMS"]
note = "Two names for one invented agency."
members = [{{ name = "EX-USMS" }}, {{ name = "{MARSHALS}" }}]
context = [{{ text = "Invented context.", url = "https://example.com/" }}]
"""


def document(name):
	version = {"stats_version": "4.0", "production_date": "2026-12-21T04:59:13Z"}
	return json.loads(json.dumps({"version": version, "transfers": FILES[name]}))


def body(name):
	return json.dumps(document(name)).encode()
