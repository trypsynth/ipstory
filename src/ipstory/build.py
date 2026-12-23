"""Rebuild every derived table from the stored source records.

Steps: parse records into claims; merge claims that describe one event; order the events in time;
replay them over the number space to learn who preceded whom.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date

from .db import index_blocks, reset_derived, set_meta
from .ingest import utc_now
from .orgs import Directory, forfeiture_name, normalize
from .resources import IPV4, Resource, encode, subtract
from .sources import UNREADABLE, Claim, parse_transfer

# Sender and recipient registries usually date a transfer within a day of each other. The longest
# delay found in real data is 21 days (LACNIC to ARIN, 2025). Matching also requires the same
# direction and overlapping space, so a wider window would only join two sales of one block in the
# same direction, which needs the block to go back in between.
MATCH_WINDOW_DAYS = 45

# Raise this whenever derived tables change shape or meaning, so old databases get rebuilt.
BUILD_VERSION = "3"


@dataclass(slots=True)
class Event:
	resource: Resource
	lead: Claim
	claims: list[tuple[int, Claim]]
	reported_by: str = "single"
	date_gap: int | None = None
	route_conflict: str | None = None
	src_name: str | None = None
	dst_name: str | None = None
	src_entity: str | None = None
	dst_entity: str | None = None
	id: int = 0

	@property
	def date(self) -> str:
		return self.lead.date


@dataclass(slots=True)
class _Merged:
	"""Identical claims from one registry, listed more than once."""

	claim: Claim
	ids: list[int] = field(default_factory=list)

	@property
	def day(self) -> int:
		return date.fromisoformat(self.claim.date).toordinal()


def merge_duplicates(claims: list[tuple[int, str, Claim]]) -> dict[str, list[_Merged]]:
	"""Group claims by registry, folding exact repeats (same range, day, type, and parties)."""
	merged: dict[tuple, _Merged] = {}
	out: dict[str, list[_Merged]] = defaultdict(list)
	for claim_id, registry, c in claims:
		key = (registry, c.resource, c.date, c.timestamp, c.type, c.src_rir, c.dst_rir, c.src_name, c.dst_name)
		if key not in merged:
			merged[key] = _Merged(c)
			out[registry].append(merged[key])
		merged[key].ids.append(claim_id)
	return {registry: _fold_nested(items) for registry, items in out.items()}


def _fold_nested(items: list[_Merged]) -> list[_Merged]:
	"""Union overlapping claims that state the same deal at the same meaningful time.

	ARIN lists some deals twice, e.g. DuPont to Amazon on 2015-01-21 both as 52.0.0.0/11 and as the
	two /12 halves. Distinct meaningful timestamps must survive, including same-day retransfers.
	"""
	groups: dict[tuple, list[_Merged]] = defaultdict(list)
	for m in items:
		c = m.claim
		groups[(c.resource.family, c.date, c.timestamp, c.type, c.src_rir, c.dst_rir, c.src_name, c.dst_name)].append(m)
	kept = []
	for group in groups.values():
		outer: _Merged | None = None
		for m in sorted(group, key=lambda m: (m.claim.resource.start, -m.claim.resource.end)):
			if outer and m.claim.resource.start <= outer.claim.resource.end:
				outer.ids += m.ids
				if m.claim.resource.end > outer.claim.resource.end:
					outer.claim = replace(
						outer.claim,
						resource=Resource(
							outer.claim.resource.family, outer.claim.resource.start, m.claim.resource.end
						),
					)
			else:
				outer = m
				kept.append(m)
	return kept


def _sweep_overlaps(left: list[_Merged], right: list[_Merged]):
	"""Yield every overlapping (left, right) pair of one family."""
	events = sorted(
		[(m.claim.resource.start, 0, i) for i, m in enumerate(left)]
		+ [(m.claim.resource.start, 1, i) for i, m in enumerate(right)]
	)
	active: tuple[list[int], list[int]] = ([], [])
	sides = (left, right)
	for start, side, i in events:
		other = 1 - side
		active[other][:] = [j for j in active[other] if sides[other][j].claim.resource.end >= start]
		for j in active[other]:
			yield (left[i], right[j]) if side == 0 else (left[j], right[i])
		active[side].append(i)


def reconcile(claims: list[tuple[int, str, Claim]]) -> list[Event]:
	"""Turn claims into events, joining the two sides of inter-registry transfers.

	The sending registry's claim leads: it knows the source organization and the original block.
	The recipient's claims attach to it by range, so differing splits (one /20 against two /21s)
	still count once. Any part only the recipient reported becomes an event of its own.
	"""
	by_registry = merge_duplicates(claims)
	events: list[Event] = []
	sent: dict[tuple, list[_Merged]] = defaultdict(list)
	received: dict[tuple, list[_Merged]] = defaultdict(list)
	for registry, items in by_registry.items():
		for m in items:
			c = m.claim
			route = (c.resource.family, c.src_rir, c.dst_rir)
			if c.src_rir == c.dst_rir:
				events.append(Event(c.resource, c, [(i, c) for i in m.ids]))
			elif registry == c.dst_rir:
				received[route].append(m)
			else:
				sent[route].append(m)
	for route in sent.keys() | received.keys():
		candidates: dict[int, list[_Merged]] = defaultdict(list)
		for s, r in _sweep_overlaps(sent[route], received[route]):
			if abs(r.day - s.day) <= MATCH_WINDOW_DAYS:
				candidates[id(r)].append(s)
		attached: dict[int, list[_Merged]] = defaultdict(list)
		for r in received[route]:
			res, remaining = r.claim.resource, [(r.claim.resource.start, r.claim.resource.end)]
			for s in sorted(candidates[id(r)], key=lambda s: (abs(r.day - s.day), s.claim.resource)):
				hole = [(s.claim.resource.start, s.claim.resource.end)]
				left = [part for a, b in remaining for part in subtract(a, b, hole)]
				if left != remaining:
					attached[id(s)].append(r)
					remaining = left
			for start, end in remaining:
				part = Resource(res.family, start, end)
				events.append(Event(part, r.claim, [(i, r.claim) for i in r.ids], "recipient"))
		for s in sent[route]:
			partners = attached[id(s)]
			# A sender's coarse range may have different recipients on different subranges.
			# Partition before choosing names; never leak a partner's name outside its range.
			cuts = {s.claim.resource.start, s.claim.resource.end + 1}
			for r in partners:
				cuts.update(
					(
						max(s.claim.resource.start, r.claim.resource.start),
						min(s.claim.resource.end, r.claim.resource.end) + 1,
					)
				)
			parts = []
			for a, stop in zip(sorted(cuts), sorted(cuts)[1:], strict=False):
				cover = [r for r in partners if r.claim.resource.start <= a <= r.claim.resource.end]
				key = tuple((r.claim.dst_name, r.claim.src_name, r.claim.date) for r in cover)
				if parts and parts[-1][2] == key:
					parts[-1] = (parts[-1][0], stop, key, parts[-1][3] + cover)
				else:
					parts.append((a, stop, key, cover))
			for a, stop, _, cover in parts:
				cs = [(i, s.claim) for i in s.ids]
				cs += [(i, r.claim) for r in cover for i in r.ids]
				gap = max((r.day - s.day for r in cover), key=abs, default=None)
				events.append(
					Event(
						Resource(s.claim.resource.family, a, stop - 1), s.claim, cs, "both" if cover else "sender", gap
					)
				)
	events = _join_route_conflicts(events)
	for event in events:
		# Each registry knows its own member best; fall back to the other side when it is silent.
		c, others = event.lead, [o for _, o in event.claims if o is not event.lead]
		event.src_name = c.src_name or next((o.src_name for o in others if o.src_name), None)
		partner = next((o.dst_name for o in others if o.dst_name and o.dst_rir != c.src_rir), None)
		event.dst_name = (partner if event.reported_by == "both" else None) or c.dst_name
	return events


def _join_route_conflicts(events: list[Event]) -> list[Event]:
	"""Join leftover one-sided reports that differ only in which registry the space came from.

	Example: 64.255.42.0/24 on 2025-10-23 is ARIN to APNIC according to ARIN, but RIPE NCC to APNIC
	according to APNIC. The range must be identical. The sender's own statement is kept.
	"""
	waiting: dict[tuple, list[Event]] = defaultdict(list)
	for e in events:
		if e.reported_by == "recipient":
			waiting[e.resource, e.lead.dst_rir].append(e)
	dropped = set()
	for s in events:
		if s.reported_by != "sender":
			continue
		day = date.fromisoformat(s.date)
		for r in waiting[s.resource, s.lead.dst_rir]:
			gap = (date.fromisoformat(r.date) - day).days
			if id(r) not in dropped and abs(gap) <= MATCH_WINDOW_DAYS:
				s.reported_by, s.date_gap, s.route_conflict = "both", gap, r.lead.src_rir
				s.claims += r.claims
				dropped.add(id(r))
				break
	return [e for e in events if id(e) not in dropped]


def chronological(events: list[Event]) -> list[Event]:
	"""Sort by date, fixing same-day chains (A to B, B to C) that dates alone cannot order."""
	events = sorted(events, key=lambda e: (e.date, e.lead.timestamp or "", e.resource, e.src_name or ""))
	out: list[Event] = []
	i = 0
	while i < len(events):
		j = i
		while j < len(events) and events[j].date == events[i].date:
			j += 1
		out += _order_day(events[i:j])
		i = j
	return out


def _order_day(day: list[Event]) -> list[Event]:
	after: dict[int, set[int]] = defaultdict(set)
	active: list[int] = []
	for i in sorted(range(len(day)), key=lambda i: day[i].resource):
		res = day[i].resource
		active = [j for j in active if day[j].resource.family == res.family and day[j].resource.end >= res.start]
		for j in active:
			for a, b in ((i, j), (j, i)):
				x, y = day[a], day[b]
				if x.lead.timestamp and y.lead.timestamp and x.lead.timestamp != y.lead.timestamp:
					if x.lead.timestamp < y.lead.timestamp:
						after[b].add(a)
					continue
				if x.dst_entity and x.dst_entity == y.src_entity and y.dst_entity != x.src_entity:
					after[b].add(a)
		active.append(i)
	if not after:
		return day
	out, state = [], {}

	def visit(i: int) -> None:
		if i in state:
			return  # Done, or a cycle: keep the original order.
		state[i] = True
		for j in sorted(after.get(i, ())):
			visit(j)
		out.append(day[i])

	for i in range(len(day)):
		visit(i)
	return out


class Timeline:
	"""Replays transfers over one address family, keeping non-overlapping segments."""

	def __init__(self) -> None:
		self.starts: list[int] = []
		self.segments: list[tuple[int, int, Event, int]] = []  # start, end, last event, changes

	def apply(self, event: Event) -> list[tuple[int, int, Event]]:
		"""Record an event; return the (start, end, previous event) pieces it replaced."""
		start, end = event.resource.start, event.resource.end
		moved = 0 if event.src_entity and event.src_entity == event.dst_entity else 1
		lo = max(bisect_right(self.starts, start) - 1, 0)
		hi = bisect_right(self.starts, end)
		replaced, new, cursor = [], [], start
		for seg_start, seg_end, prev, changes in self.segments[lo:hi]:
			if seg_end < start:
				new.append((seg_start, seg_end, prev, changes))
				continue
			if seg_start < start:
				new.append((seg_start, start - 1, prev, changes))
			a, b = max(seg_start, start), min(seg_end, end)
			if a > cursor:
				new.append((cursor, a - 1, event, moved))
			replaced.append((a, b, prev))
			# The same recipient again means the space went back unrecorded; do not count it twice.
			again = event.dst_entity is not None and event.dst_entity == prev.dst_entity
			new.append((a, b, event, changes + (0 if again else moved)))
			cursor = b + 1
			if seg_end > end:
				new.append((end + 1, seg_end, prev, changes))
		if cursor <= end:
			new.append((cursor, end, event, moved))
		new.sort(key=lambda s: s[0])
		merged: list[tuple[int, int, Event, int]] = []
		for seg in new:
			if merged and merged[-1][2] is seg[2] and merged[-1][3] == seg[3] and merged[-1][1] + 1 == seg[0]:
				merged[-1] = (merged[-1][0], seg[1], seg[2], seg[3])
			else:
				merged.append(seg)
		self.segments[lo:hi] = merged
		self.starts[lo:hi] = [s[0] for s in merged]
		return replaced


def _reference(event: Event, used: set[str]) -> str:
	c = event.lead
	text = "|".join(map(str, (event.resource, event.date, c.src_rir, c.dst_rir, c.type, c.src_name, c.dst_name)))
	digest = hashlib.sha256(text.encode()).hexdigest()
	length = 8
	while "T" + digest[:length] in used:
		length += 1
		if length > len(digest):
			# More than 57 same-day events can have identical legacy reference material.
			# Preserve old IDs, but never loop forever after exhausting the full digest.
			digest = hashlib.sha256(f"{text}|{c.timestamp}|{len(used)}".encode()).hexdigest()
			length = 8
	used.add("T" + digest[:length])
	return "T" + digest[:length]


def rebuild(con: sqlite3.Connection, directory: Directory) -> dict[str, int]:
	"""Recompute all derived tables in one transaction and return row counts."""
	con.execute("BEGIN IMMEDIATE")
	try:
		counts = _rebuild(con, directory)
		con.execute("COMMIT")
	except BaseException:
		con.execute("ROLLBACK")
		raise
	con.execute("ANALYZE")
	return counts


def _rebuild(con: sqlite3.Connection, directory: Directory) -> dict[str, int]:
	reset_derived(con)
	newest = dict(con.execute("SELECT registry, max(taken_at) FROM snapshots GROUP BY registry"))
	current: list[tuple[int, str, Claim]] = []
	rows, claim_id, unreadable = [], 0, 0
	for record_id, registry, last_seen, raw in con.execute(
		"SELECT id, registry, last_seen, raw_json FROM source_records ORDER BY id"
	):
		live = last_seen == newest[registry]
		try:
			parsed = list(parse_transfer(registry, json.loads(raw)))
		except UNREADABLE:
			unreadable += 1
			continue
		for c in parsed:
			claim_id += 1
			r, o = c.resource, c.original
			rows.append(
				(
					claim_id,
					record_id,
					registry,
					r.family,
					encode(r.family, r.start),
					encode(r.family, r.end),
					encode(r.family, o.start) if o else None,
					encode(r.family, o.end) if o else None,
					c.date,
					c.timestamp,
					c.type,
					c.src_rir,
					c.dst_rir,
					c.src_name,
					c.dst_name,
					c.src_country,
					c.dst_country,
					c.src_registered,
					int(live),
				)
			)
			if live:
				current.append((claim_id, registry, c))
	con.executemany(f"INSERT INTO claims VALUES ({','.join('?' * 19)})", rows)

	events = reconcile(current)
	names = sorted(
		{n for e in events for c in [e.lead, *(c for _, c in e.claims)] for n in (c.src_name, c.dst_name) if n}
	)
	org_ids, entities = {}, {}
	for i, name in enumerate(names, 1):
		org_ids[name] = i
		entities[name] = directory.entity(name)
	con.executemany(
		"INSERT INTO orgs VALUES (?,?,?,?,?)",
		((i, n, normalize(n), *entities[n]) for n, i in org_ids.items()),
	)
	for e in events:
		e.src_entity = entities[e.src_name][0] if e.src_name else None
		e.dst_entity = entities[e.dst_name][0] if e.dst_name else None
	events = chronological(events)

	timelines = defaultdict(Timeline)
	used: set[str] = set()
	transfers, evidence, blocks, successions, parties = [], set(), [], [], set()
	for i, e in enumerate(events, 1):
		e.id = i
		c, r, fam = e.lead, e.resource, e.resource.family
		others = [o for _, o in e.claims if o is not c]
		orig = c.original or next((o.original for o in others if o.original), None)
		same = int(bool(e.src_entity) and e.src_entity == e.dst_entity)
		dst_country = next((o.dst_country for o in others if o.dst_country), None) or c.dst_country
		src_country = c.src_country or next((o.src_country for o in others if o.src_country), None)
		tag = "forfeiture" if forfeiture_name(e.dst_name) and not same else None
		transfers.append(
			(
				i,
				_reference(e, used),
				fam,
				encode(fam, r.start),
				encode(fam, r.end),
				r.size if fam == IPV4 else None,
				encode(fam, orig.start) if orig else None,
				encode(fam, orig.end) if orig else None,
				e.date,
				c.timestamp,
				c.type,
				c.src_rir,
				c.dst_rir,
				int(c.src_rir != c.dst_rir),
				org_ids.get(e.src_name),
				org_ids.get(e.dst_name),
				src_country,
				dst_country,
				c.src_registered,
				e.reported_by,
				e.route_conflict,
				e.date_gap,
				same,
				tag,
			)
		)
		evidence.update((i, cid) for cid, _ in e.claims)
		parties.update((org_ids[n], i) for _, claim in e.claims for n in (claim.src_name, claim.dst_name) if n)
		blocks += [(*b, i) for b in index_blocks(fam, r.start, r.end)]
		for start, end, prev in timelines[fam].apply(e):
			if not (prev.dst_entity and e.src_entity):
				link = "unknown"
			elif prev.dst_entity == e.src_entity:
				link = "match"
			else:
				link = "returned" if prev.src_entity == e.src_entity else "gap"
			days = date.fromisoformat(e.date).toordinal() - date.fromisoformat(prev.date).toordinal()
			successions.append((prev.id, i, fam, encode(fam, start), encode(fam, end), days, link))
	segments = [
		(fam, encode(fam, a), encode(fam, b), last.id, changes)
		for fam, line in timelines.items()
		for a, b, last, changes in line.segments
	]
	for table, data, width in (
		("transfers", transfers, 24),
		("evidence", sorted(evidence), 2),
		("historical_parties", sorted(parties), 2),
		("blocks", sorted(blocks, key=lambda b: (b[0], b[1], b[2], b[3])), 4),
		("successions", successions, 7),
		("segments", segments, 5),
	):
		con.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * width)})", data)
	set_meta(con, "rebuilt_at", utc_now())
	return {
		"claims": len(rows),
		"unreadable_records": unreadable,
		"transfers": len(transfers),
		"organizations": len(names),
		"segments": len(segments),
	}
