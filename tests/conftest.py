from pathlib import Path

import pytest
import sample_data

from ipstory import build, db, ingest
from ipstory.orgs import Directory

REGISTRIES = ("arin", "ripencc", "apnic", "lacnic", "afrinic")
NOW = "2026-12-21T12:00:00+00:00"


@pytest.fixture(scope="session")
def groups(tmp_path_factory) -> Path:
	path = tmp_path_factory.mktemp("home") / "organizations.toml"
	path.write_text(sample_data.GROUPS, "utf-8")
	return path


def load_all(con, groups):
	for registry in REGISTRIES:
		ingest.import_snapshot(con, registry, sample_data.body(registry), registry, NOW)
	for name, stamp in (("arin-2017", "2017-12-31T04:59:02+00:00"), ("lacnic-2016", "2016-12-31T21:20:00+00:00")):
		ingest.import_snapshot(con, name.split("-")[0], sample_data.body(name), name, stamp)
	ingest.import_delegated(con, "current", sample_data.DELEGATED, "2026-12-21")
	ingest.import_delegated(con, "baseline", sample_data.DELEGATED_2003, "2003-11-20", "arin")
	build.rebuild(con, Directory.load(groups))
	db.set_meta(con, "build_version", build.BUILD_VERSION)


@pytest.fixture(scope="session")
def database(groups):
	"""Path of a database built from all sample data. Tests must not modify it."""
	path = groups.parent / "ipstory.db"
	con = db.connect(path)
	load_all(con, groups)
	con.close()
	return path


@pytest.fixture
def con(database):
	connection = db.connect(database)
	yield connection
	connection.close()


@pytest.fixture
def empty():
	connection = db.connect(":memory:")
	yield connection
	connection.close()
