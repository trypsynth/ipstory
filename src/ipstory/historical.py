"""Evidence-aware interval reconstruction. No address enumeration or SQLite arithmetic.

Sweep event endpoints to obtain disjoint intervals with identical evidence. Replay each
interval independently: an organization graph alone cannot preserve address provenance.
The old successions/segments indexes are deliberately not used as historical truth.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass

from .db import overlapping
from .identity import Resolution, public_resolutions, reconcile_names
from .orgs import normalize
from .queries import SELECT, by_ids, registrations
from .resources import FAMILY_NAMES, Resource, decode, merge
from .sources import RIR_LABELS

LIMITS = (
	"Inferred from reported transfers; never a verified registrant or complete holdings. "
	"History before the first report and unpublished changes are unknown. "
	"Registration observations and original block metadata do not establish named ownership. "
	"Uses reports retained in each registry's newest imported file, not an as-published archive; "
	"withdrawn claims are excluded."
)


@dataclass(frozen=True, slots=True)
class Report:
	ref: str
	resource: Resource
	day: str
	timestamp: str | None
	src: str | None
	dst: str | None
	src_id: int | None
	dst_id: int | None
	src_name: str | None
	dst_name: str | None
	first_day: str
	last_day: str
	issues: tuple[str, ...] = ()
	dst_candidates: tuple[str, ...] = ()
	original_blocks: tuple[str, ...] = ()
	identity_resolutions: tuple[Resolution, ...] = ()


def reports(con: sqlite3.Connection, query: Resource | None = None, *, transfer_ids=None) -> list[Report]:
	if transfer_ids is not None:
		rows = by_ids(con, transfer_ids)
	else:
		rows = (
			by_ids(con, overlapping(con, query.family, query.start, query.end)) if query else list(con.execute(SELECT))
		)
	# Evidence dates/names must remain range-specific after cross-registry reconciliation.
	claims = defaultdict(list)
	entities = {normalize(r["name"]): r["entity"] for r in con.execute("SELECT name, entity FROM orgs")}
	ids = [r["id"] for r in rows]
	for offset in range(0, len(ids), 500):
		chunk = ids[offset : offset + 500]
		for c in con.execute(
			f"SELECT e.transfer_id, c.* FROM evidence e JOIN claims c ON c.id = e.claim_id "
			f"WHERE e.transfer_id IN ({','.join('?' * len(chunk))})",
			chunk,
		):
			claims[c["transfer_id"]].append(c)
	out = []
	for r in rows:
		res = Resource(r["family"], decode(r["range_start"]), decode(r["range_end"]))
		cs = [c for c in claims[r["id"]] if decode(c["range_start"]) <= res.end and decode(c["range_end"]) >= res.start]
		days = [r["date"], *(c["date"] for c in cs)]
		issues = []
		if min(days) != max(days):
			issues.append("report_date_disagreement")
		if r["route_conflict"]:
			issues.append("registry_disagreement")
		resolutions = []
		candidate_names = {c["dst_name"] for c in cs if c["dst_name"]}
		for side in ("src", "dst"):
			names, links = reconcile_names(cs, side, entities)
			resolutions.extend(links)
			if side == "dst":
				for link in links:
					candidate_names.discard(link.identifier)
					candidate_names.add(link.name)
			if len(names) > 1:
				issues.append(f"contradictory_{side}_names")
		out.append(
			Report(
				r["ref"],
				res,
				r["date"],
				r["timestamp"],
				r["src_entity"],
				r["dst_entity"],
				r["src_org"],
				r["dst_org"],
				r["src_name"],
				r["dst_name"],
				min(days),
				max(days),
				tuple(issues),
				tuple(sorted(candidate_names)),
				tuple(
					sorted(
						{
							str(Resource(c["family"], decode(c["orig_start"]), decode(c["orig_end"])))
							for c in cs
							if c["orig_start"] is not None
						}
					)
				),
				tuple(resolutions),
			)
		)
	return out


def intervals(items: list[Report], query: Resource | None = None):
	"""Yield (resource, covering reports). Runtime depends on endpoints and overlap depth."""
	families = {query.family} if query else {r.resource.family for r in items}
	for family in sorted(families):
		points = defaultdict(list)
		if query:
			points[query.start]
			points[query.end + 1]
		for i, r in enumerate(items):
			if r.resource.family != family:
				continue
			a, b = r.resource.start, r.resource.end
			if query:
				a, b = max(a, query.start), min(b, query.end)
			if a <= b:
				points[a].append((i, True))
				points[b + 1].append((i, False))
		active = set()
		previous = None
		for point in sorted(points):
			if previous is not None and previous < point and (active or query):
				yield Resource(family, previous, point - 1), [items[i] for i in sorted(active)]
			for i, add in points[point]:
				if add:
					active.add(i)
				else:
					active.remove(i)
			previous = point


def order_day(items: list[Report]) -> list[Report] | None:
	"""Unique topological order using meaningful UTC timestamps and inferred party links.

	A cycle or multiple possible orders remains ambiguous, even if an arbitrary sort
	would produce a plausible holder. Internal moves do not create self-dependencies.
	"""
	before = [set() for _ in items]
	for i, a in enumerate(items):
		for j, b in enumerate(items):
			if i == j:
				continue
			if a.last_day < b.first_day:
				before[j].add(i)
			if (
				a.first_day == a.last_day == b.first_day == b.last_day
				and a.timestamp
				and b.timestamp
				and a.timestamp < b.timestamp
			):
				before[j].add(i)
			if (
				not b.last_day < a.first_day
				and not (
					a.timestamp
					and b.timestamp
					and a.timestamp != b.timestamp
					and a.first_day == a.last_day == b.first_day == b.last_day
				)
				and a.src != a.dst
				and b.src != b.dst
				and a.dst
				and a.dst == b.src
				and b.dst != a.src
			):
				before[j].add(i)
	remaining, out = set(range(len(items))), []
	while remaining:
		ready = [i for i in remaining if not before[i] & remaining]
		if len(ready) != 1:
			return None
		i = ready[0]
		remaining.remove(i)
		out.append(items[i])
	return out


def date_batches(items: list[Report]):
	"""Chronological batches, each containing all transitively overlapping date windows."""
	# Overlapping report-date windows cannot silently be sorted by the lead registry date.
	batches = []
	last_day = ""
	for r in sorted(items, key=lambda r: (r.first_day, r.ref)):
		if not batches or r.first_day > last_day:
			batches.append([])
		batches[-1].append(r)
		last_day = max(last_day, r.last_day)
	return batches


def replay(items: list[Report], at: str | None = None) -> dict:
	"""Reconstruct one interval; unknown prehistory is never backfilled from a future source."""
	eligible = [r for r in items if at is None or r.first_day <= at]
	holder, holder_id, name, origin = None, None, None, None
	issues, refs, candidates = set(), [], set()
	seen = False
	for day in date_batches(eligible):
		ordered = order_day(day)
		uncertain = ordered is None or any(at and r.last_day > at for r in day)
		for r in day:
			issues.update(r.issues)
		if uncertain:
			issues.add("ambiguous_order" if ordered is None else "uncertain_transfer_date")
			for r in day:
				candidates.update(r.dst_candidates or ((r.dst_name,) if r.dst_name else ()))
			if name:
				candidates.add(name)
			holder, holder_id, name = None, None, None
			refs.extend(sorted(r.ref for r in day))
			seen = True
			continue
		for r in ordered:
			if not seen:
				origin = r.src_name
			elif holder is None or r.src is None:
				issues.add("unknown_intermediate_history")
			elif holder != r.src:
				issues.add("missing_intermediate_transfer")
			if r.src is None or r.dst is None:
				issues.add("missing_party")
			holder, holder_id, name = r.dst, r.dst_id, r.dst_name
			candidates = {name} if name else set()
			# Conflicting recipient claims cannot establish a unique inferred holder.
			if "contradictory_dst_names" in r.issues:
				holder, holder_id, name = None, None, None
				candidates = set(r.dst_candidates)
			refs.append(r.ref)
			seen = True
	return {
		"inferred_holder": name,
		"holder_entity": holder,
		"holder_id": holder_id,
		"first_recorded_source": origin,
		"candidate_holders": sorted(candidates),
		"status": "inferred" if name else "unknown",
		"issues": sorted(issues),
		"transfer_ids": refs,
		"original_block_metadata": sorted({b for r in eligible for b in r.original_blocks}),
		"identity_resolutions": public_resolutions(link for r in eligible for link in r.identity_resolutions),
		"prehistory": "unknown",
		"verified_registrant": False,
		"history_complete": False,
	}


def public(resource: Resource, state: dict) -> dict:
	return {
		"resource": str(resource),
		"family": FAMILY_NAMES[resource.family],
		"units": str(resource.size),
		**{k: v for k, v in state.items() if k not in ("holder_entity", "holder_id")},
	}


def totals(rows: list[dict]) -> dict:
	counts = defaultdict(int)
	for row in rows:
		counts[row["family"]] += int(row["units"])
	return {f: str(n) for f, n in sorted(counts.items())}


def coverage(con: sqlite3.Connection) -> list[dict]:
	available = {
		r["registry"]: dict(r)
		for r in con.execute("""SELECT n.registry, max(n.taken_at) AS newest_file,
            (SELECT min(date) FROM claims c WHERE c.registry = n.registry AND current) AS first_report,
            (SELECT max(date) FROM claims c WHERE c.registry = n.registry AND current) AS last_report
            FROM snapshots n GROUP BY n.registry ORDER BY n.registry""")
	}
	return [
		available.get(registry, {"registry": registry, "newest_file": None, "first_report": None, "last_report": None})
		| {"imported": registry in available}
		for registry in sorted(RIR_LABELS)
	]


def snapshot(con: sqlite3.Connection, query: Resource, at: str) -> dict:
	items = [r for r in reports(con, query) if r.first_day <= at]
	rows = [public(res, replay(rs, at)) for res, rs in intervals(items, query)]
	observations = []
	for layer in ("baseline", "current"):
		for r in registrations(con, layer, query):
			if r["as_of"][:10] <= at:
				observations.append({"layer": layer, **{k: v for k, v in r.items() if k != "range"}})
	return {
		"query": str(query),
		"at": at,
		"limitations": LIMITS,
		"registry_coverage": coverage(con),
		"segments": rows,
		"totals": totals(rows),
		"registration_observations": observations,
	}


def diff(con: sqlite3.Connection, query: Resource, start: str, end: str) -> dict:
	if start > end:
		raise ValueError("--from must not be later than --to")
	rows = []
	for res, rs in intervals([r for r in reports(con, query) if r.first_day <= end], query):
		a, b = replay(rs, start), replay(rs, end)
		# Include unchanged intervals: totals always conserve the entire query.
		rows.append(
			{
				"resource": str(res),
				"family": FAMILY_NAMES[res.family],
				"units": str(res.size),
				"before": public(res, a),
				"after": public(res, b),
				"holder_changed": (
					a["holder_entity"] != b["holder_entity"]
					if a["holder_entity"] is not None and b["holder_entity"] is not None
					else None
				),
				"evidence_changed": a != b,
			}
		)
	return {
		"query": str(query),
		"from": start,
		"to": end,
		"limitations": LIMITS,
		"registry_coverage": coverage(con),
		"segments": rows,
		"totals": totals(rows),
	}


def selected_reports(con: sqlite3.Connection, ids: set[int]) -> list[Report]:
	"""Select seeded space with the party index, then EVERY overlapping transfer via blocks.

	No graph traversal is required: every later split, merger or unrecorded-return claim
	needed for provenance intersects the original seed union. No transitive expansion
	outside that union is necessary.
	"""
	seeds = []
	values = sorted(ids)
	for offset in range(0, len(values), 500):
		chunk = values[offset : offset + 500]
		seeds.extend(
			con.execute(
				f"SELECT DISTINCT t.family, t.range_start, t.range_end FROM historical_parties p "
				f"JOIN transfers t ON t.id = p.transfer_id WHERE p.org_id IN ({','.join('?' * len(chunk))})",
				chunk,
			)
		)
	scope = defaultdict(list)
	for r in seeds:
		scope[r["family"]].append((decode(r["range_start"]), decode(r["range_end"])))
	needed = set()
	for family, ranges in scope.items():
		for a, b in merge(ranges):
			needed.update(overlapping(con, family, a, b))
	return reports(con, transfer_ids=sorted(needed))


def ancestor_names(items: list[Report], ids: set[int], at: str | None = None) -> list[str]:
	"""Union possible predecessors through the last receipt, without choosing an arbitrary order."""
	previous, result = set(), set()
	for batch in date_batches(items):
		ordered = order_day(batch)
		if ordered is None or any(at and r.last_day > at for r in batch):
			previous.update(r.src_name for r in batch if r.src_name)
			if any(r.dst_id in ids and r.src != r.dst for r in batch):
				result = previous.copy()
		else:
			for r in ordered:
				if r.src_name:
					previous.add(r.src_name)
				if r.dst_id in ids and r.src != r.dst:
					result = previous.copy()
	return sorted(result)


def organization(
	con: sqlite3.Connection, ids: set[int], command: str, at: str | None = None, *, targeted: bool = True
) -> dict:
	items = selected_reports(con, ids) if targeted else reports(con)
	items = [r for r in items if at is None or r.first_day <= at]
	names = {r["name"] for r in con.execute("SELECT id, name FROM orgs") if r["id"] in ids}
	rows = []
	for res, rs in intervals(items):
		eligible = [r for r in rs if at is None or r.first_day <= at]
		state = replay(eligible, at)
		if command == "portfolio":
			selected = state["holder_id"] in ids
			# Unknown final states are exposed separately as possible holdings.
			possible = not selected and state["status"] == "unknown" and bool(names & set(state["candidate_holders"]))
		elif command == "descendants":
			selected = any(r.src_id in ids and r.src != r.dst for r in eligible)
			possible = False
		else:
			selected = any(r.dst_id in ids and r.src != r.dst for r in eligible)
			possible = False
		if selected or possible:
			row = public(res, state)
			row["relationship"] = "possible_holding" if possible else command
			row["continuity"] = "uncertain" if state["issues"] else "reported_chain"
			if command == "ancestors":
				row["recorded_ancestors"] = ancestor_names(eligible, ids, at)
			rows.append(row)
	# Partition by holder for descendants, earliest recorded source for ancestors.
	groups = defaultdict(list)
	for row in rows:
		key = row["first_recorded_source"] if command == "ancestors" else row["inferred_holder"]
		groups[key].append(row)
	return {
		"at": at,
		"limitations": LIMITS,
		"registry_coverage": coverage(con),
		"segments": rows,
		"totals": totals([r for r in rows if r["relationship"] != "possible_holding"]),
		"possible_totals": totals([r for r in rows if r["relationship"] == "possible_holding"]),
		"organizations": [
			{
				"organization": k,
				"totals": totals([r for r in v if r["relationship"] != "possible_holding"]),
				"possible_totals": totals([r for r in v if r["relationship"] == "possible_holding"]),
			}
			for k, v in sorted(groups.items(), key=lambda p: p[0] or "")
		],
	}
