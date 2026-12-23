"""SQLite schema and range index.

Two layers:
  * Evidence: `snapshots` and `source_records` hold what registries published. Never derived.
  * Derived: everything else is rebuilt from the evidence by build.rebuild(), in one transaction.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from collections.abc import Iterable
from pathlib import Path

from .resources import BITS, encode, to_cidrs

SCHEMA_VERSION = 1

EVIDENCE_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;

-- HTTP validators for conditional requests, one row per URL.
CREATE TABLE IF NOT EXISTS downloads (
    url TEXT PRIMARY KEY, etag TEXT, last_modified TEXT, sha256 TEXT, checked_at TEXT
) WITHOUT ROWID;

-- One row per imported registry file. taken_at is when the registry produced it (UTC).
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY, registry TEXT NOT NULL, url TEXT NOT NULL, sha256 TEXT NOT NULL,
    taken_at TEXT NOT NULL, imported_at TEXT NOT NULL, record_count INTEGER NOT NULL,
    UNIQUE (registry, sha256)
);

-- Every distinct record a registry ever published, as published. A record is current when
-- last_seen equals the registry's newest snapshot; otherwise it was withdrawn or rewritten.
CREATE TABLE IF NOT EXISTS source_records (
    id INTEGER PRIMARY KEY, registry TEXT NOT NULL, record_hash TEXT NOT NULL,
    copies INTEGER NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    UNIQUE (registry, record_hash)
);

-- Address and ASN registrations from delegated statistics. layer 'current' or 'baseline'.
CREATE TABLE IF NOT EXISTS delegations (
    layer TEXT NOT NULL, family INTEGER NOT NULL, range_start NOT NULL, range_end NOT NULL,
    registry TEXT NOT NULL, country TEXT, date TEXT, status TEXT, holder TEXT, as_of TEXT NOT NULL,
    PRIMARY KEY (layer, family, range_start, registry)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS iana_blocks (
    octet INTEGER PRIMARY KEY, designation TEXT, date TEXT, status TEXT
);

CREATE TABLE IF NOT EXISTS rdap_cache (query TEXT PRIMARY KEY, fetched_at TEXT, body TEXT) WITHOUT ROWID;
"""

DERIVED_TABLES = ("historical_parties", "evidence", "successions", "segments", "blocks", "transfers", "claims", "orgs")

DERIVED_SCHEMA = """
-- Exact names as published. norm: case, accents, and punctuation folded. entity: curated group or norm.
CREATE TABLE orgs (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, norm TEXT NOT NULL,
    entity TEXT NOT NULL, label TEXT NOT NULL
);
CREATE INDEX orgs_entity ON orgs (entity);

-- One row per resource range per source record: what one registry says happened to one range.
CREATE TABLE claims (
    id INTEGER PRIMARY KEY, record_id INTEGER NOT NULL REFERENCES source_records (id),
    registry TEXT NOT NULL, family INTEGER NOT NULL, range_start NOT NULL, range_end NOT NULL,
    orig_start, orig_end, date TEXT NOT NULL, timestamp TEXT, type TEXT NOT NULL,
    src_rir TEXT NOT NULL, dst_rir TEXT NOT NULL, src_name TEXT, dst_name TEXT,
    src_country TEXT, dst_country TEXT, src_registered TEXT, current INTEGER NOT NULL
);
CREATE INDEX claims_record ON claims (record_id);
CREATE INDEX claims_withdrawn ON claims (family, range_start) WHERE current = 0;

-- Reconciled events: each real-world transfer of a range appears once.
CREATE TABLE transfers (
    id INTEGER PRIMARY KEY, ref TEXT NOT NULL UNIQUE,
    family INTEGER NOT NULL, range_start NOT NULL, range_end NOT NULL,
    addresses INTEGER,                 -- IPv4 only. IPv6 counts are not meaningful volumes
    orig_start, orig_end, date TEXT NOT NULL, timestamp TEXT, type TEXT NOT NULL,
    src_rir TEXT NOT NULL, dst_rir TEXT NOT NULL, inter_rir INTEGER NOT NULL,
    src_org INTEGER REFERENCES orgs (id), dst_org INTEGER REFERENCES orgs (id),
    src_country TEXT, dst_country TEXT, src_registered TEXT,
    reported_by TEXT NOT NULL,         -- single, both, sender, recipient
    route_conflict TEXT,               -- source registry according to the recipient, if it disagrees
    date_gap INTEGER,                  -- recipient date minus sender date, in days, when both report
    same_org INTEGER NOT NULL,         -- source and recipient are the same entity
    tag TEXT                           -- inferred label, currently only 'forfeiture'
);
CREATE INDEX transfers_date ON transfers (date);
CREATE INDEX transfers_src ON transfers (src_org, date);
CREATE INDEX transfers_dst ON transfers (dst_org, date);
CREATE INDEX transfers_size ON transfers (family, addresses);

CREATE TABLE evidence (
    transfer_id INTEGER NOT NULL REFERENCES transfers (id),
    claim_id INTEGER NOT NULL REFERENCES claims (id),
    PRIMARY KEY (transfer_id, claim_id)
) WITHOUT ROWID;

-- Include all reported names, not just chosen lead names: ambiguous candidates must be selectable.
CREATE TABLE historical_parties (
    org_id INTEGER NOT NULL, transfer_id INTEGER NOT NULL,
    PRIMARY KEY (org_id, transfer_id)
) WITHOUT ROWID;

-- Range index: every transfer decomposed into CIDR blocks. See overlapping().
CREATE TABLE blocks (
    family INTEGER NOT NULL, network NOT NULL, plen INTEGER NOT NULL, transfer_id INTEGER NOT NULL,
    PRIMARY KEY (family, network, plen, transfer_id)
) WITHOUT ROWID;

-- For each part of a transfer, the immediately preceding recorded transfer of the same space.
CREATE TABLE successions (
    prev_id INTEGER NOT NULL, next_id INTEGER NOT NULL, family INTEGER NOT NULL,
    range_start NOT NULL, range_end NOT NULL, days INTEGER NOT NULL,
    -- match: the earlier recipient is now the source. returned: the earlier source is the source again.
    -- gap: neither. unknown: a name is missing.
    link TEXT NOT NULL,
    PRIMARY KEY (next_id, range_start)
) WITHOUT ROWID;
CREATE INDEX successions_days ON successions (days);
CREATE INDEX successions_prev ON successions (prev_id);

-- Non-overlapping final state: last recorded transfer and number of changes of organization.
CREATE TABLE segments (
    family INTEGER NOT NULL, range_start NOT NULL, range_end NOT NULL,
    last_id INTEGER NOT NULL, changes INTEGER NOT NULL,
    PRIMARY KEY (family, range_start)
) WITHOUT ROWID;
CREATE INDEX segments_changes ON segments (changes);
CREATE INDEX segments_last ON segments (last_id);
"""


def data_dir() -> Path:
	if home := os.environ.get("IPSTORY_HOME"):
		return Path(home)
	if sys.platform == "win32":
		return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "ipstory"
	if sys.platform == "darwin":
		return Path.home() / "Library/Application Support/ipstory"
	return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "ipstory"


def connect(path: Path | str) -> sqlite3.Connection:
	if str(path) != ":memory:":
		Path(path).parent.mkdir(parents=True, exist_ok=True)
	con = sqlite3.connect(path, timeout=30, isolation_level=None)
	con.row_factory = sqlite3.Row
	con.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA cache_size=-65536;")
	version = con.execute("PRAGMA user_version").fetchone()[0]
	if version > SCHEMA_VERSION:
		raise RuntimeError(f"{path} was created by a newer ipstory (schema {version}).")
	if version < SCHEMA_VERSION:
		con.executescript(EVIDENCE_SCHEMA)
		reset_derived(con)
		con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
	return con


def reset_derived(con: sqlite3.Connection) -> None:
	"""Drop and recreate derived tables. Runs statement by statement to respect open transactions."""
	for table in DERIVED_TABLES:
		con.execute(f"DROP TABLE IF EXISTS {table}")
	for statement in DERIVED_SCHEMA.split(";"):
		if statement.strip():
			con.execute(statement)


def index_blocks(family: int, start: int, end: int) -> Iterable[tuple[int, int | bytes, int]]:
	for network, plen in to_cidrs(start, end, BITS[family]):
		yield family, encode(family, network), plen


def overlapping(con: sqlite3.Connection, family: int, start: int, end: int) -> list[int]:
	"""IDs of transfers sharing at least one address with an inclusive range.

	A CIDR block overlaps [start, end] only if it begins inside the range (one index range scan) or
	contains `start` (at most one block per prefix length, so at most 33 or 129 point lookups).
	Cost depends on the number of matches, not on table size.
	"""
	bits = BITS[family]
	found = {
		row[0]
		for row in con.execute(
			"SELECT transfer_id FROM blocks WHERE family = ? AND network BETWEEN ? AND ?",
			(family, encode(family, start), encode(family, end)),
		)
	}
	for plen in range(bits):
		network = start >> (bits - plen) << (bits - plen)
		if network != start:
			found.update(
				row[0]
				for row in con.execute(
					"SELECT transfer_id FROM blocks WHERE family = ? AND network = ? AND plen = ?",
					(family, encode(family, network), plen),
				)
			)
	return sorted(found)


def get_meta(con: sqlite3.Connection, key: str) -> str | None:
	row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
	return row[0] if row else None


def set_meta(con: sqlite3.Connection, key: str, value: str) -> None:
	con.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))
