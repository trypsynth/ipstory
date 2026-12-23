"""Importing registry files into the evidence tables. Every import is idempotent."""

from __future__ import annotations

import bz2
import gzip
import hashlib
import json
import sqlite3
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import sources
from .fetch import FetchError, Response, cached, fetch
from .resources import encode

Report = Callable[[str], None]


def utc_now() -> str:
	return datetime.now(UTC).isoformat(timespec="seconds")


def import_snapshot(
	con: sqlite3.Connection, registry: str, body: bytes, url: str, taken_at: str, *, force: bool = False
) -> str | None:
	"""Merge one transfer log and return a one-line summary.

	Works for old and new files in any order: each record remembers the first and last snapshot
	that contained it. Returns None if this exact file was already imported.
	"""
	digest = hashlib.sha256(body).hexdigest()
	known = con.execute(
		"SELECT id, taken_at FROM snapshots WHERE registry = ? AND sha256 = ?", (registry, digest)
	).fetchone()
	if known and known["taken_at"] >= taken_at:
		return None
	_, records = sources.load_transfer_file(body)
	newest = con.execute(
		"SELECT taken_at, record_count FROM snapshots WHERE registry = ? ORDER BY taken_at DESC LIMIT 1",
		(registry,),
	).fetchone()
	if newest and taken_at > newest["taken_at"] and len(records) < newest["record_count"] // 2 and not force:
		raise sources.FormatError(
			f"new file has {len(records)} records, the previous one had {newest['record_count']}; "
			"refusing a file that shrank by more than half (use --force to accept it)"
		)
	# Hash with sorted keys: AFRINIC reorders keys at random between files.
	raw: dict[str, str] = {}
	copies: Counter[str] = Counter()
	unreadable = 0
	for record in records:
		try:
			for _ in sources.parse_transfer(registry, record):
				pass
		except sources.UNREADABLE:
			unreadable += 1  # Still stored below, so a later version may be able to use it.
		key = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
		raw.setdefault(key, json.dumps(record, ensure_ascii=False))
		copies[key] += 1
	if unreadable * 100 > len(records):
		raise sources.FormatError(f"{unreadable} of {len(records)} records are unreadable; has the format changed?")
	existing = {r[0] for r in con.execute("SELECT record_hash FROM source_records WHERE registry = ?", (registry,))}
	con.execute("BEGIN IMMEDIATE")
	try:
		con.executemany(
			"""INSERT INTO source_records (registry, record_hash, copies, first_seen, last_seen, raw_json)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (registry, record_hash) DO UPDATE SET
                 copies = CASE WHEN excluded.last_seen >= last_seen THEN excluded.copies ELSE copies END,
                 first_seen = min(first_seen, excluded.first_seen),
                 last_seen = max(last_seen, excluded.last_seen)""",
			((registry, key, copies[key], taken_at, taken_at, text) for key, text in raw.items()),
		)
		con.execute(
			"""INSERT INTO snapshots (registry, url, sha256, taken_at, imported_at, record_count)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (registry, sha256) DO UPDATE SET taken_at = excluded.taken_at""",
			(registry, url, digest, taken_at, utc_now(), len(records)),
		)
		con.execute("COMMIT")
	except BaseException:
		con.execute("ROLLBACK")
		raise
	summary = f"{len(records):,} records, {len(raw.keys() - existing):,} new to this database"
	return summary + (f", {unreadable:,} unreadable and skipped." if unreadable else ".")


def import_delegated(con: sqlite3.Connection, layer: str, body: bytes, as_of: str, registry: str | None = None) -> int:
	rows = [
		(layer, r.family, encode(r.family, r.start), encode(r.family, r.end), reg, cc, date, status, holder, as_of)
		for r, reg, cc, date, status, holder in sources.parse_delegated(body)
		if registry is None or reg == registry
	]
	if not rows:
		raise sources.FormatError("delegated statistics file contains no usable records")
	con.execute("BEGIN IMMEDIATE")
	try:
		if registry:
			con.execute("DELETE FROM delegations WHERE layer = ? AND registry = ?", (layer, registry))
		else:
			con.execute("DELETE FROM delegations WHERE layer = ?", (layer,))
		con.executemany("INSERT OR REPLACE INTO delegations VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
		con.execute("COMMIT")
	except BaseException:
		con.execute("ROLLBACK")
		raise
	return len(rows)


def _conditional(con: sqlite3.Connection, url: str, force: bool) -> dict:
	row = con.execute("SELECT etag, last_modified FROM downloads WHERE url = ?", (url,)).fetchone()
	return {} if force or not row else {"etag": row["etag"], "last_modified": row["last_modified"]}


def _taken_at(reply: Response, body: bytes) -> str:
	"""When the registry wrote the file: Last-Modified, else the file's own date, else now."""
	if reply.last_modified:
		try:
			return parsedate_to_datetime(reply.last_modified).astimezone(UTC).isoformat()
		except ValueError:
			pass
	produced, _ = sources.load_transfer_file(body)
	return (produced or datetime.now(UTC)).isoformat(timespec="seconds")


def update(con: sqlite3.Connection, say: Report, *, force: bool = False) -> tuple[bool, list[str]]:
	"""Download whatever changed. Returns (evidence changed, error messages).

	Sources are independent: one registry being down never blocks or damages the others.
	"""
	jobs = {name: url for name, url in sources.TRANSFER_URLS.items()}
	jobs |= {"delegated statistics": sources.DELEGATED_URL, "IANA address registry": sources.IANA_URL}
	changed, errors = False, []
	say(f"Checking {len(jobs)} sources. A first download is about 130 megabytes.")
	with ThreadPoolExecutor(max_workers=len(jobs)) as pool:
		pending = {pool.submit(fetch, url, **_conditional(con, url, force)): name for name, url in jobs.items()}
		for done in as_completed(pending):
			name = pending[done]
			url, label = jobs[name], sources.RIR_LABELS.get(name, name)
			try:
				reply = done.result()
				if reply.body is None:
					say(f"{label}: not modified since the last update.")
				elif name in sources.TRANSFER_URLS:
					result = import_snapshot(con, name, reply.body, url, _taken_at(reply, reply.body), force=force)
					if result is None:
						say(f"{label}: file already imported.")
					else:
						changed = True
						say(f"{label}: {result}")
				elif name == "IANA address registry":
					rows = list(sources.parse_iana(reply.body))
					con.executemany("INSERT OR REPLACE INTO iana_blocks VALUES (?,?,?,?)", rows)
					say(f"{label}: {len(rows)} /8 blocks.")
				else:
					as_of = _delegated_date(reply.body)
					count = import_delegated(con, "current", reply.body, as_of)
					say(f"{label}: {count:,} registrations as of {as_of}.")
				if reply.body is not None:
					con.execute(
						"INSERT OR REPLACE INTO downloads VALUES (?,?,?,?,?)",
						(url, reply.etag, reply.last_modified, reply.sha256, utc_now()),
					)
			except (FetchError, ValueError, KeyError) as exc:
				errors.append(f"{label}: {exc}")
				say(f"{label}: failed, keeping existing data. {exc}")
	return changed, errors


def _delegated_date(body: bytes) -> str:
	header = body.split(b"\n", 1)[0].decode("ascii", "replace").split("|")
	stamp = header[2] if len(header) > 2 else ""
	if len(stamp) == 8 and stamp.isdigit():
		return f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
	return datetime.fromtimestamp(int(stamp), UTC).date().isoformat()  # RIPE NCC used Unix time


def import_history(con: sqlite3.Connection, cache: Path, say: Report) -> tuple[bool, list[str]]:
	"""Import one archived transfer log per registry per past year, plus early delegation files.

	Year-end files are enough to recover records that were later withdrawn or rewritten without
	downloading thousands of nearly identical daily copies.
	"""
	changed, errors = False, []
	latest = {k: u.rsplit("/", 1)[0] for k, u in sources.TRANSFER_URLS.items()}
	have = {r[0] for r in con.execute("SELECT url FROM snapshots")}

	def last_of_year(registry: str, year: int) -> tuple[str, str, bytes] | None:
		folder = f"{latest[registry]}/{year}/"
		# One stable URL per finished year, so remember the listing as well as the file.
		files = sources.archive_files(cached(folder, cache / f"{registry}-{year}").decode("utf-8", "replace"))
		if not files:
			return None
		stamp, name = files[-1]
		taken = datetime.strptime(stamp, "%Y%m%dT%H%M%S").replace(tzinfo=UTC).isoformat()
		return folder + name, taken, b"" if folder + name in have else cached(folder + name, cache)

	years = [(r, y) for r, first in sources.ARCHIVE_START.items() for y in range(first, datetime.now(UTC).year)]
	say(f"Checking {len(years)} year-end archives. RIPE NCC publishes no archive.")
	with ThreadPoolExecutor(max_workers=6) as pool:
		pending = {pool.submit(last_of_year, *job): job for job in years}
		for done in as_completed(pending):
			registry, year = pending[done]
			label = f"{sources.RIR_LABELS[registry]} {year}"
			try:
				found = done.result()
				if found is None:
					say(f"{label}: no archived files.")
				elif not found[2]:
					say(f"{label}: already imported.")
				else:
					result = import_snapshot(con, registry, found[2], found[0], found[1])
					if result:
						changed = True
						say(f"{label}: {result}")
			except (FetchError, ValueError, KeyError) as exc:
				errors.append(f"{label}: {exc}")
				say(f"{label}: failed. {exc}")
	for registry, url in sources.BASELINE_URLS.items():
		label = f"{sources.RIR_LABELS[registry]} early registrations"
		try:
			body = cached(url, cache)
			body = bz2.decompress(body) if url.endswith(".bz2") else gzip.decompress(body)
			as_of = _delegated_date(body)
			count = import_delegated(con, "baseline", body, as_of, registry)
			say(f"{label}: {count:,} registrations as of {as_of}.")
		except (FetchError, OSError, ValueError) as exc:
			errors.append(f"{label}: {exc}")
			say(f"{label}: failed. {exc}")
	return changed, errors
