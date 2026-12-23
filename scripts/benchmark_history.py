"""Offline benchmark against a read-only local database; optionally rebuild an in-memory copy.

Run: python scripts/benchmark_history.py PATH --rebuild --org IBM --resource 9/8
No registry records or named results are printed. Timings include serialization.
"""

import argparse
import json
import sqlite3
import time
from pathlib import Path

from ipstory import build, historical, queries
from ipstory.orgs import Directory
from ipstory.resources import parse_resource


def main():
	p = argparse.ArgumentParser(description=__doc__)
	p.add_argument("database", type=Path)
	p.add_argument("--rebuild", action="store_true")
	p.add_argument("--org", default="IBM")
	p.add_argument("--resource", default="9/8")
	p.add_argument("--repeat", type=int, default=3)
	args = p.parse_args()
	if args.repeat < 1:
		p.error("--repeat must be at least 1")
	con = sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True, isolation_level=None)
	con.row_factory = sqlite3.Row
	directory = Directory.load(args.database.parent / "organizations.toml")
	result = {"database_bytes": args.database.stat().st_size}
	if args.rebuild:
		copy = sqlite3.connect(":memory:", isolation_level=None)
		copy.row_factory = sqlite3.Row
		con.backup(copy)
		con.close()
		con = copy
		start = time.perf_counter()
		result["rebuilt_counts"] = build.rebuild(con, directory)
		result["rebuild_seconds"] = round(time.perf_counter() - start, 3)
	result["transfers"] = con.execute("SELECT count(*) FROM transfers").fetchone()[0]
	match = queries.find_orgs(con, directory, args.org)
	if not match.ids:
		p.error("organization has no published names in this database")
	query, ids = parse_resource(args.resource), set(match.ids)
	jobs = {
		"snapshot": lambda: historical.snapshot(con, query, "2024-12-31"),
		"diff": lambda: historical.diff(con, query, "2020-12-31", "2026-12-31"),
	}
	for command in ("descendants", "ancestors", "portfolio"):
		jobs[command] = lambda command=command: historical.organization(con, ids, command)
	result["commands"] = {}
	for name, run in jobs.items():
		times = []
		for _ in range(args.repeat):
			start = time.perf_counter()
			data = run()
			encoded = json.dumps(data)
			times.append(round(time.perf_counter() - start, 3))
		result["commands"][name] = {
			"seconds": times,
			"intervals": len(data["segments"]),
			"json_bytes": len(encoded.encode()),
		}
	con.close()
	print(json.dumps(result, indent=2))


if __name__ == "__main__":
	main()
