"""Measure one historical query in a fresh process, including peak process memory.

Use a workspace SQLite backup. --module can load a saved baseline historical.py.
"""

import argparse
import ctypes
import importlib.util
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

from ipstory import historical, queries
from ipstory.orgs import Directory
from ipstory.resources import parse_resource


def peak_bytes():
	if os.name != "nt":
		import resource

		return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
	from ctypes import wintypes

	class Counters(ctypes.Structure):
		_fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
			(name, ctypes.c_size_t)
			for name in (
				"PeakWorkingSetSize",
				"WorkingSetSize",
				"QuotaPeakPagedPoolUsage",
				"QuotaPagedPoolUsage",
				"QuotaPeakNonPagedPoolUsage",
				"QuotaNonPagedPoolUsage",
				"PagefileUsage",
				"PeakPagefileUsage",
			)
		]

	counters = Counters()
	counters.cb = ctypes.sizeof(counters)
	process = ctypes.windll.kernel32.GetCurrentProcess
	process.restype = wintypes.HANDLE
	measure = ctypes.windll.psapi.GetProcessMemoryInfo
	measure.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
	measure.restype = wintypes.BOOL
	if not measure(process(), ctypes.byref(counters), counters.cb):
		raise ctypes.WinError()
	return counters.PeakWorkingSetSize


def main():
	p = argparse.ArgumentParser(description=__doc__)
	p.add_argument("database", type=Path)
	p.add_argument("command", choices=["descendants", "ancestors", "portfolio", "snapshot", "diff"])
	p.add_argument("query")
	p.add_argument("--module", type=Path)
	p.add_argument("--save", type=Path)
	p.add_argument("--full-scan", action="store_true", help="use current engine without targeted selection")
	args = p.parse_args()
	engine = historical
	if args.module:
		spec = importlib.util.spec_from_file_location("ipstory._baseline_history", args.module)
		engine = importlib.util.module_from_spec(spec)
		sys.modules[spec.name] = engine
		spec.loader.exec_module(engine)
	con = sqlite3.connect(args.database.resolve().as_uri() + "?mode=ro", uri=True)
	con.row_factory = sqlite3.Row
	directory = Directory.load(args.database.parent / "organizations.toml")
	match = queries.find_orgs(con, directory, args.query) if args.command not in ("snapshot", "diff") else None
	start = time.perf_counter()
	if args.command == "snapshot":
		data = engine.snapshot(con, parse_resource(args.query), "2024-12-31")
	elif args.command == "diff":
		data = engine.diff(con, parse_resource(args.query), "2020-12-31", "2026-12-31")
	else:
		data = engine.organization(con, set(match.ids), args.command, **({"targeted": False} if args.full_scan else {}))
	encoded = json.dumps(data, ensure_ascii=False)
	measurement = {
		"command": args.command,
		"query": args.query,
		"seconds": time.perf_counter() - start,
		"peak_process_bytes": peak_bytes(),
		"intervals": len(data["segments"]),
		"json_bytes": len(encoded.encode()),
		"totals": data["totals"],
	}
	if args.save:
		args.save.write_text(encoded, encoding="utf-8")
	print(json.dumps(measurement))
	con.close()


if __name__ == "__main__":
	main()
