import json

import pytest
from conftest import NOW, load_all
from sample_data import MARSHALS, body, document

from ipstory import build, db, ingest, sources
from ipstory.orgs import Directory
from ipstory.resources import IPV4, Resource, decode, parse_resource
from ipstory.sources import Claim


def claim(block, day, src, dst, src_rir="arin", dst_rir="arin", kind="RESOURCE_TRANSFER"):
	return Claim(parse_resource(block), None, day, None, kind, src_rir, dst_rir, src, dst, None, None, None)


def events(*claims):
	out = build.reconcile([(i, registry, c) for i, (registry, c) in enumerate(claims, 1)])
	return sorted(out, key=lambda e: e.resource)


def rows(con, block):
	res = parse_resource(block)
	ids = db.overlapping(con, res.family, res.start, res.end)
	return con.execute(
		f"""SELECT t.*, s.name src, d.name dst FROM transfers t LEFT JOIN orgs s ON s.id = src_org
            LEFT JOIN orgs d ON d.id = dst_org WHERE t.id IN ({",".join(map(str, ids))}) ORDER BY t.id"""
	).fetchall()


# --- Reconciliation of the sample data -----------------------------------------------------


def test_forfeiture_chain(con):
	chain = [(r["date"], r["src"], r["dst"]) for r in rows(con, "172.16.56.0/21")]
	assert chain == [
		("2019-05-23", "Shellco Network", "Fraudco, LLC."),
		("2024-05-08", "Fraudco, LLC.", MARSHALS),
		("2026-12-16", "EX-USMS", "Buyer Labs LTD"),
	]


def test_both_sides_of_inter_rir_transfer_count_once(con):
	last = rows(con, "172.16.56.0/21")[-1]
	assert last["reported_by"] == "both"
	assert last["src"] == "EX-USMS"  # RIPE NCC omits the source; ARIN supplies it
	assert con.execute("SELECT count(*) FROM evidence WHERE transfer_id = ?", (last["id"],)).fetchone()[0] == 2


def test_registries_disagreeing_on_origin_are_joined(con):
	(only,) = rows(con, "203.0.113.0/24")
	assert (only["reported_by"], only["src_rir"], only["route_conflict"]) == ("both", "arin", "ripencc")


def test_sender_is_trusted_for_source_name(con):
	# ARIN, the recipient, names "Shopco, Inc" as source; RIPE NCC names Honeyco.
	(deal,) = con.execute(
		"SELECT t.*, s.name FROM transfers t JOIN orgs s ON s.id = src_org WHERE s.name LIKE 'Honeyco%' AND inter_rir"
	)
	assert (deal["name"], deal["reported_by"], deal["same_org"]) == ("Honeyco Europe S.A.", "both", 0)


def test_long_reporting_delay_still_matches(con):
	(vtal,) = [r for r in rows(con, "192.0.2.0/24") if r["date"] < "2026"]
	assert (vtal["reported_by"], vtal["date"], vtal["date_gap"]) == ("both", "2025-02-20", 14)


def test_same_deal_at_two_sizes_counts_once(con):
	deal = [r for r in rows(con, "100.64.0.0/11") if r["date"] == "2015-01-21"]
	assert [r["addresses"] for r in deal] == [1 << 21]


def test_exact_duplicates_count_once(con):
	assert len([r for r in rows(con, "198.18.0.0/16") if r["src"] == "Dupco"]) == 1


def test_non_cidr_range_is_kept_whole_and_found(con):
	(row,) = rows(con, "192.168.57.255")
	assert (decode(row["range_start"]), row["addresses"]) == (parse_resource("192.168.0.0").start, 58 * 256)
	assert rows(con, "192.168.58.0") == []


def test_withdrawn_records_do_not_create_transfers(con):
	assert rows(con, "172.31.0.0/20") == []
	assert con.execute("SELECT count(*) FROM claims WHERE current = 0").fetchone()[0] > 0


# --- Reconciliation rules --------------------------------------------------------------------


def test_different_splits_match_without_double_counting():
	(whole,) = events(
		("arin", claim("10.0.0.0/20", "2020-01-01", "A", "B", dst_rir="ripencc")),
		("ripencc", claim("10.0.0.0/21", "2020-01-02", None, "B GmbH", dst_rir="ripencc")),
		("ripencc", claim("10.0.8.0/21", "2020-01-02", None, "B GmbH", dst_rir="ripencc")),
	)
	assert (str(whole.resource), whole.reported_by, whole.date_gap) == ("10.0.0.0/20", "both", 1)
	assert (whole.src_name, whole.dst_name) == ("A", "B GmbH")


def test_part_only_seen_by_recipient_survives():
	first, second = events(
		("arin", claim("10.0.0.0/21", "2020-01-01", "A", "B", dst_rir="ripencc")),
		("ripencc", claim("10.0.0.0/20", "2020-01-01", None, "B", dst_rir="ripencc")),
	)
	assert (first.reported_by, second.reported_by) == ("both", "recipient")
	assert str(second.resource) == "10.0.8.0/21"


def test_distant_dates_and_opposite_directions_stay_separate():
	out = events(
		("arin", claim("10.0.0.0/24", "2020-01-01", "A", "B", dst_rir="apnic")),
		("apnic", claim("10.0.0.0/24", "2020-06-01", "A", "B", dst_rir="apnic")),
		("apnic", claim("10.0.0.0/24", "2020-01-05", "B", "A", src_rir="apnic")),
	)
	assert len(out) == 3
	assert {e.reported_by for e in out} == {"sender", "recipient"}


def test_nested_claims_with_other_parties_are_not_folded():
	assert (
		len(
			events(
				("arin", claim("10.0.0.0/20", "2020-01-01", "A", "B")),
				("arin", claim("10.0.0.0/24", "2020-01-01", "B", "C")),
			)
		)
		== 2
	)


# --- Timeline --------------------------------------------------------------------------------


def replay(*claims):
	out = events(*(("arin", c) for c in claims))
	for e in out:
		e.src_entity, e.dst_entity = e.src_name, e.dst_name
	line = build.Timeline()
	replaced = [line.apply(e) for e in build.chronological(out)]
	return [(str(Resource(IPV4, a, b)), last.dst_name, n) for a, b, last, n in line.segments], replaced


def test_partial_transfer_splits_a_block():
	segments, _ = replay(claim("10.0.0.0/22", "2020-01-01", "A", "B"), claim("10.0.1.0/24", "2021-01-01", "B", "C"))
	assert segments == [("10.0.0.0/24", "B", 1), ("10.0.1.0/24", "C", 2), ("10.0.2.0/23", "B", 1)]


def test_covering_transfer_after_fragments():
	segments, replaced = replay(
		claim("10.0.1.0/24", "2020-01-01", "A", "B"),
		claim("10.0.3.0/24", "2020-02-01", "A", "C"),
		claim("10.0.0.0/22", "2021-01-01", "X", "D"),
	)
	assert [s[2] for s in segments] == [1, 2, 1, 2]
	assert {s[1] for s in segments} == {"D"}
	assert len(replaced[2]) == 2


def test_same_day_chain_is_ordered_by_parties():
	segments, _ = replay(claim("10.0.0.0/24", "2020-01-01", "B", "C"), claim("10.0.0.0/24", "2020-01-01", "A", "B"))
	assert segments == [("10.0.0.0/24", "C", 2)]


def test_unrecorded_return_is_not_a_new_holder(con):
	# The same block goes from one ISP to one customer again and again; its return is never logged.
	links = {r[0] for r in con.execute("SELECT DISTINCT link FROM successions")}
	assert "returned" in links
	start = parse_resource("198.51.100.0").start
	transfers = rows(con, "198.51.100.0/24")
	changes = con.execute("SELECT changes FROM segments WHERE family = 4 AND range_start = ?", (start,)).fetchone()[0]
	assert (len(transfers), changes) == (9, 3)


# --- Importing -------------------------------------------------------------------------------


def dump(con):
	return {t: con.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in db.DERIVED_TABLES}


def test_import_and_rebuild_are_idempotent(empty, groups):
	load_all(empty, groups)
	before = {t: [tuple(r) for r in v] for t, v in dump(empty).items()}
	records = empty.execute("SELECT count(*) FROM source_records").fetchone()[0]
	load_all(empty, groups)
	assert {t: [tuple(r) for r in v] for t, v in dump(empty).items()} == before
	assert empty.execute("SELECT count(*) FROM source_records").fetchone()[0] == records


def test_old_snapshot_does_not_replace_current_state(empty):
	ingest.import_snapshot(empty, "arin", body("arin"), "new", NOW)
	old = body("arin-2017")
	ingest.import_snapshot(empty, "arin", old, "old", "2017-12-31T00:00:00+00:00")
	seen = empty.execute("SELECT first_seen, last_seen FROM source_records WHERE raw_json LIKE '%Ninequad%'").fetchall()
	assert ("2017-12-31T00:00:00+00:00", NOW) in {tuple(r) for r in seen}
	assert ingest.import_snapshot(empty, "arin", old, "old", "2017-12-31T00:00:00+00:00") is None


def test_shrunken_file_is_refused(empty):
	data = document("arin")
	ingest.import_snapshot(empty, "arin", json.dumps(data).encode(), "a", "2026-01-01T00:00:00+00:00")
	data["transfers"] = data["transfers"][:2]
	shorter = json.dumps(data).encode()
	with pytest.raises(sources.FormatError):
		ingest.import_snapshot(empty, "arin", shorter, "b", "2026-01-02T00:00:00+00:00")
	assert ingest.import_snapshot(empty, "arin", shorter, "b", "2026-01-02T00:00:00+00:00", force=True)


def test_one_unreadable_record_is_stored_and_skipped(empty):
	# LACNIC published a record with null addresses on 2025-12-31.
	data = document("arin")
	good = [{**t, "copy": i} for i in range(10) for t in data["transfers"]]
	nulls = {"start_address": None, "end_address": None}
	data["transfers"] = [*good, {**good[0], "ip4nets": {"transfer_set": [nulls]}}]
	summary = ingest.import_snapshot(empty, "arin", json.dumps(data).encode(), "a", NOW)
	assert "1 unreadable" in summary
	assert build.rebuild(empty, Directory.load())["unreadable_records"] == 1
	assert empty.execute("SELECT count(*) FROM source_records").fetchone()[0] == len({json.dumps(t) for t in good}) + 1


def test_unreadable_file_imports_nothing(empty):
	data = document("arin")
	data["transfers"][-1]["source_rir"] = "NOWHERE"
	with pytest.raises(sources.FormatError):
		ingest.import_snapshot(empty, "arin", json.dumps(data).encode(), "a", NOW)
	assert empty.execute("SELECT count(*) FROM source_records").fetchone()[0] == 0


def test_references_are_stable(con):
	# IDs derive from content, so notes and scripts can keep them across rebuilds.
	refs = {r["date"]: r["ref"] for r in rows(con, "172.16.56.0/21")}
	assert refs["2024-05-08"] == "Tc0e6d508"
	total = con.execute("SELECT count(*), count(DISTINCT ref) FROM transfers").fetchone()
	assert total[0] == total[1]


def test_overlap_index_agrees_with_full_scan(con):
	everything = con.execute("SELECT id, family, range_start, range_end FROM transfers").fetchall()
	queries = ["10.0.0.0/8", "172.16.40.1", "100.70.0.0-192.168.0.5", "0.0.0.0/0", "::/0", "AS1-AS70000"]
	for query in map(parse_resource, queries):
		expected = [
			r["id"]
			for r in everything
			if r["family"] == query.family
			and decode(r["range_start"]) <= query.end
			and decode(r["range_end"]) >= query.start
		]
		assert db.overlapping(con, query.family, query.start, query.end) == expected
