import argparse
import csv
import io
import json
import re
import socket

import pytest

from ipstory import cli, queries
from ipstory.resources import parse_resource

COMMANDS = [
	"history 172.16.56.0/21",
	"history 10.0.0.0/8 --value",
	"history 198.51.100.0/24 --brief",
	"history 172.31.0.0/20",
	"history AS64500",
	"trace 10.252.0.1",
	"org Oldcorp",
	"org Shopco --since 2015 --value",
	"transfers --from Oldcorp --sort size",
	"transfers --to Rocketnet",
	"transfers --since 2020 --min-addresses 65536",
	"transfers --inter-rir --brief",
	"transfers --forfeitures",
	"transfers --within 172.16.0.0/16 --type merger",
	"leaderboard --senders",
	"leaderboard --recipients --by volume",
	"legacy",
	"legacy --all",
	"legacy 10.0.0.0/8",
	"flips --days 9999",
	"flips --days 9999 --by-org",
	"churn",
	"trends",
	"trends --inter-rir --monthly",
	"show FORFEITURE --value",
	"stats",
	"groups",
	"pricing",
]


@pytest.fixture
def run(database, capsys):
	def go(line, *extra, code=0):
		if "FORFEITURE" in line:
			cli.main(["transfers", "--forfeitures", "--json", "--db", str(database)])
			line = line.replace("FORFEITURE", json.loads(capsys.readouterr().out)["transfers"][0]["id"].lower())
		words = re.findall(r'"([^"]*)"|(\S+)', line)
		assert cli.main([a or b for a, b in words] + ["--db", str(database), *extra]) == code
		return capsys.readouterr()

	return go


@pytest.mark.parametrize("line", COMMANDS)
def test_every_command_in_every_format(run, line):
	text = run(line).out
	assert text.strip()
	json.loads(run(line, "--json").out)
	assert list(csv.reader(io.StringIO(run(line, "--csv").out)))
	# Screen reader rules: no escape codes, tabs, box drawing, or runs of symbols used as decoration.
	body = text.split("Source records, exactly as published:")[0]
	assert not re.search(r"[\x1b\t\r\u2500-\u259f]|[-=*_#|]{3,}", body)


def test_history_tells_the_whole_story(run):
	text = run("history 172.16.56.0/21").out
	for expected in (
		"Shellco Network",
		"government forfeiture",
		"confirmed by both",
		"treated as one organization by a curated group",
		"Reported by ARIN as: merger or acquisition",
	):
		assert expected in text


def test_withdrawn_records_are_shown_apart(run):
	text = run("history 172.31.0.0/20").out
	assert "No transfer of this space is recorded" in text
	assert "since removed or re-dated" in text and "Bankco" in text


def test_groups_can_be_bypassed(run):
	assert "1 published name" in run("org Oldcorp --match exact").out
	assert "curated group Oldcorp Group" in run("org oldcorp").out


def test_unique_and_cumulative_are_both_reported(run):
	data = json.loads(run("transfers --within 172.16.56.0/21", "--json").out)
	assert [t["addresses"] for t in data["transfers"]] == [2048, 8192, 8192]
	assert (
		"8,192 unique addresses in 3 transfers. Adding up repeat transfers of the same space gives 18,432"
		in run("transfers --within 172.16.56.0/21").out
	)


def test_legacy_block(run):
	data = json.loads(run("legacy 10.0.0.0/8", "--json").out)
	assert data["early_registrations"][0]["resource"] == "10.0.0.0/8"
	assert data["first_recorded_sources"][0]["organization"] == "Oldcorp Group"
	assert 0 < data["percent_transferred"] < 100


def test_values_never_look_like_sale_prices(run):
	text = run("org Shopco --value").out
	assert "Estimated market value, not a sale price" in text
	data = json.loads(run("transfers --family asn --value", "--json").out)
	assert data["transfers"] and all(t["estimated_market_value"] is None for t in data["transfers"])


def test_friendly_errors(run, tmp_path, capsys):
	assert "No published organization" in run("org Nonexistent-Name", code=1).err
	assert "No transfer has the ID" in run("show T0", code=1).err
	assert cli.main(["stats", "--db", str(tmp_path / "none.db")]) == 1
	assert "ipstory update" in capsys.readouterr().err
	with pytest.raises(SystemExit):
		cli.main(["trace", "999.1.1.1"])
	assert "cannot understand" in capsys.readouterr().err
	with pytest.raises(SystemExit):
		cli.main(["transfers", "--since", "yesterday"])


def test_names_spaced_differently_are_suggested(run):
	assert "Similar published names: Fraudco, LLC.\n" in run('org "Fraud Co"', code=1).err
	assert "Similar published names: Pacific One.\n" in run("org PacificOne", code=1).err


def test_names_ending_in_a_full_stop_do_not_get_another(run):
	for line in ("transfers --brief --limit 0", "trace 10.252.0.1", "history 100.64.0.0/11 --brief"):
		assert not re.search(r"\.\.(\s|$)", run(line).out)
	assert "Rocketnet Services, Inc. T" in run("transfers --to Rocketnet --brief").out


def test_a_single_transfer_is_singular(run):
	assert "1 AS number transfer sent" in run("org Sixco").out


@pytest.fixture
def dns(monkeypatch):
	"""Answers for host names, so that no test uses the network."""
	names = {"files.example.com": ["2001:db8::1", "10.252.0.1", "10.252.0.2"], "six.example.com": ["2001:db8::1"]}

	def getaddrinfo(name, port, **options):
		if name not in names:
			raise socket.gaierror("no such host")
		return [(None, None, None, "", (address, 0)) for address in names[name]]

	monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


def test_host_names_are_looked_up(run, dns):
	result = run("trace files.example.com.")
	assert result.out.startswith("files.example.com points to 10.252.0.1 right now.")
	assert "Other addresses, not searched: 10.252.0.2, 2001:db8::1." in result.out
	assert "To: Rocketnet Services, Inc." in result.out
	assert "DNS" in result.err
	data = json.loads(run("history files.example.com", "--json").out)
	assert data["hostname"] == "files.example.com" and data["query"] == "10.252.0.1/32"
	assert "Sevenco" in run("trace six.example.com").out
	assert "hostname" not in json.loads(run("trace 10.252.0.1", "--json").out)


def test_unknown_host_names_are_errors(run, dns):
	assert "could not find an address for missing.example.com" in run("trace missing.example.com", code=1).err


@pytest.mark.parametrize(
	"text", ["999.1.1.1", "1.2.3", "9.9.9.9.9", "example", "example.com/24", "https://example.com"]
)
def test_mistyped_resources_are_not_host_names(text):
	with pytest.raises(argparse.ArgumentTypeError):
		cli.resource_or_host(text)


def test_offline_commands_refuse_host_names(run):
	with pytest.raises(SystemExit):
		run("snapshot example.com --at 2020")


def test_paging(run):
	first = json.loads(run("transfers --limit 2", "--json").out)["transfers"]
	rest = json.loads(run("transfers --limit 2 --offset 2", "--json").out)["transfers"]
	assert len(first) == len(rest) == 2 and first[0]["id"] != rest[0]["id"]


def test_outside_context_for_real_blocks():
	(note,) = queries.annotations(parse_resource("45.62.56.0/21"))
	assert note["resource"] == "45.62.32.0/19"
