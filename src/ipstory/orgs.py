"""Organization names: folding for search, and curated groups.

Names are never merged by similarity. Two names are treated as the same organization only when
they fold to the same text (case, accents, punctuation, and the spelling of legal forms such as
"Limited"/"Ltd") or when a group file lists both explicitly.
"""

from __future__ import annotations

import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from importlib import resources
from pathlib import Path

# Spelling variants of one legal form. Different forms (LLC versus Inc) stay different.
_LEGAL = {
	"incorporated": "inc",
	"corporation": "corp",
	"company": "co",
	"limited": "ltd",
	"ltda": "ltda",
	"l l c": "llc",
	"l t d": "ltd",
	"l p": "lp",
	"l l p": "llp",
	"p l c": "plc",
	"s a": "sa",
	"s l": "sl",
	"s r l": "srl",
	"s r o": "sro",
	"s p a": "spa",
	"s a s": "sas",
	"s a r l": "sarl",
	"b v": "bv",
	"n v": "nv",
	"a s": "as",
	"a b": "ab",
	"m b h": "mbh",
	"pty limited": "pty ltd",
	"private limited": "pvt ltd",
	"pte limited": "pte ltd",
}
_LEGAL_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, _LEGAL), key=len, reverse=True)) + r")$")

_FORFEITURE_RE = re.compile(r"\bmarshals service\b|\busms\b|\bforfeiture\b")
_UNIVERSITY_RE = re.compile(
	r"\b(universit\w*|universidad\w*|universidade\w*|univ|uni|college|colleges|hochschule|"
	r"institute of technology|polytechnic\w*|ecole polytechnique)\b"
)


@lru_cache(maxsize=200_000)
def normalize(name: str) -> str:
	text = unicodedata.normalize("NFKD", name).casefold()
	text = "".join(c for c in text if not unicodedata.combining(c))
	text = re.sub(r"['\u2019`]", "", text).replace("&", " and ")
	text = " ".join(re.sub(r"[\W_]+", " ", text).split())
	text = _LEGAL_RE.sub(lambda m: _LEGAL[m[1]], text)
	return text or name.strip().casefold()


def forfeiture_name(name: str | None) -> bool:
	return bool(name and _FORFEITURE_RE.search(normalize(name)))


def looks_like_university(name: str) -> bool:
	"""Name-based heuristic; it misses e.g. 'MIT' and may catch university-owned companies."""
	return bool(_UNIVERSITY_RE.search(normalize(name)))


@dataclass(slots=True)
class Group:
	name: str
	search: list[str]
	members: dict[str, str]  # published name -> relation
	note: str = ""
	context: list[dict] = field(default_factory=list)

	@property
	def key(self) -> str:
		return "group:" + normalize(self.name)


class Directory:
	"""Curated organization groups, from the packaged file plus the user's own file."""

	def __init__(self, groups: list[Group]):
		self.groups = groups
		self.by_member: dict[str, Group] = {}
		self.by_search: dict[str, Group] = {}
		for group in groups:
			for member in group.members:
				other = self.by_member.setdefault(normalize(member), group)
				if other is not group:
					raise ValueError(f"{member!r} is listed in both {other.name!r} and {group.name!r}")
			for term in (group.name, *group.search):
				self.by_search[normalize(term)] = group

	@classmethod
	def load(cls, user_file: Path | None = None) -> Directory:
		texts = [resources.files("ipstory").joinpath("data/organizations.toml").read_text("utf-8")]
		if user_file and user_file.exists():
			texts.append(user_file.read_text("utf-8"))
		merged: dict[str, Group] = {}
		for text in texts:
			for item in tomllib.loads(text).get("group", []):
				group = Group(
					item["name"],
					item.get("search", []),
					{m["name"]: m.get("relation", "same") for m in item.get("members", [])},
					item.get("note", ""),
					item.get("context", []),
				)
				merged[normalize(group.name)] = group  # A user group replaces the packaged one.
		return cls(list(merged.values()))

	def entity(self, name: str) -> tuple[str, str]:
		"""(stable key, display label) for a published name."""
		norm = normalize(name)
		if group := self.by_member.get(norm):
			return group.key, group.name
		return norm, name

	def find(self, query: str) -> Group | None:
		norm = normalize(query)
		return self.by_search.get(norm) or self.by_member.get(norm)

	def by_key(self, key: str) -> Group | None:
		return next((g for g in self.groups if g.key == key), None)
