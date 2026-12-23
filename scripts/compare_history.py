"""Compare targeted and full-scan reconstruction exactly on a local SQLite backup."""

import argparse
import json
import sqlite3
import time
from pathlib import Path

from ipstory import historical, queries
from ipstory.orgs import Directory


def main():
	p = argparse.ArgumentParser(description=__doc__)
	p.add_argument("database", type=Path)
	p.add_argument("organizations", nargs="*", default=["IBM", "Amazon", "US Marshals Service"])
	args = p.parse_args()
	con = sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)
	con.row_factory = sqlite3.Row
	directory = Directory.load(args.database.parent / "organizations.toml")
	for organization in args.organizations:
		ids = set(queries.find_orgs(con, directory, organization).ids)
		if not ids:
			p.error(f"no names matched {organization!r}")
		for command in ("descendants", "ancestors", "portfolio"):
			start = time.perf_counter()
			full = historical.organization(con, ids, command, targeted=False)
			full_time = time.perf_counter() - start
			start = time.perf_counter()
			targeted = historical.organization(con, ids, command)
			targeted_time = time.perf_counter() - start
			if full != targeted:
				raise AssertionError(f"targeted reconstruction differs: {organization}, {command}")
			print(
				json.dumps(
					{
						"organization": organization,
						"command": command,
						"equal": True,
						"full_seconds": full_time,
						"targeted_seconds": targeted_time,
						"intervals": len(full["segments"]),
					}
				),
				flush=True,
			)
	con.close()


if __name__ == "__main__":
	main()
