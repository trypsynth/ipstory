"""Lossless summaries and screen-reader-friendly historical presentation."""

import json
from collections import defaultdict
from decimal import Decimal, localcontext

from .resources import Resource, parse_resource

FAMILIES = ("ipv4", "ipv6", "asn")
AMBIGUOUS = {"ambiguous_order", "uncertain_transfer_date", "contradictory_dst_names"}


def quantity(family: str, n: int) -> str:
	if family == "asn":
		return f"{n:,} AS {'number' if n == 1 else 'numbers'}"
	if family == "ipv4":
		return f"{n:,} IPv4 {'address' if n == 1 else 'addresses'}"
	if n < (1 << 64):
		return f"{n:,} IPv6 {'address' if n == 1 else 'addresses'}"
	large, remainder = divmod(n, 1 << 80)
	small, remainder = divmod(remainder, 1 << 64)
	parts = []
	if large:
		parts.append(f"{large:,} /48 {'prefix' if large == 1 else 'prefixes'}")
	if small:
		parts.append(f"{small:,} /64 {'prefix' if small == 1 else 'prefixes'}")
	if remainder:
		parts.append(f"{remainder:,} addresses")
	return "IPv6 address count equivalent to " + " plus ".join(parts)


def percentage(n: int, total: int) -> str:
	if not total:
		return "0.00"
	if 0 < n * 10000 < total:
		return "less than 0.01"
	with localcontext() as ctx:
		ctx.prec = 48
		return f"{Decimal(n) * 100 / Decimal(total):.2f}"


def summarize(data: dict, command: str, identities: dict[str, tuple[str, str]]) -> dict:
	"""Aggregate full-fidelity interval rows. Existing JSON/CSV rows remain untouched."""
	groups = defaultdict(list)
	labels = defaultdict(set)
	for row in data["segments"]:
		names = (
			[row["before"]["inferred_holder"], row["after"]["inferred_holder"]]
			if command == "diff"
			else [row["first_recorded_source"] if command == "ancestors" else row["inferred_holder"]]
		)
		for name in names:
			if name:
				entity, label = identities.get(name, (name, name))
				labels[entity].add(label)

	def identity(name):
		if not name:
			return None, None
		entity = identities.get(name, (name, name))[0]
		return entity, min(labels[entity])

	for row in data["segments"]:
		if command == "diff":
			a, b = identity(row["before"]["inferred_holder"]), identity(row["after"]["inferred_holder"])
			key = (row["family"], a[0], b[0], row["holder_changed"], row["evidence_changed"])
		else:
			name = row["first_recorded_source"] if command == "ancestors" else row["inferred_holder"]
			key = (row["family"], identity(name)[0], row.get("relationship") == "possible_holding")
		groups[key].append(row)
	families = []
	for family in FAMILIES:
		rows = [r for r in data["segments"] if r["family"] == family]
		if not rows:
			continue
		total = int(data["totals"].get(family, "0"))
		possible = int(data.get("possible_totals", {}).get(family, "0"))
		entries, organizations, unknown, ambiguous, uncertain = [], set(), 0, 0, 0
		unchanged, evidence_changed, changed = 0, 0, 0
		for key, items in groups.items():
			if key[0] != family:
				continue
			n = sum(int(r["units"]) for r in items)
			if command == "diff":
				a, b = identity(items[0]["before"]["inferred_holder"]), identity(items[0]["after"]["inferred_holder"])
				organizations.update(v[0] for v in (a, b) if v[0] is not None)
				entry = {"before": a[1], "after": b[1], "holder_changed": key[3], "evidence_changed": key[4]}
				if key[3] is False:
					unchanged += n
				if key[3] is True:
					changed += n
				if key[4]:
					evidence_changed += n
				unknown += n if a[0] is None or b[0] is None else 0
				issues = [set(r["before"]["issues"]) | set(r["after"]["issues"]) for r in items]
				ambiguous += sum(
					int(r["units"])
					for r, flags in zip(items, issues, strict=True)
					if (r["before"]["status"] == "unknown" or r["after"]["status"] == "unknown") and flags & AMBIGUOUS
				)
			else:
				field = "first_recorded_source" if command == "ancestors" else "inferred_holder"
				name = identity(items[0][field])
				if name[0] is not None:
					organizations.add(name[0])
				else:
					unknown += n
				entry = {
					"organization": name[1],
					"possible_holding": key[2],
					"published_names": sorted({r[field] for r in items if r[field]}),
				}
				issues = [set(r["issues"]) for r in items]
				ambiguous += sum(
					int(r["units"])
					for r, flags in zip(items, issues, strict=True)
					if (r[field] is None) and flags & AMBIGUOUS
				)
			flags_count = sum(int(r["units"]) for r, flags in zip(items, issues, strict=True) if flags)
			uncertain += flags_count
			entry.update(
				family=family,
				units=str(n),
				percentage=percentage(n, possible if entry.get("possible_holding") else total),
				uncertain_units=str(flags_count),
			)
			entries.append(entry)
		entries.sort(key=lambda e: (-int(e["units"]), json.dumps(e, sort_keys=True)))
		families.append(
			{
				"family": family,
				"total": str(total),
				"possible_total": str(possible),
				"organization_count": len(organizations),
				"unknown": str(unknown),
				"ambiguous": str(ambiguous),
				"uncertain": str(uncertain),
				"unchanged_holdings": str(unchanged),
				"changed_holdings": str(changed),
				"changed_evidence": str(evidence_changed),
				"groups": entries,
			}
		)
	return {"families": families}


def summary_lines(summary: dict, command: str, limit: int = 10, offset: int = 0) -> list[str]:
	lines = []
	all_groups = [g for f in summary["families"] for g in f["groups"]]
	page = all_groups[offset:][: limit or None]
	for family in summary["families"]:
		kind, total = family["family"], int(family["total"])
		count = family["organization_count"]
		lines.append(
			f"Total: {quantity(kind, total)}; {count:,} distinct named "
			f"{'organization' if count == 1 else 'organizations'}."
		)
		if int(family["possible_total"]):
			lines.append(f"Possible holdings, excluded from total: {quantity(kind, int(family['possible_total']))}.")
		if command == "diff":
			lines.append(f"Same inferred holder: {quantity(kind, int(family['unchanged_holdings']))}.")
			lines.append(f"Different inferred holders: {quantity(kind, int(family['changed_holdings']))}.")
			lines.append(
				f"Changed evidence: {quantity(kind, int(family['changed_evidence']))}; "
				"may overlap the holder categories."
			)
		if int(family["unknown"]):
			lines.append(
				f"Unknown {'at one or both endpoints' if command == 'diff' else 'attribution'}: "
				f"{quantity(kind, int(family['unknown']))}."
			)
		if int(family["ambiguous"]):
			lines.append(f"Unresolved ambiguity within unknown results: {quantity(kind, int(family['ambiguous']))}.")
		if int(family["uncertain"]):
			lines.append(f"Evidence qualifications affect {quantity(kind, int(family['uncertain']))}.")
	for g in page:
		if command == "diff":
			label = f"{g['before'] or 'Unknown'} to {g['after'] or 'Unknown'}"
			label += "; evidence changed" if g["evidence_changed"] else "; evidence unchanged"
		else:
			label = g["organization"] or "Unknown"
			if g["possible_holding"]:
				label += "; possible holding only"
		lines.append(f"{label}: {quantity(g['family'], int(g['units']))}; {g['percentage']} percent.")
	if not all_groups:
		lines.append("No recorded resources match this scope.")
	elif len(page) < len(all_groups):
		lines.append(f"Showing {len(page)} of {len(all_groups)} summary groups. Use --limit 0 for all summary groups.")
	return lines


def coalesce(rows: list[dict]) -> list[dict]:
	"""Merge presentation neighbors only when all state and provenance fields are equal."""

	def state(row):
		return {k: state(v) if isinstance(v, dict) else v for k, v in row.items() if k not in ("resource", "units")}

	out = []
	for row in rows:
		r = parse_resource(row["resource"])
		if out:
			prev = parse_resource(out[-1]["resource"])
			if prev.family == r.family and prev.end + 1 == r.start and state(out[-1]) == state(row):
				merged = Resource(r.family, prev.start, r.end)
				out[-1] = {**out[-1], "resource": str(merged), "units": str(merged.size)}
				for endpoint in ("before", "after"):
					if endpoint in out[-1]:
						out[-1][endpoint] = {**out[-1][endpoint], "resource": str(merged), "units": str(merged.size)}
				continue
		out.append(row.copy())
	return out
