"""Event-local identifier interpretation; never global or fuzzy organization aliases."""

import re
from dataclasses import asdict, dataclass

from .orgs import normalize

IDENTIFIERS = {
	"arin": re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-(?:[0-9]+|Z)\Z"),
	"ripencc": re.compile(r"ORG-[A-Z0-9]+-RIPE\Z"),
	"apnic": re.compile(r"ORG-[A-Z0-9]+-AP\Z"),
}


@dataclass(frozen=True, slots=True)
class Resolution:
	side: str
	identifier: str
	name: str
	registry: str
	identifier_claim_id: int
	name_claim_id: int
	identifier_record_id: int
	name_record_id: int
	method: str = "matched_party_identifier"


def reconcile_names(claims, side: str, entities: dict[str, str]):
	"""Use matched party slots and an own-registry named claim, not identifier shape alone.

	Bare identifiers need an unpublished country; explicit annotations need an exact named match. Conflicting
	registry routes or own-registry names prevent resolution. All original claims survive.
	This is a contextual inference about the paired reports, not proof of a global alias.
	"""

	def entity(name):
		return entities.get(normalize(name), normalize(name))

	named = [c for c in claims if c[f"{side}_name"]]
	keys = {entity(c[f"{side}_name"]) for c in named}
	if len(keys) < 2:
		return keys, ()
	routes = {(c["src_rir"], c["dst_rir"]) for c in claims}
	if len(routes) != 1:
		return keys, ()
	registry = next(iter(routes))[0 if side == "src" else 1]
	pattern = IDENTIFIERS.get(registry)
	if pattern is None:
		return keys, ()
	authority = [c for c in named if c["registry"] == registry and not pattern.fullmatch(c[f"{side}_name"])]
	if len({entity(c[f"{side}_name"]) for c in authority}) != 1:
		return keys, ()
	lead = min(authority, key=lambda c: (c[f"{side}_name"], c["id"]))
	target = entity(lead[f"{side}_name"])
	resolved, resolutions = set(), []
	for c in named:
		name = c[f"{side}_name"]
		method = None
		annotated = re.fullmatch(r"(.+) \[([^\[\]]+)\]", name)
		legal_name = re.fullmatch(r".+ \(legal name (.+)\)", name)
		if c["registry"] != registry:
			if annotated and pattern.fullmatch(annotated[2]) and entity(annotated[1]) == target:
				method = "explicit_identifier_annotation"
			elif legal_name and entity(legal_name[1]) == target:
				method = "explicit_legal_name"
			elif pattern.fullmatch(name) and c[f"{side}_country"] is None:
				method = "matched_party_identifier"
		if method:
			resolved.add(target)
			resolutions.append(
				Resolution(
					side,
					name,
					lead[f"{side}_name"],
					registry,
					c["id"],
					lead["id"],
					c["record_id"],
					lead["record_id"],
					method=method,
				)
			)
		else:
			resolved.add(entity(name))
	return resolved, tuple(resolutions)


def public_resolutions(items):
	return [
		asdict(r)
		for r in sorted(
			set(items), key=lambda r: (r.side, r.identifier, r.name, r.identifier_claim_id, r.name_claim_id, r.method)
		)
	]
