import pytest
from conftest import REGISTRIES
from sample_data import DELEGATED_2003, body, document

from ipstory import sources
from ipstory.resources import ASN, IPV4, IPV6


def claims(name, registry=None):
	_, records = sources.load_transfer_file(body(name))
	return [c for r in records for c in sources.parse_transfer(registry or name, r)]


@pytest.mark.parametrize("registry", REGISTRIES)
def test_every_dialect_parses(registry):
	produced, records = sources.load_transfer_file(body(registry))
	parsed = claims(registry)
	assert len(parsed) >= len(records) > 0
	assert all(c.src_rir in REGISTRIES and c.dst_rir in REGISTRIES for c in parsed)


def test_all_families_are_covered():
	assert {c.resource.family for r in REGISTRIES for c in claims(r)} == {IPV4, IPV6, ASN}


def test_apnic_string_asns():
	assert any(c.resource.family == ASN for c in claims("apnic"))


def test_ripe_hides_source_of_incoming_transfers():
	buyer = next(c for c in claims("ripencc") if c.dst_name == "Buyer Labs LTD")
	assert buyer.src_name is None
	assert buyer.timestamp is None  # 19:00 on every record is not a real time


def test_early_lacnic_dialect():
	first = claims("lacnic-2016", "lacnic")[0]
	assert (first.date, str(first.resource)) == ("2016-11-10", "172.28.208.0/20")
	assert (first.type, first.src_registered) == ("RESOURCE_TRANSFER", "2011-09-22")


@pytest.mark.parametrize("label", ["RIPE NCC", "RIPE", "RIPENCC", "RIPE_NCC"])
def test_ripe_labels(label):
	assert sources.rir_id(label) == "ripencc"


def test_unknown_registry_is_an_error():
	with pytest.raises(sources.FormatError):
		sources.rir_id("EXAMPLE")


@pytest.mark.parametrize("data", [b"<html>busy</html>", b"[]", b'{"transfers": {}}', b'{"transfers": [1]}'])
def test_wrong_files_are_rejected(data):
	with pytest.raises(sources.FormatError):
		sources.load_transfer_file(data)


def test_mixed_family_is_rejected():
	record = document("arin")["transfers"][0]
	record["ip4nets"]["transfer_set"][0]["start_address"] = "2001:db8::"
	with pytest.raises(ValueError):
		list(sources.parse_transfer("arin", record))


def test_delegated_statistics():
	rows = list(sources.parse_delegated(DELEGATED_2003))
	whole = next(r for r in rows if str(r[0]) == "10.0.0.0/8")
	assert whole[1:5] == ("arin", "US", "1988-12-16", "assigned")


def test_archive_listing():
	page = '<a href="transfers_20171230T045902Z.json">x</a> <a href="transfers_20171231T045902Z.json">y</a>'
	assert sources.archive_files(page)[-1] == ("20171231T045902", "transfers_20171231T045902Z.json")
