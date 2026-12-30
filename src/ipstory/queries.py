"""Read-only questions about the database. Functions return plain, JSON-friendly data."""

from __future__ import annotations

import sqlite3
import tomllib
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from importlib import resources as package_files

from .db import overlapping
from .orgs import Directory, Group, looks_like_university, normalize
from .resources import FAMILY_NAMES, IPV4, IPV6, Resource, decode, encode, merge, parse_resource, subtract, unique_size

SELECT = """
SELECT t.*, s.name AS src_name, s.entity AS src_entity, s.label AS src_label,
       d.name AS dst_name, d.entity AS dst_entity, d.label AS dst_label
FROM transfers t LEFT JOIN orgs s ON s.id = t.src_org LEFT JOIN orgs d ON d.id = t.dst_org
"""


def _resource(row: sqlite3.Row, start: str = "range_start", end: str = "range_end") -> Resource:
	return Resource(row["family"], decode(row[start]), decode(row[end]))


def as_dict(row: sqlite3.Row) -> dict:
	"""The public shape of one transfer, used for JSON output."""
	return {
		"id": row["ref"],
		"date": row["date"],
		"timestamp": row["timestamp"],
		"family": FAMILY_NAMES[row["family"]],
		"resource": str(_resource(row)),
		"addresses": row["addresses"],
		"original_block": str(_resource(row, "orig_start", "orig_end")) if row["orig_start"] is not None else None,
		"source": row["src_name"],
		"source_country": row["src_country"],
		"source_registry": row["src_rir"],
		"source_registered": row["src_registered"],
		"recipient": row["dst_name"],
		"recipient_country": row["dst_country"],
		"recipient_registry": row["dst_rir"],
		"reported_type": row["type"],
		"inter_rir": bool(row["inter_rir"]),
		"reported_by": row["reported_by"],
		"report_date_gap_days": row["date_gap"],
		"source_registry_according_to_recipient": row["route_conflict"] or row["src_rir"],
		"same_organization": bool(row["same_org"]),
		"inferred_tag": row["tag"],
	}


def by_ids(con: sqlite3.Connection, ids: Iterable[int]) -> list[sqlite3.Row]:
	ids, out = list(ids), []
	for i in range(0, len(ids), 500):
		chunk = ids[i : i + 500]
		out += con.execute(f"{SELECT} WHERE t.id IN ({','.join('?' * len(chunk))})", chunk)
	return sorted(out, key=lambda r: r["id"])  # Transfer IDs are assigned in chronological order.


# --- Organizations ---------------------------------------------------------------------------


@dataclass(slots=True)
class OrgMatch:
	query: str
	how: str  # group, words, exact
	ids: dict[int, str]  # org id -> published name
	group: Group | None = None
	others: list[str] = field(default_factory=list)  # similar names deliberately left out


def find_orgs(con: sqlite3.Connection, directory: Directory, query: str, mode: str = "auto") -> OrgMatch:
	"""Resolve user text to published names.

	auto: a curated group if one matches, otherwise every name containing the words.
	words: every name containing the words. exact: only this name, ignoring case and punctuation.
	"""
	norm = normalize(query)
	exact = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM orgs WHERE norm = ?", (norm,))}
	if mode == "exact":
		return OrgMatch(query, "exact", exact)
	words = {
		r["id"]: r["name"]
		for r in con.execute(
			"SELECT id, name FROM orgs WHERE instr(' ' || norm || ' ', ?) ORDER BY name", (f" {norm} ",)
		)
	}
	group = directory.find(query) if mode == "auto" else None
	if group:
		ids = {
			r["id"]: r["name"]
			for r in con.execute("SELECT id, name FROM orgs WHERE entity = ? ORDER BY name", (group.key,))
		}
		if ids:
			return OrgMatch(query, "group", ids, group, [n for i, n in words.items() if i not in ids])
	return OrgMatch(query, "words", words)


def _same_words_respaced(norm: str, letters: str) -> bool:
	"""Whether whole words of a name spell the letters once spaces are ignored: "j c penney" and "jcpenney"."""
	words = norm.split()
	for i in range(len(words)):
		joined = ""
		for word in words[i:]:
			joined += word
			if joined == letters:
				return True
			if not letters.startswith(joined):
				break
	return False


def suggest_orgs(con: sqlite3.Connection, query: str, limit: int = 10) -> list[str]:
	"""Names to offer when nothing matched: the same words spaced differently, then names containing the text."""
	norm = normalize(query)
	letters = norm.replace(" ", "")
	respaced = [
		r["name"]
		for r in con.execute(
			"SELECT name, norm FROM orgs WHERE instr(replace(norm, ' ', ''), ?) ORDER BY name", (letters,)
		)
		if _same_words_respaced(r["norm"], letters)
	]
	containing = con.execute("SELECT name FROM orgs WHERE instr(norm, ?) ORDER BY name LIMIT ?", (norm, limit))
	return list(dict.fromkeys([*respaced, *(r["name"] for r in containing)]))[:limit]


# --- Transfers -------------------------------------------------------------------------------


@dataclass(slots=True)
class Filters:
	since: str | None = None
	until: str | None = None
	source: set[int] | None = None
	recipient: set[int] | None = None
	either: set[int] | None = None
	min_addresses: int | None = None
	inter_rir: bool = False
	type: str | None = None
	family: int | None = None
	registry: str | None = None
	tag: str | None = None
	within: Resource | None = None
	skip_same_org: bool = False

	def sql(self, con: sqlite3.Connection) -> tuple[str, list]:
		where, args = ["1"], []

		def add(clause: str, *values) -> None:
			where.append(clause)
			args.extend(values)

		def ids(values: Iterable[int]) -> str:
			return ",".join(map(str, sorted(values))) or "NULL"

		if self.since:
			add("t.date >= ?", self.since)
		if self.until:
			add("t.date <= ?", self.until)
		if self.source is not None:
			add(f"t.src_org IN ({ids(self.source)})")
		if self.recipient is not None:
			add(f"t.dst_org IN ({ids(self.recipient)})")
		if self.either is not None:
			add(f"(t.src_org IN ({ids(self.either)}) OR t.dst_org IN ({ids(self.either)}))")
		if self.min_addresses:
			add("t.family = 4 AND t.addresses >= ?", self.min_addresses)
		if self.inter_rir:
			add("t.inter_rir = 1")
		if self.type:
			add("t.type = ?", self.type)
		if self.family:
			add("t.family = ?", self.family)
		if self.registry:
			add("(t.src_rir = ? OR t.dst_rir = ?)", self.registry, self.registry)
		if self.tag:
			add("t.tag = ?", self.tag)
		if self.within:
			add(f"t.id IN ({ids(overlapping(con, self.within.family, self.within.start, self.within.end))})")
		if self.skip_same_org:
			add("t.same_org = 0")
		return " AND ".join(where), args


ORDERS = {
	"date": "t.id",
	"newest": "t.id DESC",
	"size": "t.addresses DESC, t.id",
}


def search(
	con: sqlite3.Connection, filters: Filters, order: str = "newest", limit: int = 0, offset: int = 0
) -> tuple[int, list[sqlite3.Row]]:
	where, args = filters.sql(con)
	total = con.execute(f"SELECT count(*) FROM transfers t WHERE {where}", args).fetchone()[0]
	rows = con.execute(
		f"{SELECT} WHERE {where} ORDER BY {ORDERS[order]} LIMIT ? OFFSET ?", (*args, limit or -1, offset)
	).fetchall()
	return total, rows


def _ranges(rows: Iterable[sqlite3.Row]) -> list[tuple[int, int]]:
	return [(r["range_start"], r["range_end"]) for r in rows if r["family"] == IPV4]


def volume(rows: Iterable[sqlite3.Row]) -> dict:
	"""IPv4 volume counted both ways: distinct addresses, and every transfer added up."""
	ranges = _ranges(rows)
	return {
		"transfers": len(ranges),
		"unique_addresses": unique_size(ranges),
		"cumulative_addresses": sum(e - s + 1 for s, e in ranges),
	}


def org_summary(con: sqlite3.Connection, ids: set[int], since: str | None, until: str | None) -> dict:
	_, rows = search(con, Filters(either=ids, since=since, until=until), "date")
	received = [r for r in rows if r["dst_org"] in ids and r["src_org"] not in ids]
	sent = [r for r in rows if r["src_org"] in ids and r["dst_org"] not in ids]
	internal = [r for r in rows if r["src_org"] in ids and r["dst_org"] in ids]
	years: dict[str, dict] = {}
	for key, part in (("received", received), ("sent", sent)):
		for r in part:
			if r["family"] == IPV4:
				year = years.setdefault(r["date"][:4], {"received": 0, "sent": 0})
				year[key] += r["addresses"]
	last_ids = ",".join(map(str, ids)) or "NULL"
	held = con.execute(
		f"""SELECT coalesce(sum(g.range_end - g.range_start + 1), 0) FROM segments g
            JOIN transfers t ON t.id = g.last_id WHERE g.family = 4 AND t.dst_org IN ({last_ids})"""
	).fetchone()[0]
	other = Counter()
	for r in received + sent:
		if r["family"] != IPV4:
			kind = "IPv6" if r["family"] == IPV6 else "AS number"
			other[f"{kind} transfers {'received' if r['dst_org'] in ids else 'sent'}"] += 1
	return {
		"received": volume(received),
		"sent": volume(sent),
		"internal": volume(internal),
		"other_resources": dict(sorted(other.items())),
		"still_recorded_with": held,
		"by_year": [{"year": y, **v} for y, v in sorted(years.items())],
		"top_sources": counterparties(received, "src"),
		"top_recipients": counterparties(sent, "dst"),
	}


def counterparties(rows: list[sqlite3.Row], side: str, limit: int = 5) -> list[dict]:
	return _ranked(rows, side, "unique")[:limit]


def _ranked(rows: Iterable[sqlite3.Row], side: str, by: str) -> list[dict]:
	groups: dict[str, list[sqlite3.Row]] = defaultdict(list)
	for r in rows:
		if r["family"] == IPV4:
			groups[r[f"{side}_entity"] or ""].append(r)
	out = []
	for entity, items in groups.items():
		names = sorted({r[f"{side}_name"] for r in items if r[f"{side}_name"]})
		label = items[0][f"{side}_label"] if entity.startswith("group:") else (names[0] if names else None)
		out.append({"organization": label, **volume(items), "published_names": names})
	key = {"unique": "unique_addresses", "volume": "cumulative_addresses", "count": "transfers"}[by]
	return sorted(out, key=lambda x: (-x[key], x["organization"] or ""))


def leaderboard(
	con: sqlite3.Connection, side: str, filters: Filters, by: str = "unique", universities: bool = False
) -> list[dict]:
	filters.family, filters.skip_same_org = IPV4, True
	_, rows = search(con, filters, "date")
	if universities:
		rows = [r for r in rows if r[f"{side}_name"] and looks_like_university(r[f"{side}_name"])]
	return _ranked(rows, side, by)


def trends(con: sqlite3.Connection, filters: Filters, by_month: bool = False) -> list[dict]:
	"""IPv4 volume per year or month, with transfers between registries broken down by route."""
	filters.family, filters.skip_same_org = IPV4, True
	_, rows = search(con, filters, "date")
	periods: dict[str, list[sqlite3.Row]] = defaultdict(list)
	for r in rows:
		periods[r["date"][: 7 if by_month else 4]].append(r)
	out = []
	for period, items in sorted(periods.items()):
		routes: Counter[str] = Counter()
		for r in items:
			if r["inter_rir"]:
				routes[f"{r['src_rir']} to {r['dst_rir']}"] += r["addresses"]
		inter = volume(r for r in items if r["inter_rir"])
		out.append(
			{
				"period": period,
				**volume(items),
				"inter_rir_transfers": inter["transfers"],
				"inter_rir_addresses": inter["cumulative_addresses"],
				"inter_rir_routes": dict(routes.most_common()),
			}
		)
	return out


# --- History of a resource -------------------------------------------------------------------


def relation(block: Resource, query: Resource) -> str:
	if block == query:
		return "exact"
	if block.start <= query.start and block.end >= query.end:
		return "contains"
	if block.start >= query.start and block.end <= query.end:
		return "within"
	return "overlaps"


def registrations(con: sqlite3.Connection, layer: str, query: Resource) -> list[dict]:
	"""All overlapping observations, including nested or contradictory registry entries."""
	start, end = encode(query.family, query.start), encode(query.family, query.end)
	rows = con.execute(
		"""SELECT * FROM delegations WHERE layer = ? AND family = ? AND range_start <= ?
           AND range_end >= ? ORDER BY range_start, registry""",
		(layer, query.family, end, start),
	)
	return [
		{
			"resource": str(_resource(r)),
			"registry": r["registry"],
			"country": r["country"],
			"date": r["date"],
			"status": r["status"],
			"holder_id": r["holder"],
			"as_of": r["as_of"],
			"range": (decode(r["range_start"]), decode(r["range_end"])),
		}
		for r in rows
	]


def fragments(entries: list[dict]) -> int:
	"""Separately held pieces: neighbouring entries of one holder at one registry count once."""
	count, last = 0, None
	for e in entries:
		if e["status"] in ("available", "reserved"):
			continue
		holder = (e["registry"], e["holder_id"] or e["resource"])
		if last is None or last[0] != holder or last[1] + 1 != e["range"][0]:
			count += 1
		last = (holder, e["range"][1])
	return count


def iana(con: sqlite3.Connection, query: Resource) -> dict | None:
	if query.family != IPV4 or query.start >> 24 != query.end >> 24:
		return None
	row = con.execute("SELECT * FROM iana_blocks WHERE octet = ?", (query.start >> 24,)).fetchone()
	return dict(row) if row else None


def annotations(query: Resource) -> list[dict]:
	text = package_files.files("ipstory").joinpath("data/annotations.toml").read_text("utf-8")
	out = []
	for note in tomllib.loads(text)["annotation"]:
		for block in note["blocks"]:
			res = parse_resource(block["resource"])
			if res.family == query.family and res.start <= query.end and res.end >= query.start:
				out.append({"resource": str(res), "text": note["text"], "detail": block["detail"], "url": note["url"]})
	return out


def history(con: sqlite3.Connection, query: Resource) -> dict:
	"""Every recorded transfer touching a resource, with continuity checks and context."""
	rows = by_ids(con, overlapping(con, query.family, query.start, query.end))
	start, end = encode(query.family, query.start), encode(query.family, query.end)
	names = {r["id"]: r for r in rows}
	links: dict[int, dict[int, str]] = defaultdict(dict)
	for r in rows:
		for s in con.execute("SELECT * FROM successions WHERE next_id = ?", (r["id"],)):
			if s["range_start"] <= end and s["range_end"] >= start:
				links[r["id"]][s["prev_id"]] = s["link"]
	items = []
	for r in rows:
		item = as_dict(r)
		item["relation"] = relation(_resource(r), query)
		item["previous"] = [
			{
				"link": link,
				"previous_transfer": names[prev]["ref"],
				"previous_date": names[prev]["date"],
				"previous_recipient": names[prev]["dst_name"],
				"source_now": r["src_name"],
			}
			for prev, link in links[r["id"]].items()
		]
		items.append(item)
	transferred = [(_resource(r).start, _resource(r).end) for r in rows if not r["same_org"]]
	inside = merge((max(a, query.start), min(b, query.end)) for a, b in transferred)
	return {
		"query": str(query),
		"size": query.size,
		"transferred": sum(b - a + 1 for a, b in inside),
		"transfers": items,
		"iana": iana(con, query),
		"early_registrations": registrations(con, "baseline", query),
		"current_registrations": registrations(con, "current", query),
		"withdrawn": withdrawn(con, query),
		"outside_context": annotations(query),
		"rows": rows,
	}


def withdrawn(con: sqlite3.Connection, query: Resource) -> list[dict]:
	"""Records a registry used to publish and no longer does, with no current equivalent."""
	out: dict[tuple, dict] = {}  # Several versions of one event collapse to the last one seen.
	for c in con.execute(
		"""SELECT c.*, r.first_seen, r.last_seen FROM claims c JOIN source_records r ON r.id = c.record_id
           WHERE c.current = 0 AND c.family = ? AND c.range_start <= ? AND c.range_end >= ?
           ORDER BY r.last_seen""",
		(query.family, encode(query.family, query.end), encode(query.family, query.start)),
	):
		res, day = _resource(c), date.fromisoformat(c["date"])
		near = [(day + timedelta(days=d)).isoformat() for d in (-1, 1)]
		ids = overlapping(con, c["family"], res.start, res.end)
		revised = con.execute(
			f"""SELECT 1 FROM evidence v JOIN claims n ON n.id = v.claim_id
                WHERE v.transfer_id IN ({",".join(map(str, ids)) or "NULL"}) AND n.registry = ?
                AND n.date BETWEEN ? AND ? AND n.src_rir = ? AND n.dst_rir = ? LIMIT 1""",
			(c["registry"], *near, c["src_rir"], c["dst_rir"]),
		).fetchone()
		if not revised:
			out[c["registry"], str(res), c["date"]] = {
				"resource": str(res),
				"date": c["date"],
				"source": c["src_name"],
				"recipient": c["dst_name"],
				"source_registry": c["src_rir"],
				"recipient_registry": c["dst_rir"],
				"published_by": c["registry"],
				"last_seen": c["last_seen"][:10],
			}
	return sorted(out.values(), key=lambda w: w["date"])


def show(con: sqlite3.Connection, ref: str) -> dict | None:
	"""One transfer with the untouched source records behind it."""
	ref = "T" + ref.strip().lower().removeprefix("t")
	row = con.execute(f"{SELECT} WHERE t.ref = ?", (ref,)).fetchone()
	if not row:
		return None
	evidence = [
		{
			"registry": e["registry"],
			"copies": e["copies"],
			"first_seen": e["first_seen"],
			"last_seen": e["last_seen"],
			"raw_json": e["raw_json"],
		}
		for e in con.execute(
			"""SELECT DISTINCT r.* FROM evidence v JOIN claims c ON c.id = v.claim_id
               JOIN source_records r ON r.id = c.record_id WHERE v.transfer_id = ? ORDER BY r.id""",
			(row["id"],),
		)
	]
	earlier = [
		{
			"registry": c["registry"],
			"last_seen": c["last_seen"][:10],
			"date": c["date"],
			"type": c["type"],
			"source": c["src_name"],
			"recipient": c["dst_name"],
		}
		for c in con.execute(
			"""SELECT DISTINCT o.registry, r.last_seen, o.date, o.type, o.src_name, o.dst_name
               FROM evidence v JOIN claims c ON c.id = v.claim_id
               JOIN claims o ON o.current = 0 AND o.family = c.family AND o.range_start = c.range_start
                 AND o.range_end = c.range_end AND o.registry = c.registry
                 AND abs(julianday(o.date) - julianday(c.date)) <= 1
               JOIN source_records r ON r.id = o.record_id
               WHERE v.transfer_id = ? ORDER BY r.last_seen""",
			(row["id"],),
		)
	]
	return {"transfer": as_dict(row), "evidence": evidence, "earlier_versions": earlier, "row": row}


# --- Movement --------------------------------------------------------------------------------


def churn(con: sqlite3.Connection, family: int, min_size: int, limit: int, offset: int = 0) -> list[dict]:
	"""Blocks whose recorded holder changed most often."""
	out = []
	rows = con.execute(
		"SELECT * FROM segments WHERE family = ? AND changes > 1 ORDER BY changes DESC, range_start", (family,)
	)
	skipped = 0
	for s in rows:
		res = _resource(s)
		if res.size < min_size:
			continue
		if skipped < offset:
			skipped += 1
			continue
		chain = [r for r in by_ids(con, overlapping(con, family, res.start, res.end)) if not r["same_org"]]
		out.append(
			{
				"resource": str(res),
				"addresses": res.size if family == IPV4 else None,
				"changes": s["changes"],
				"first_holder": chain[0]["src_name"],
				"chain": [{"date": r["date"], "recipient": r["dst_name"], "id": r["ref"]} for r in chain],
			}
		)
		if limit and len(out) >= limit:
			break
	return out


def flips(con: sqlite3.Connection, days: int, filters: Filters, sales_only: bool = False) -> list[dict]:
	"""Space received and passed on by the same organization within a number of days."""
	pieces: dict[tuple[int, int], list] = defaultdict(list)
	for s in con.execute(
		"SELECT * FROM successions WHERE days <= ? AND link = 'match' ORDER BY next_id, range_start", (days,)
	):
		pieces[s["prev_id"], s["next_id"]].append(s)
	rows = {r["id"]: r for r in by_ids(con, {i for pair in pieces for i in pair})}
	where, args = filters.sql(con)
	allowed = {r[0] for r in con.execute(f"SELECT t.id FROM transfers t WHERE {where}", args)}
	out = []
	for (a, b), parts in pieces.items():
		first, second = rows[a], rows[b]
		if first["same_org"] or second["same_org"] or b not in allowed:
			continue
		if sales_only and "MERGER_ACQUISITION" in (first["type"], second["type"]):
			continue
		ranges = [(decode(p["range_start"]), decode(p["range_end"])) for p in parts]
		fam = parts[0]["family"]
		out.append(
			{
				"resources": [str(Resource(fam, x, y)) for x, y in merge(ranges)],
				"family": FAMILY_NAMES[fam],
				"addresses": unique_size(ranges) if fam == IPV4 else None,
				"days": parts[0]["days"],
				"intermediary": second["src_label"],
				"from": first["src_name"],
				"to": second["dst_name"],
				"received": first["date"],
				"passed_on": second["date"],
				"types": [first["type"], second["type"]],
				"transfer_ids": [first["ref"], second["ref"]],
				"entity": second["src_entity"],
				"ranges": ranges if fam == IPV4 else [],
			}
		)
	return out


def flips_by_org(items: list[dict]) -> list[dict]:
	groups: dict[str, list[dict]] = defaultdict(list)
	for f in items:
		if f["family"] == "ipv4":
			groups[f["entity"]].append(f)
	out = [
		{
			"organization": fs[0]["intermediary"],
			"flips": len(fs),
			"unique_addresses": unique_size(r for f in fs for r in f["ranges"]),
			"cumulative_addresses": sum(f["addresses"] for f in fs),
			"median_days": sorted(f["days"] for f in fs)[len(fs) // 2],
		}
		for fs in groups.values()
	]
	return sorted(out, key=lambda x: (-x["flips"], -x["unique_addresses"]))


# --- Legacy blocks ---------------------------------------------------------------------------


def whole_block_octets(con: sqlite3.Connection) -> dict[int, dict]:
	"""/8 blocks that early statistics show registered as a single undivided entry."""
	out = {}
	for r in con.execute(
		"SELECT * FROM delegations WHERE layer = 'baseline' AND family = 4 AND range_end - range_start >= ?",
		((1 << 24) - 1,),
	):
		if r["status"] in ("allocated", "assigned") and r["range_start"] % (1 << 24) == 0:
			for octet in range(r["range_start"] >> 24, (r["range_end"] + 1) >> 24):
				out[octet] = {"date": r["date"], "as_of": r["as_of"], "registry": r["registry"]}
	return out


def legacy_detail(con: sqlite3.Connection, query: Resource) -> dict:
	rows = by_ids(con, overlapping(con, query.family, query.start, query.end))
	moved = [r for r in rows if not r["same_org"]]

	def clip(items: Iterable[sqlite3.Row]) -> list[tuple[int, int]]:
		return [(max(r["range_start"], query.start), min(r["range_end"], query.end)) for r in items]

	def grouped(items: list[sqlite3.Row], side: str) -> list[dict]:
		groups: dict[str, list[sqlite3.Row]] = defaultdict(list)
		for r in items:
			groups[r[f"{side}_entity"] or ""].append(r)
		out = [
			{
				"organization": g[0][f"{side}_label"],
				"unique_addresses": unique_size(clip(g)),
				"transfers": len(g),
				"first_date": g[0]["date"],
				"last_date": g[-1]["date"],
			}
			for g in groups.values()
		]
		return sorted(out, key=lambda x: -x["unique_addresses"])

	# Space with no earlier recorded transfer shows who held it when records begin.
	seen: list[tuple[int, int]] = []
	first_hop: Counter[str] = Counter()
	first_hop_recipients: Counter[str] = Counter()
	for r, (a, b) in zip(moved, clip(moved), strict=True):
		size = sum(y - x + 1 for x, y in subtract(a, b, seen))
		if size:
			first_hop[r["src_label"] or "unknown"] += size
			first_hop_recipients[r["dst_label"] or "unknown"] += size
			seen = merge([*seen, (a, b)])
	years: dict[str, list] = defaultdict(list)
	for r, part in zip(moved, clip(moved), strict=True):
		years[r["date"][:4]].append(part)
	unique = unique_size(clip(moved))
	current = registrations(con, "current", query)
	baseline = registrations(con, "baseline", query)
	return {
		"query": str(query),
		"size": query.size,
		"iana": iana(con, query),
		"early_registrations": [{k: v for k, v in e.items() if k != "range"} for e in baseline[:5]],
		"early_registration_count": len(baseline),
		"transfers": len(moved),
		"unique_addresses": unique,
		"cumulative_addresses": sum(b - a + 1 for a, b in clip(moved)),
		"percent_transferred": round(100 * unique / query.size, 2),
		"first_recorded_sources": [{"organization": n, "addresses": c} for n, c in first_hop.most_common()],
		"first_recorded_recipients": [
			{"organization": n, "addresses": c} for n, c in first_hop_recipients.most_common()
		],
		"recipients": grouped(moved, "dst"),
		"by_year": [
			{"year": y, "transfers": len(p), "unique_addresses": unique_size(p)} for y, p in sorted(years.items())
		],
		"current_fragments": fragments(current),
		"current_holders": len({(e["registry"], e["holder_id"]) for e in current if e["holder_id"]}),
		"current_registries": dict(
			Counter(e["registry"] for e in current if e["status"] not in ("available", "reserved")).most_common()
		),
	}


def legacy_ranking(con: sqlite3.Connection, include_shared: bool = False) -> list[dict]:
	whole = whole_block_octets(con)
	octets = set(whole)
	if include_shared:
		octets |= {r[0] for r in con.execute("SELECT octet FROM iana_blocks WHERE status = 'LEGACY'")}
	out = []
	for octet in sorted(octets):
		d = legacy_detail(con, Resource(IPV4, octet << 24, (octet << 24) + (1 << 24) - 1))
		source = d["first_recorded_sources"][0] if d["first_recorded_sources"] else None
		out.append(
			{
				"block": d["query"],
				"single_registration_in_early_data": octet in whole,
				"current_fragments": d["current_fragments"],
				"current_holders": d["current_holders"],
				"transfers": d["transfers"],
				"unique_addresses": d["unique_addresses"],
				"percent_transferred": d["percent_transferred"],
				"main_first_source": source["organization"] if source else None,
			}
		)
	return sorted(out, key=lambda x: (-x["current_fragments"], x["block"]))


# --- Overview --------------------------------------------------------------------------------


def stats(con: sqlite3.Connection) -> dict:
	def pairs(sql: str) -> dict:
		return {str(k): v for k, v in con.execute(sql)}

	_, rows = search(con, Filters(family=IPV4, skip_same_org=True), "date")
	return {
		"snapshots": [
			dict(r)
			for r in con.execute(
				"""SELECT registry, max(taken_at) AS newest_file, count(*) AS files,
                   (SELECT count(*) FROM source_records s WHERE s.registry = n.registry) AS distinct_records,
                   (SELECT min(date) FROM claims c WHERE c.registry = n.registry) AS first_transfer,
                   (SELECT max(date) FROM claims c WHERE c.registry = n.registry) AS last_transfer
                   FROM snapshots n GROUP BY registry ORDER BY registry"""
			)
		],
		"registrations": [
			dict(r)
			for r in con.execute(
				"SELECT layer, count(*) AS entries, max(as_of) AS as_of FROM delegations GROUP BY layer"
			)
		],
		"transfers": con.execute("SELECT count(*) FROM transfers").fetchone()[0],
		"by_family": pairs(
			"SELECT CASE family WHEN 4 THEN 'IPv4' WHEN 6 THEN 'IPv6' ELSE 'ASN' END, count(*) "
			"FROM transfers GROUP BY family ORDER BY 2 DESC"
		),
		"by_type": pairs("SELECT type, count(*) FROM transfers GROUP BY type ORDER BY 2 DESC"),
		"inter_rir": pairs(
			"SELECT reported_by, count(*) FROM transfers WHERE inter_rir = 1 GROUP BY 1 ORDER BY 2 DESC"
		),
		"same_organization": con.execute("SELECT count(*) FROM transfers WHERE same_org").fetchone()[0],
		"missing_party": con.execute(
			"SELECT count(*) FROM transfers WHERE src_org IS NULL OR dst_org IS NULL"
		).fetchone()[0],
		"ipv4": volume(rows),
		"organizations": con.execute("SELECT count(*) FROM orgs").fetchone()[0],
	}
