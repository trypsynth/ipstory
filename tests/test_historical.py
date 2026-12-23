"""Invented history only. Enumeration is confined to the small reference model here."""

import csv
import io
import json
import random
from dataclasses import replace
from datetime import date, timedelta
from itertools import permutations

import pytest
from sample_data import record
from test_build import claim, events

from ipstory import build, cli, db, ingest, queries
from ipstory import historical as h
from ipstory.orgs import Directory
from ipstory.resources import ASN, IPV4, IPV6, Resource, encode, parse_resource


def report(a, b, day, src, dst, *, family=IPV4, ref=None, timestamp=None):
	return h.Report(
		ref or f"{day}-{a}-{b}-{src}-{dst}",
		Resource(family, a, b),
		day,
		timestamp,
		src,
		dst,
		ord(src) if src else None,
		ord(dst) if dst else None,
		src,
		dst,
		day,
		day,
	)


def load(con, items):
	data = []
	for r in items:
		x = record(r.timestamp or r.day, r.src_name, r.dst_name)
		key = {IPV4: "ip4nets", IPV6: "ip6nets", ASN: "asns"}[r.resource.family]
		if r.resource.family == ASN:
			block = {"start": r.resource.start, "end": r.resource.end}
		else:
			from ipstory.resources import format_ip

			block = {
				"start_address": format_ip(r.resource.family, r.resource.start),
				"end_address": format_ip(r.resource.family, r.resource.end),
			}
		x[key] = {"transfer_set": [block]}
		data.append(x)
	ingest.import_snapshot(con, "arin", json.dumps({"transfers": data}).encode(), "invented", "2030-01-01")
	build.rebuild(con, Directory([]))
	db.set_meta(con, "build_version", build.BUILD_VERSION)


def expanded(rows):
	result = {}
	for row in rows:
		r = parse_resource(row["resource"])
		assert int(row["units"]) == r.size
		for x in range(r.start, r.end + 1):
			assert x not in result, "overlapping output intervals"
			result[x] = row
	return result


def ids(con, name):
	return {r[0] for r in con.execute("SELECT id FROM orgs WHERE name = ?", (name,))}


def test_nested_descendants_and_return(empty):
	base = parse_resource("10.0.0.0/16")
	load(
		empty,
		[
			report(base.start, base.end, "2000-01-01", "A", "B"),
			report(base.start, base.start + (1 << 14) - 1, "2001-01-01", "B", "C"),
			report(base.start, base.start + (1 << 12) - 1, "2002-01-01", "C", "D"),
			report(base.start, base.start + 1023, "2003-01-01", "D", "A"),
		],
	)
	x = h.organization(empty, ids(empty, "A"), "descendants")
	assert x["totals"] == {"ipv4": "65536"}
	assert {g["organization"]: g["totals"]["ipv4"] for g in x["organizations"]} == {
		"A": "1024",
		"B": "49152",
		"C": "12288",
		"D": "3072",
	}
	assert len(expanded(x["segments"])) == base.size
	anc = h.organization(empty, ids(empty, "D"), "ancestors")
	assert anc["totals"] == {"ipv4": "4096"}
	assert all(r["first_recorded_source"] == "A" for r in anc["segments"])
	assert all({"A", "B", "C"} <= set(r["recorded_ancestors"]) for r in anc["segments"])
	assert h.organization(empty, ids(empty, "B"), "portfolio")["totals"] == {"ipv4": "49152"}


def test_unknown_prehistory_and_future_sources(empty):
	load(empty, [report(0, 15, "2020-01-01", "A", "B")])
	x = h.snapshot(empty, Resource(IPV4, 0, 31), "2019-12-31")
	assert x["totals"] == {"ipv4": "32"}
	assert all(r["status"] == "unknown" and r["first_recorded_source"] is None for r in x["segments"])
	assert h.organization(empty, ids(empty, "A"), "portfolio")["totals"] == {}
	assert h.organization(empty, ids(empty, "B"), "portfolio", "2019-12-31")["segments"] == []


def test_gaps_do_not_erase_geographic_provenance(empty):
	load(
		empty,
		[
			report(0, 15, "2000-01-01", "A", "B"),
			report(4, 7, "2001-01-01", "X", "C"),
			report(5, 6, "2002-01-01", "C", "A"),
		],
	)
	x = h.organization(empty, ids(empty, "A"), "descendants")
	assert x["totals"] == {"ipv4": "16"}
	pieces = expanded(x["segments"])
	assert pieces[4]["inferred_holder"] == "C"
	assert pieces[5]["inferred_holder"] == "A"
	assert pieces[4]["continuity"] == "uncertain"
	assert "missing_intermediate_transfer" in pieces[5]["issues"]
	assert pieces[0]["issues"] == []


def test_same_day_chain_ambiguity_cycles_and_timestamps():
	a = report(0, 15, "2000-01-01", "A", "B")
	b = report(0, 15, "2000-01-01", "B", "C")
	for order in permutations([a, b]):
		assert h.replay(list(order))["inferred_holder"] == "C"
	c = report(0, 15, "2000-01-01", "C", "A")
	for order in permutations([a, b, c]):
		assert h.replay(list(order))["status"] == "unknown"
	x = h.replay([a, replace(b, src="X", src_name="X")])
	assert x["inferred_holder"] is None
	assert x["candidate_holders"] == ["B", "C"]
	assert "ambiguous_order" in x["issues"]
	timed = [replace(r, timestamp=f"2000-01-01T{n:02d}:00:00+00:00") for n, r in enumerate([a, b, c])]
	assert h.replay(timed)["inferred_holder"] == "A"
	# Conflicting timestamps override a guessed name link and expose the discontinuity.
	x = h.replay([replace(a, timestamp="2000-01-01T12:00:00+00:00"), replace(b, timestamp="2000-01-01T10:00:00+00:00")])
	assert x["inferred_holder"] == "B" and "missing_intermediate_transfer" in x["issues"]


def test_date_windows_and_later_resolution():
	a = replace(report(0, 15, "2000-01-01", "A", "B"), last_day="2000-01-15", issues=("report_date_disagreement",))
	assert h.replay([a], "1999-12-31")["transfer_ids"] == []
	assert h.replay([a], "2000-01-07")["status"] == "unknown"
	assert h.replay([a], "2000-01-15")["inferred_holder"] == "B"
	b = report(0, 15, "2000-01-10", "X", "C")
	assert h.replay([a, b])["status"] == "unknown"
	c = report(0, 15, "2001-01-01", "C", "D")
	x = h.replay([a, b, c])
	assert x["inferred_holder"] == "D" and "ambiguous_order" in x["issues"]


def test_cross_registry_split_recipient_names_and_partial_coverage():
	x = events(
		("arin", claim("10.0.0.0/20", "2020-01-01", "A", None, dst_rir="ripencc")),
		("ripencc", claim("10.0.0.0/22", "2020-01-01", None, "B", dst_rir="ripencc")),
		("ripencc", claim("10.0.4.0/22", "2020-01-01", None, "C", dst_rir="ripencc")),
	)
	assert [(str(e.resource), e.dst_name, e.reported_by) for e in x] == [
		("10.0.0.0/22", "B", "both"),
		("10.0.4.0/22", "C", "both"),
		("10.0.8.0/21", None, "sender"),
	]
	assert sum(e.resource.size for e in x) == 4096


def test_overlapping_duplicate_reports_and_distinct_timestamps():
	a = claim("10.0.0.0-10.0.0.7", "2020-01-01", "A", "B")
	b = claim("10.0.0.4-10.0.0.15", "2020-01-01", "A", "B")
	assert [e.resource.size for e in events(("arin", a), ("arin", b))] == [16]
	a.timestamp, b.timestamp = "2020-01-01T10:00:00+00:00", "2020-01-01T12:00:00+00:00"
	assert len(events(("arin", a), ("arin", b))) == 2


def test_many_same_day_references_terminate_and_are_unique():
	used = set()
	for minute in range(80):
		c = claim("10.0.0.0/24", "2020-01-01", "A", "B")
		c.timestamp = f"2020-01-01T10:{minute // 60:02d}:{minute % 60:02d}+00:00"
		e = build.Event(c.resource, c, [(minute + 1, c)])
		build._reference(e, used)
	assert len(used) == 80


def test_contradictory_claims_preserve_candidates(empty):
	load(empty, [report(0, 15, "2020-01-01", "A", "B")])
	# Inject an invented contradictory report attached to the same reconciled event.
	empty.execute("INSERT INTO orgs VALUES (999, 'C', 'c', 'c', 'C')")
	empty.execute(
		"INSERT INTO claims SELECT 999, record_id, 'ripencc', family, range_start, range_end, "
		"orig_start, orig_end, date, timestamp, type, src_rir, dst_rir, src_name, 'C', "
		"src_country, dst_country, src_registered, current FROM claims LIMIT 1"
	)
	empty.execute("INSERT INTO evidence VALUES (1, 999)")
	empty.execute("INSERT INTO historical_parties VALUES (999, 1)")
	x = h.snapshot(empty, Resource(IPV4, 0, 15), "2020-01-01")["segments"][0]
	assert x["status"] == "unknown" and x["candidate_holders"] == ["B", "C"]
	assert "contradictory_dst_names" in x["issues"]
	for name in ("B", "C"):
		p = h.organization(empty, ids(empty, name), "portfolio")
		assert p["totals"] == {} and p["possible_totals"] == {"ipv4": "16"}
		assert all(g["totals"] == {} for g in p["organizations"])


def test_registration_overlap_observations_do_not_backfill(empty):
	for start, end, registry in ((0, 31, "arin"), (8, 15, "ripencc")):
		empty.execute(
			"INSERT INTO delegations VALUES ('baseline', 4, ?, ?, ?, NULL, '1980-01-01', "
			"'allocated', 'anonymous', '2003-01-01')",
			(start, end, registry),
		)
	assert len(queries.registrations(empty, "baseline", Resource(IPV4, 12, 12))) == 2
	assert h.snapshot(empty, Resource(IPV4, 12, 12), "2000-01-01")["registration_observations"] == []
	x = h.snapshot(empty, Resource(IPV4, 12, 12), "2010-01-01")
	assert len(x["registration_observations"]) == 2
	assert x["segments"][0]["status"] == "unknown"


def test_internal_transfers_and_matching(con):
	m = queries.find_orgs(con, Directory.load(), "Studio SAS", "exact")
	x = h.organization(con, set(m.ids), "portfolio")
	assert x["totals"] == {"asn": "1"}
	m = queries.find_orgs(con, Directory.load(), "Sevenco", "exact")
	x = h.organization(con, set(m.ids), "portfolio")
	assert "ipv6" in x["totals"] and "asn" in x["totals"]


def test_curated_internal_moves_preserve_provenance(empty):
	from ipstory.orgs import Group

	load(
		empty,
		[
			report(0, 15, "2000-01-01", "X", "A"),
			report(0, 15, "2001-01-01", "A", "B"),
			report(0, 3, "2002-01-01", "B", "C"),
		],
	)
	directory = Directory([Group("AB", [], {"A": "same", "B": "affiliate"})])
	build.rebuild(empty, directory)
	m = queries.find_orgs(empty, directory, "AB")
	p = h.organization(empty, set(m.ids), "portfolio")
	assert p["totals"] == {"ipv4": "12"}
	assert all(r["issues"] == [] for r in p["segments"])
	d = h.organization(empty, set(m.ids), "descendants")
	assert d["totals"] == {"ipv4": "4"}
	assert all(r["inferred_holder"] == "C" for r in d["segments"])
	assert queries.find_orgs(empty, directory, "A", "exact").how == "exact"


def test_diff_return_and_unknown_change_flag(empty):
	load(
		empty,
		[
			report(0, 15, "2000-01-01", "A", "B"),
			report(0, 15, "2001-01-01", "B", "C"),
			report(0, 15, "2002-01-01", "C", "B"),
		],
	)
	x = h.diff(empty, Resource(IPV4, 0, 15), "2000-12-31", "2002-12-31")["segments"][0]
	assert x["holder_changed"] is False and x["evidence_changed"] is True
	x = h.diff(empty, Resource(IPV4, 0, 15), "1999-12-31", "2000-12-31")["segments"][0]
	assert x["holder_changed"] is None
	assert x["before"]["status"] == "unknown"


def test_ancestors_exclude_later_same_day_sources(empty):
	items = [
		report(0, 15, "2000-01-01", "A", "B", timestamp="2000-01-01T10:00:00Z"),
		report(0, 15, "2000-01-01", "B", "C", timestamp="2000-01-01T11:00:00Z"),
		report(0, 15, "2000-01-01", "C", "D", timestamp="2000-01-01T12:00:00Z"),
	]
	load(empty, items)
	x = h.organization(empty, ids(empty, "B"), "ancestors")
	assert x["segments"][0]["recorded_ancestors"] == ["A"]


def test_full_ipv6_unknown_conserves_2_to_128(empty):
	x = h.snapshot(empty, parse_resource("::/0"), "2000-01-01")
	assert x["totals"] == {"ipv6": str(1 << 128)}
	assert len(x["segments"]) == 1
	assert all(not c["imported"] for c in x["registry_coverage"])


def test_original_block_is_metadata_not_named_allocation(con):
	x = h.snapshot(con, parse_resource("172.16.56.0/21"), "2026-12-31")
	assert "172.16.48.0/20" in x["segments"][0]["original_block_metadata"]
	assert all(r["prehistory"] == "unknown" and r["verified_registrant"] is False for r in x["segments"])
	assert all(c["imported"] for c in x["registry_coverage"])


def test_snapshot_diff_determinism_and_withdrawn_claims(con):
	q = parse_resource("172.31.0.0/20")
	x = h.snapshot(con, q, "2026-12-31")
	assert all(r["status"] == "unknown" for r in x["segments"])
	assert h.snapshot(con, q, "2026-12-31") == x
	assert h.diff(con, q, "2020-12-31", "2026-12-31")["totals"] == x["totals"]


def test_permutation_invariance_of_sweep_and_replay():
	rng = random.Random(123)
	items = [
		report(0, 31, "2000-01-01", "A", "B"),
		report(0, 15, "2001-01-01", "B", "C"),
		report(8, 23, "2002-01-01", "X", "D"),
		report(0, 31, "2003-01-01", "D", "A"),
	]

	def reconstruct(xs):
		return [h.public(r, h.replay(rs)) for r, rs in h.intervals(xs)]

	expected = reconstruct(items)
	for _ in range(50):
		rng.shuffle(items)
		assert reconstruct(items) == expected


@pytest.mark.parametrize("family,base,width", [(IPV4, 0, 32), (IPV6, 1 << 127, 128), (ASN, 100, 32)])
def test_large_counts_and_sqlite_boundaries(empty, family, base, width):
	end = (1 << width) - 1
	load(empty, [report(base, end, "2020-01-01", "A", "B", family=family)])
	x = h.snapshot(empty, Resource(family, base, end), "2020-01-01")
	assert x["segments"][0]["units"] == str(end - base + 1)
	assert x["segments"][0]["verified_registrant"] is False
	assert json.loads(json.dumps(x)) == x
	if family == IPV6:
		assert isinstance(empty.execute("SELECT range_end FROM transfers").fetchone()[0], bytes)
		assert encode(family, end) == b"\xff" * 16


@pytest.mark.parametrize("family,base", [(IPV4, 0), (IPV6, 1 << 100), (ASN, 100)])
@pytest.mark.parametrize("seed", range(20))
def test_randomized_differential(empty, seed, family, base):
	"""Independent per-unit oracle: arbitrary overlap, gaps, returns, missing names, and merges."""
	rng = random.Random(seed)
	items, reference = [], {x: [] for x in range(base, base + 32)}
	for i in range(70):
		a, b = sorted(rng.sample(range(base, base + 32), 2))
		src, dst = rng.choice([None, "A", "B", "C", "D"]), rng.choice([None, "A", "B", "C", "D"])
		day = str(date(2000, 1, 1) + timedelta(days=i))
		items.append(report(a, b, day, src, dst, family=family))
		for x in range(a, b + 1):
			reference[x].append((day, src, dst))
	load(empty, items)
	for cutoff in (0, 9, 30, 69):
		at = str(date(2000, 1, 1) + timedelta(days=cutoff))
		x = h.snapshot(empty, Resource(family, base, base + 31), at)
		actual = expanded(x["segments"])
		assert len(actual) == 32 and sum(int(n) for n in x["totals"].values()) == 32
		for address, chain in reference.items():
			chain = [c for c in chain if c[0] <= at]
			assert actual[address]["inferred_holder"] == (chain[-1][2] if chain else None)
			assert actual[address]["first_recorded_source"] == (chain[0][1] if chain else None)
	for name in ("A", "B", "C", "D"):
		for command in ("portfolio", "ancestors", "descendants"):
			x = h.organization(empty, ids(empty, name), command)
			assert x == h.organization(empty, ids(empty, name), command, targeted=False)
			actual = expanded(x["segments"])
			expected = set()
			for address, chain in reference.items():
				if command == "portfolio":
					selected = chain and chain[-1][2] == name
				else:
					side = 1 if command == "descendants" else 2
					selected = any(c[side] == name and c[1] != c[2] for c in chain)
				if selected:
					expected.add(address)
			assert set(actual) == expected
			assert sum(int(n) for n in x["totals"].values()) == len(expected)
			assert sum(int(n) for g in x["organizations"] for n in g["totals"].values()) == len(expected)
	change = h.diff(empty, Resource(family, base, base + 31), "2000-01-10", "2000-03-10")
	assert len(expanded(change["segments"])) == 32
	for address, row in expanded(change["segments"]).items():
		before = [c for c in reference[address] if c[0] <= "2000-01-10"]
		assert row["before"]["inferred_holder"] == (before[-1][2] if before else None)
		assert row["after"]["inferred_holder"] == (reference[address][-1][2] if reference[address] else None)


@pytest.mark.parametrize(
	"command",
	[
		"snapshot 172.16.56.0/21 --at 2024",
		"diff AS64500 --from 2020 --to 2026",
		"descendants Oldcorp",
		"ancestors Shopco",
		"portfolio Shopco --at 2020",
	],
)
def test_cli_all_formats_and_offline(database, capsys, monkeypatch, command):
	def network_forbidden(*args, **kwargs):
		pytest.fail("historical commands must be offline")

	monkeypatch.setattr("urllib.request.urlopen", network_forbidden)
	for fmt in ("text", "json", "csv"):
		assert cli.main([*command.split(), "--db", str(database), "--format", fmt]) == 0
		out = capsys.readouterr().out
		if fmt == "json":
			data = json.loads(out)
			assert "limitations" in data and "segments" in data
		elif fmt == "csv":
			assert list(csv.DictReader(io.StringIO(out)))[0]["limitations"]
		else:
			assert "never a verified registrant" in out
			assert not any(c in out for c in "\t\r\x1b")


def test_dates_exit_codes_and_paging(database, capsys):
	assert cli.until_date("2020-02") == "2020-02-29"
	assert cli.until_date("2020") == "2020-12-31"
	for day in ("2020-02-30", "0000", "2021-02-29"):
		with pytest.raises(SystemExit) as exc:
			cli.main(["snapshot", "AS1", "--at", day])
		assert exc.value.code == 2
	assert cli.main(["diff", "AS1", "--from", "2021", "--to", "2020", "--db", str(database)]) == 1
	assert cli.main(["portfolio", "nonexistent", "--db", str(database)]) == 1
	for extra in ([], ["--limit", "1"], ["--offset", "999999"]):
		assert cli.main(["descendants", "Oldcorp", "--db", str(database), "--json", *extra]) == 0
		out = capsys.readouterr().out
		# Previous parse errors only wrote stderr.
		x = json.loads(out)
		assert x["totals"] == {"ipv4": "327936"}
