import pytest

from ipstory.orgs import Directory, Group, forfeiture_name, looks_like_university, normalize
from ipstory.pricing import PriceModel


@pytest.mark.parametrize(
	"a, b",
	[
		("Amazon.com, Inc.", "AMAZON.COM INC"),
		("Google Incorporated", "Google, Inc."),
		("DigitalOcean, LLC", "DigitalOcean L.L.C."),
		("Telefónica S.A.", "TELEFONICA SA"),
		("AT&T Corp.", "AT and T Corporation"),
		("McDonald's Limited", "McDonalds Ltd"),
	],
)
def test_spelling_variants_fold(a, b):
	assert normalize(a) == normalize(b)


@pytest.mark.parametrize(
	"a, b", [("Micfo, LLC.", "Micfo Inc."), ("AMAZONET", "Amazon"), ("IBM", "IBM Cloud"), ("OppoBox", "OppoBox LLC")]
)
def test_different_names_stay_apart(a, b):
	assert normalize(a) != normalize(b)


def test_non_latin_names_survive():
	assert normalize("株式会社") and normalize("!!!") == "!!!"


def test_groups_are_explicit():
	directory = Directory.load()
	assert directory.entity("DOJ-USMS")[1] == "US Marshals Service"
	assert directory.entity("Amazonet Telecomunicacoes Ltda")[1] == "Amazonet Telecomunicacoes Ltda"


def test_name_in_two_groups_is_an_error():
	with pytest.raises(ValueError):
		Directory([Group("A", [], {"X": "same"}), Group("B", [], {"x": "same"})])


def test_user_file_adds_groups(tmp_path):
	path = tmp_path / "organizations.toml"
	path.write_text('[[group]]\nname = "Acme"\nmembers = [{ name = "Acme One" }]\n', "utf-8")
	assert Directory.load(path).entity("ACME ONE")[1] == "Acme"


def test_name_heuristics():
	assert forfeiture_name("DOJ-USMS") and not forfeiture_name("Marshall County")
	assert looks_like_university("Massachusetts Institute of Technology")
	assert not looks_like_university("Universal Music")


def test_prices_interpolate_by_size_and_date():
	model = PriceModel.load()
	assert model.price(65536, "2020-12-31") == 27
	assert 27 < model.price(65536, "2021-06-30") < 55
	assert model.price(65536, "2026-11-01") == 14
	assert model.price(256, "2026-11-01") == 24.2
	assert model.price(65536, "2010-01-01") is None


def test_estimates_are_labelled_and_ipv4_only():
	model = PriceModel.load()
	estimate = model.estimate(65536, "2024-10-01")
	assert estimate["kind"].startswith("estimated") and estimate["low"] < estimate["middle"] < estimate["high"]
	assert model.estimate(None, "2024-10-01") is None  # IPv6 and AS numbers have no address count
