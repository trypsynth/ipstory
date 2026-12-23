"""Where the data lives, and parsers for each registry's dialect. See docs/DATA_SOURCES.md."""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

from .resources import ASN, IPV4, IPV6, Resource, parse_ip

TRANSFER_URLS = {
	"arin": "https://ftp.arin.net/pub/stats/arin/transfers/transfers_latest.json",
	"ripencc": "https://ftp.ripe.net/pub/stats/ripencc/transfers/transfers_latest.json",
	"apnic": "https://ftp.apnic.net/stats/apnic/transfers/transfers_latest.json",
	"lacnic": "https://ftp.lacnic.net/pub/stats/lacnic/transfers/transfers_latest.json",
	"afrinic": "https://ftp.afrinic.net/stats/afrinic/transfers/transfers_latest.json",
}
# RIPE NCC publishes only the latest file. The others keep dated copies in one folder per year.
ARCHIVE_START = {"arin": 2017, "apnic": 2017, "lacnic": 2016, "afrinic": 2018}

DELEGATED_URL = "https://ftp.ripe.net/pub/stats/ripencc/nro-stats/latest/nro-delegated-stats"
# Early statistics, from before the transfer market, showing blocks before they were split.
BASELINE_URLS = {
	"arin": "https://ftp.arin.net/pub/stats/arin/archive/2003/delegated-arin-20031120.gz",
	"ripencc": "https://ftp.ripe.net/pub/stats/ripencc/2004/delegated-ripencc-20040102.bz2",
	"apnic": "https://ftp.apnic.net/stats/apnic/2004/delegated-apnic-20040101.gz",
}
IANA_URL = "https://www.iana.org/assignments/ipv4-address-space/ipv4-address-space.csv"
RDAP_URL = "https://rdap.arin.net/registry/"  # Redirects to the responsible registry.

RIR_LABELS = {
	"arin": "ARIN",
	"ripencc": "RIPE NCC",
	"apnic": "APNIC",
	"lacnic": "LACNIC",
	"afrinic": "AFRINIC",
}
# LACNIC writes RIPE NCC three different ways; old ARIN files use "RIPE_NCC".
_RIR_IDS = {"RIPE": "ripencc", "RIPENCC": "ripencc"} | {v.replace(" ", ""): k for k, v in RIR_LABELS.items()}


class FormatError(ValueError):
	"""A registry file does not look the way this version of ipstory expects."""


# What parse_transfer raises for a record it cannot read.
UNREADABLE = (KeyError, TypeError, ValueError, AttributeError)


@dataclass(slots=True)
class Claim:
	resource: Resource
	original: Resource | None
	date: str
	timestamp: str | None  # None where the registry publishes only a meaningful date
	type: str
	src_rir: str
	dst_rir: str
	src_name: str | None
	dst_name: str | None
	src_country: str | None
	dst_country: str | None
	src_registered: str | None


def rir_id(label: str) -> str:
	try:
		return _RIR_IDS[re.sub(r"[\s_]+", "", label).upper()]
	except KeyError:
		raise FormatError(f"unknown registry name {label!r}") from None


def parse_time(text: str) -> datetime:
	"""Parse the timestamp styles in use: ISO 8601, and LACNIC's '2016-09-14 04:00:00.000-0700'."""
	moment = datetime.fromisoformat(text.strip())
	return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(UTC)


def load_transfer_file(body: bytes) -> tuple[datetime | None, list[dict]]:
	"""Return (production time, records) from an NRO transfer log."""
	try:
		document = json.loads(body.decode("utf-8-sig"))
		records = document["transfers"]
	except (ValueError, KeyError, TypeError) as exc:
		raise FormatError(f"not an NRO transfer log: {exc}") from exc
	if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
		raise FormatError("'transfers' is not a list of objects")
	try:
		produced = parse_time(document["version"]["production_date"])
	except (KeyError, TypeError, ValueError):
		produced = None
	return produced, records


def _clean(text: object) -> str | None:
	return (str(text).strip() or None) if text is not None else None


def _country(text: object) -> str | None:
	code = _clean(text)
	return None if code in (None, "ZZ") else code.upper()  # ZZ is APNIC's "unknown"


def _ranges(groups: object, key: str, family: int) -> list[Resource]:
	# The format says an object; LACNIC sends a list of objects.
	out = []
	for group in groups if isinstance(groups, list) else [groups]:
		for item in (group or {}).get(key) or ():
			if family == ASN:  # APNIC sends AS numbers as strings
				out.append(Resource(ASN, int(item["start"]), int(item["end"])))
			else:
				first, last = (item.get(f"{k}_address") or item[k] for k in ("start", "end"))
				(fam, start), (fam2, end) = parse_ip(first), parse_ip(last)
				if fam != family or fam2 != family:
					raise FormatError("address family does not match its section")
				out.append(Resource(family, start, end))
	return out


def parse_transfer(registry: str, record: dict) -> Iterator[Claim]:
	"""Expand one published record into one claim per transferred range.

	The fallback names (completion_date, ipv4nets, start/end, a policy object as type) come from
	LACNIC's archived files of 2016 to 2019. Their policy, 2.3.2.18, covers ordinary transfers.
	"""
	moment = parse_time(record.get("transfer_date") or record["completion_date"])
	kind = record["type"]
	if isinstance(kind, dict):
		if kind.get("signifier") not in ("2.3.2.18", "Policy/Market"):
			raise FormatError(f"unknown transfer policy {kind!r}")
		kind = "RESOURCE_TRANSFER"
	source = record.get("source_organization") or {}
	recipient = record.get("recipient_organization") or {}
	registered = record.get("source_registration_date") or record.get("x_prev_registration_date")
	for section, family in (("ip4nets", IPV4), ("ip6nets", IPV6), ("asns", ASN)):
		groups = record.get(section) or (record.get("ipv4nets") if family == IPV4 else None)
		if not groups:
			continue
		originals = _ranges(groups, "original_set", family)
		for res in _ranges(groups, "transfer_set", family):
			containing = (o for o in originals if o.start <= res.start and o.end >= res.end)
			yield Claim(
				resource=res,
				original=min(containing, key=lambda o: o.size, default=None),
				date=moment.date().isoformat(),
				# RIPE NCC and LACNIC stamp every record with a fixed time of day.
				timestamp=None if registry in ("ripencc", "lacnic") else moment.isoformat(),
				type=kind,
				src_rir=rir_id(record["source_rir"]),
				dst_rir=rir_id(record["recipient_rir"]),
				src_name=_clean(source.get("name")),
				dst_name=_clean(recipient.get("name")),
				src_country=_country(source.get("country_code")),
				dst_country=_country(recipient.get("country_code")),
				src_registered=parse_time(registered).date().isoformat() if registered else None,
			)


def parse_delegated(body: bytes) -> Iterator[tuple[Resource, str, str | None, str | None, str, str | None]]:
	"""Yield (resource, registry, country, date, status, holder id) from delegated statistics."""
	for line in body.decode("utf-8", "replace").splitlines():
		f = line.split("|")
		if len(f) < 7 or line.startswith("#") or f[2] not in ("ipv4", "ipv6", "asn") or f[3] == "*":
			continue
		registry, country, kind, first, count, date, status = f[:7]
		if registry == "iana" or (kind != "ipv4" and status in ("available", "reserved")):
			continue
		if kind == "asn":
			res = Resource(ASN, int(first), int(first) + int(count) - 1)
		else:
			family, start = parse_ip(first)
			size = int(count) if family == IPV4 else 1 << (128 - int(count))
			res = Resource(family, start, start + size - 1)
		iso = f"{date[:4]}-{date[4:6]}-{date[6:8]}" if re.fullmatch(r"[12]\d{7}", date) else None
		holder = f[7] if len(f) > 7 and f[7] else None
		yield res, registry, _country(country), iso, status, holder


def parse_iana(body: bytes) -> Iterator[tuple[int, str, str, str]]:
	for row in csv.DictReader(io.StringIO(body.decode("utf-8-sig"))):
		yield int(row["Prefix"].split("/")[0]), row["Designation"], row["Date"], row["Status [1]"]


def archive_files(listing: str) -> list[tuple[str, str]]:
	"""(compact UTC stamp, file name) for each archived transfer log in a folder listing."""
	return sorted({(m[1], m[0]) for m in re.finditer(r"transfers_(\d{8}T\d{6})Z\.json", listing)})
