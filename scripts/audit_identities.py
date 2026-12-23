"""Audit original paired transfer claims and their event-local identity interpretations, offline."""

import argparse
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from ipstory import historical
from ipstory.identity import IDENTIFIERS, reconcile_names
from ipstory.orgs import normalize
from ipstory.resources import Resource, decode
from ipstory.sources import RIR_LABELS


def audit(con):
	entities = {normalize(r["name"]): r["entity"] for r in con.execute("SELECT name, entity FROM orgs")}
	claims = defaultdict(list)
	for c in con.execute("SELECT e.transfer_id, c.* FROM evidence e JOIN claims c ON c.id = e.claim_id"):
		claims[c["transfer_id"]].append(c)
	counts = Counter()
	registries = {r: Counter() for r in RIR_LABELS}
	examples = defaultdict(list)
	before_events, after_events = set(), set()
	for t in con.execute("SELECT * FROM transfers ORDER BY ref"):
		cs = [c for c in claims[t["id"]] if c["range_start"] <= t["range_end"] and c["range_end"] >= t["range_start"]]
		for side in ("src", "dst"):
			names = {
				entities.get(normalize(c[f"{side}_name"]), normalize(c[f"{side}_name"]))
				for c in cs
				if c[f"{side}_name"]
			}
			if len(names) < 2:
				continue
			before_events.add(t["id"])
			counts[f"before_{side}"] += 1
			resolved, links = reconcile_names(cs, side, entities)
			if len(resolved) > 1:
				after_events.add(t["id"])
				counts[f"after_{side}"] += 1
				if any(p.fullmatch(c[f"{side}_name"] or "") for p in IDENTIFIERS.values() for c in cs):
					cause = "unresolved_identifier_shaped"
				elif side == "src" and any(
					c["src_name"] and c["dst_name"] and normalize(c["src_name"]) == normalize(c["dst_name"]) for c in cs
				):
					cause = "unresolved_source_equals_recipient"
				elif any("/" in (c[f"{side}_name"] or "") for c in cs):
					cause = "unresolved_slash_qualified_name"
				elif any(re.fullmatch(r"[A-Z][A-Z0-9-]*", c[f"{side}_name"] or "") for c in cs):
					cause = "unresolved_acronym_or_unstructured_identifier"
				else:
					cause = "unresolved_different_names"
			else:
				methods = {link.method for link in links}
				cause = "resolved_" + (next(iter(methods)) if len(methods) == 1 else "mixed_identifier_evidence")
			counts[f"{side}_{cause}"] += 1
			for registry in {c["registry"] for c in cs}:
				registries[registry][f"before_{side}"] += 1
				if len(resolved) > 1:
					registries[registry][f"after_{side}"] += 1
			if len(examples[cause]) < 4 or any(c[f"{side}_name"] == "AMAZO-4" for c in cs):
				examples[cause].append(
					{
						"ref": t["ref"],
						"side": side,
						"resource": str(Resource(t["family"], decode(t["range_start"]), decode(t["range_end"]))),
						"claims": [
							{k: c[k] for k in ("id", "record_id", "registry", "date", "src_name", "dst_name")}
							for c in cs
						],
						"resolutions": historical.public_resolutions(links),
					}
				)
	shapes = defaultdict(Counter)
	for r in con.execute("SELECT registry, raw_json FROM source_records"):
		data = json.loads(r["raw_json"])
		for side in ("source_organization", "recipient_organization"):
			shapes[r["registry"]][", ".join(sorted((data.get(side) or {}).keys())) or "empty"] += 1
	return {
		"counts": dict(counts),
		"before_events": len(before_events),
		"after_events": len(after_events),
		"registry_claim_incidence": {r: dict(v) for r, v in registries.items()},
		"raw_organization_field_shapes": {r: dict(v) for r, v in shapes.items()},
		"examples": dict(examples),
	}


def main():
	p = argparse.ArgumentParser(description=__doc__)
	p.add_argument("database", type=Path)
	p.add_argument("--output", type=Path)
	args = p.parse_args()
	con = sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)
	con.row_factory = sqlite3.Row
	result = audit(con)
	con.close()
	encoded = json.dumps(result, indent=2, ensure_ascii=False)
	if args.output:
		args.output.write_text(encoded, encoding="utf-8")
	print(json.dumps({k: v for k, v in result.items() if k != "examples"}, indent=2))


if __name__ == "__main__":
	main()
