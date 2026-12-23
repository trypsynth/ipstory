"""Regression checks for summaries, identity evidence, temporal stability and query scope."""

import csv
import io
import json
import random
from dataclasses import replace
from itertools import permutations

import pytest
from test_historical import ids, load, report

from ipstory import build, cli, ingest
from ipstory import historical as h
from ipstory import historical_output as output
from ipstory.identity import reconcile_names
from ipstory.orgs import Directory
from ipstory.resources import IPV4, Resource


def test_ambiguous_ancestry_does_not_depend_on_reference_ids(empty):
	items = [report(0, 15, "2000-01-01", "A", "B"), report(0, 15, "2000-01-01", "C", "D")]
	for order in permutations(items):
		for refs in (("a", "z"), ("z", "a")):
			xs = [replace(r, ref=ref) for r, ref in zip(order, refs, strict=True)]
			assert h.ancestor_names(xs, {ord("B")}) == ["A", "C"]
	load(empty, items)
	result = h.organization(empty, ids(empty, "B"), "ancestors")
	assert result["segments"][0]["recorded_ancestors"] == ["A", "C"]
	assert result["segments"][0]["first_recorded_source"] is None


def test_ancestry_includes_whole_overlapping_date_batch():
	a = report(0, 15, "2000-01-01", "A", "B")
	a = replace(a, last_day="2000-01-10")
	b = report(0, 15, "2000-01-05", "C", "D")
	c = report(0, 15, "2000-02-01", "D", "E")
	assert h.ancestor_names([c, b, a], {ord("B")}) == ["A", "C"]


@pytest.mark.parametrize("at", ["1999-01-01", "2000-12-31", "2001-12-31"])
def test_future_and_unrelated_reports_do_not_fragment_snapshots(empty, at):
	items = [report(0, 31, "2000-01-01", "A", "B")]
	load(empty, items)
	q = Resource(IPV4, 0, 63)
	before = h.snapshot(empty, q, at)
	before_diff = h.diff(empty, q, "1999-01-01", at)
	load(empty, [*items, report(3, 9, "2002-01-01", "B", "C"), report(100, 150, "1990-01-01", "X", "Y")])
	after = h.snapshot(empty, q, at)
	assert before["segments"] == after["segments"]
	assert before["totals"] == after["totals"]
	assert before_diff["segments"] == h.diff(empty, q, "1999-01-01", at)["segments"]
	assert len(after["segments"]) == (1 if at < "2000" else 2)
	assert h.organization(empty, ids(empty, "B"), "portfolio", at) == h.organization(
		empty, ids(empty, "B"), "portfolio", at, targeted=False
	)


def test_targeted_selection_preserves_all_overlaps_but_omits_unrelated_history(empty):
	load(
		empty,
		[
			report(0, 255, "1990-01-01", "X", "A"),
			report(32, 63, "2000-01-01", "A", "B"),
			report(40, 47, "2001-01-01", "B", "C"),
			report(0, 255, "2002-01-01", "Z", "D"),
			report(1000, 2000, "1990-01-01", "X", "Y"),
		],
	)
	xs = h.selected_reports(empty, ids(empty, "B"))
	assert len(xs) == 4
	for command in ("descendants", "ancestors", "portfolio"):
		assert h.organization(empty, ids(empty, "B"), command) == h.organization(
			empty, ids(empty, "B"), command, targeted=False
		)


def claim(name, registry, own="arin", side="dst", *, number=1, country=None):
	return {
		"id": number,
		"record_id": number,
		"registry": registry,
		"src_rir": "apnic" if side == "dst" else own,
		"dst_rir": own if side == "dst" else "apnic",
		f"{side}_name": name,
		f"{side}_country": country,
	}


@pytest.mark.parametrize("side", ["src", "dst"])
def test_identifier_resolution_requires_paired_own_registry_evidence(side):
	cs = [claim("EXAMPLE-4", "apnic", side=side), claim("Example, Inc.", "arin", side=side, number=2)]
	names, resolutions = reconcile_names(cs, side, {})
	assert names == {"example inc"}
	assert len(resolutions) == 1
	assert resolutions[0].identifier_claim_id == 1 and resolutions[0].name_claim_id == 2
	assert cs[0][f"{side}_name"] == "EXAMPLE-4"
	# The same token in another context is not globally aliased.
	assert reconcile_names([cs[0]], side, {})[0] == {"example 4"}
	cs2 = [cs[0], claim("Another, Inc.", "arin", side=side, number=3)]
	assert reconcile_names(cs2, side, {})[0] == {"another inc"}


@pytest.mark.parametrize("foreign,authority", [("Similar Co", "Similar LLC"), ("EXAMPLE", "Example Inc")])
def test_no_similarity_or_acronym_merging(foreign, authority):
	names, links = reconcile_names([claim(foreign, "apnic"), claim(authority, "arin", number=2)], "dst", {})
	assert len(names) == 2 and links == ()


def test_identifier_shape_without_authority_or_with_conflicts_remains_unresolved():
	a = claim("EXAMPLE-4", "apnic")
	b = claim("Example Inc", "arin", number=2)
	for cs in (
		[a, claim("Example Inc", "ripencc", number=2)],
		[a, b, claim("Other Inc", "arin", number=3)],
		[{**a, "dst_country": "US"}, b],
		[a, {**b, "src_rir": "ripencc"}],
	):
		assert len(reconcile_names(cs, "dst", {})[0]) > 1


@pytest.mark.parametrize("own,identifier", [("ripencc", "ORG-EX1-RIPE"), ("apnic", "ORG-EX1-AP")])
def test_registry_scoped_identifiers(own, identifier):
	cs = [claim(identifier, "arin", own=own), claim("Example Inc", own, own=own, number=2)]
	assert len(reconcile_names(cs, "dst", {})[0]) == 1
	assert len(reconcile_names([claim(identifier, "arin"), claim("Example Inc", "arin", number=2)], "dst", {})[0]) == 2


@pytest.mark.parametrize(
	"text,own,expected",
	[
		("Example Inc [ORG-EX1-RIPE]", "ripencc", "explicit_identifier_annotation"),
		("HANDLE-XX (legal name Example Inc)", "apnic", "explicit_legal_name"),
	],
)
def test_explicit_name_annotations_need_exact_correspondence(text, own, expected):
	cs = [claim(text, "arin", own=own, country="GB"), claim("Example Inc", own, own=own, number=2)]
	names, links = reconcile_names(cs, "dst", {})
	assert names == {"example inc"} and links[0].method == expected
	cs[1]["dst_name"] = "Another Inc"
	assert len(reconcile_names(cs, "dst", {})[0]) == 2


def test_reconciled_identifier_keeps_original_evidence_and_one_candidate(empty):
	from sample_data import record

	originals = {}
	for registry, name, day in (("arin", "Example Inc", "2020-01-02"), ("apnic", "EXAMPLE-4", "2020-01-01")):
		raw = record(day, "Seller", name, ("10.0.0.0", "10.0.0.15"), route=("APNIC", "ARIN"))
		if registry == "apnic":
			raw["recipient_organization"]["country_code"] = "ZZ"
		originals[registry] = raw
		ingest.import_snapshot(empty, registry, json.dumps({"transfers": [raw]}).encode(), "invented", "2030-01-01")
	build.rebuild(empty, Directory([]))
	r = h.reports(empty)[0]
	assert "contradictory_dst_names" not in r.issues
	assert r.dst_candidates == ("Example Inc",)
	assert len(r.identity_resolutions) == 1
	assert h.replay([r], "2020-01-01")["candidate_holders"] == ["Example Inc"]
	assert h.replay([r])["inferred_holder"] == "Example Inc"
	assert {
		r["registry"]: json.loads(r["raw_json"]) for r in empty.execute("SELECT * FROM source_records")
	} == originals


def state_row(a, b, holder="B", source="A", **extra):
	return h.public(
		Resource(IPV4, a, b),
		{
			**h.replay([replace(report(a, b, "2000-01-01", source, "B", ref="fixed"), dst_name=holder, dst=holder)]),
			**extra,
		},
	)


def test_summary_coalesces_identities_counts_unknown_and_is_permutation_invariant():
	rows = [state_row(0, 7, "B"), state_row(8, 15, "Bee"), state_row(16, 31, None)]
	data = {"segments": rows, "totals": {"ipv4": "32"}}
	identities = {"B": ("same", "B"), "Bee": ("same", "Bee")}
	expected = output.summarize(data, "snapshot", identities)
	f = expected["families"][0]
	assert f["organization_count"] == 1 and f["unknown"] == "16"
	assert [g["percentage"] for g in f["groups"]] == ["50.00", "50.00"]
	for shuffled in permutations(rows):
		assert output.summarize({**data, "segments": list(shuffled)}, "snapshot", identities) == expected


def test_presentation_coalesces_only_identical_provenance_and_does_not_mutate_rows():
	a, b = state_row(0, 7), state_row(8, 15)
	before = json.dumps([a, b])
	result = output.coalesce([a, b])
	assert len(result) == 1 and result[0]["resource"] == "0.0.0.0/28"
	assert json.dumps([a, b]) == before
	b = {**b, "transfer_ids": ["different"]}
	assert len(output.coalesce([a, b])) == 2
	b = {**a, "resource": "0.0.0.16/29"}
	assert len(output.coalesce([a, b])) == 2


def test_diff_summary_transitions_unknown_unchanged_and_changed_evidence(empty):
	load(
		empty,
		[
			report(0, 7, "2000-01-01", "A", "B"),
			report(0, 3, "2001-01-01", "B", "C"),
			report(0, 3, "2002-01-01", "C", "B"),
			report(4, 7, "2002-01-01", "B", "D"),
		],
	)
	x = h.diff(empty, Resource(IPV4, 0, 15), "2000-12-31", "2002-12-31")
	s = output.summarize(x, "diff", {})["families"][0]
	assert s["unchanged_holdings"] == "4" and s["changed_holdings"] == "4"
	assert s["changed_evidence"] == "8" and s["unknown"] == "8"
	assert sum(int(g["units"]) for g in s["groups"]) == 16
	assert {g["percentage"] for g in s["groups"]} == {"25.00", "50.00"}


def test_ipv6_quantities_and_exact_machine_integers():
	assert output.quantity("ipv6", 1 << 96) == "IPv6 address count equivalent to 65,536 /48 prefixes"
	assert "/64 prefix" in output.quantity("ipv6", (1 << 80) + (1 << 64) + 3)
	assert output.quantity("ipv6", 7) == "7 IPv6 addresses"
	assert output.quantity("asn", 1) == "1 AS number"
	assert output.percentage(1, 1 << 128) == "less than 0.01"
	row = {**state_row(0, 7), "family": "ipv6", "units": str(1 << 128)}
	s = output.summarize({"segments": [row], "totals": {"ipv6": str(1 << 128)}}, "snapshot", {})
	assert s["families"][0]["groups"][0]["units"] == str(1 << 128)
	assert json.loads(json.dumps(s)) == s


@pytest.mark.parametrize(
	"command",
	[
		"snapshot 172.16.56.0/21 --at 2024",
		"diff AS64500 --from 2020 --to 2026",
		"descendants Oldcorp",
		"ancestors Shopco",
		"portfolio Shopco",
	],
)
def test_summary_first_cli_and_machine_compatibility(database, capsys, command):
	args = [*command.split(), "--db", str(database)]
	assert cli.main(args) == 0
	text = capsys.readouterr().out
	assert "Total:" in text and "distinct named organization" in text
	assert " units" not in text and "Showing 50" not in text
	assert "provenance intervals" not in text
	assert cli.main([*args, "--details"]) == 0
	details = capsys.readouterr().out
	assert details.index("Total:") < details.index("provenance intervals")
	assert not any(c in details for c in "\t\r\x1b")
	assert cli.main([*args, "--json", "--limit", "0"]) == 0
	x = json.loads(capsys.readouterr().out)
	assert cli.main([*args, "--json", "--limit", "0", "--details"]) == 0
	assert x == json.loads(capsys.readouterr().out)
	assert x["summary"] and len(x["segments"]) == x["total_intervals"]
	assert cli.main([*args, "--csv", "--limit", "0"]) == 0
	rows = list(csv.DictReader(io.StringIO(capsys.readouterr().out)))
	assert len(rows) == len(x["segments"])
	assert all(r["resource"] == s["resource"] for r, s in zip(rows, x["segments"], strict=True))


def test_summary_totals_do_not_depend_on_paging(database, capsys):
	args = ["descendants", "Oldcorp", "--db", str(database), "--json"]
	results = []
	for extra in ([], ["--limit", "1"], ["--offset", "99999"]):
		assert cli.main([*args, *extra]) == 0
		results.append(json.loads(capsys.readouterr().out))
	assert results[0]["summary"] == results[1]["summary"] == results[2]["summary"]


def test_randomized_summary_conservation():
	rng = random.Random(912)
	for _ in range(100):
		rows = [state_row(x, x, rng.choice(["A", "B", "C", None])) for x in range(32)]
		data = {"segments": rows, "totals": {"ipv4": "32"}}
		s = output.summarize(data, "snapshot", {})["families"][0]
		assert sum(int(g["units"]) for g in s["groups"]) == 32
		assert int(s["unknown"]) == sum(r["inferred_holder"] is None for r in rows)
