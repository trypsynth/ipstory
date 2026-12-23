import gzip
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from sample_data import DELEGATED, body

from ipstory import build, db, ingest, sources
from ipstory.fetch import FetchError, cached, fetch
from ipstory.orgs import Directory


@pytest.fixture
def server():
	"""A local web server. `replies` maps a path to a list of (status, headers, body), used in turn."""

	class Handler(BaseHTTPRequestHandler):
		def do_GET(self):
			self.server.seen.append((self.path, dict(self.headers)))
			queue = self.server.replies[self.path]
			status, headers, body = queue.pop(0) if len(queue) > 1 else queue[0]
			self.send_response(status)
			for key, value in {**headers, "Content-Length": str(len(body))}.items():
				self.send_header(key, value)
			self.end_headers()
			self.wfile.write(body)

		def log_message(self, *args):
			pass

	web = HTTPServer(("127.0.0.1", 0), Handler)
	web.replies, web.seen, web.url = {}, [], f"http://127.0.0.1:{web.server_port}"
	threading.Thread(target=web.serve_forever, daemon=True).start()
	yield web
	web.shutdown()
	web.server_close()


def test_retries_then_succeeds(server):
	server.replies["/x"] = [(503, {}, b""), (200, {"ETag": '"1"', "Content-Encoding": "gzip"}, gzip.compress(b"data"))]
	waits = []
	reply = fetch(server.url + "/x", sleep=waits.append)
	assert (reply.body, reply.etag, waits) == (b"data", '"1"', [2])


def test_missing_page_is_not_retried(server):
	server.replies["/x"] = [(404, {}, b"")]
	with pytest.raises(FetchError):
		fetch(server.url + "/x", sleep=lambda _: pytest.fail("should not wait"))
	assert len(server.seen) == 1


def test_not_modified(server):
	server.replies["/x"] = [(304, {}, b"")]
	assert fetch(server.url + "/x", etag='"1"').body is None
	assert server.seen[0][1]["If-None-Match"] == '"1"'


def test_cache_downloads_once_and_heals(server, tmp_path):
	server.replies["/f.json"] = [(200, {}, b"abc")]
	assert cached(server.url + "/f.json", tmp_path) == cached(server.url + "/f.json", tmp_path) == b"abc"
	assert len(server.seen) == 1
	next(tmp_path.iterdir()).write_bytes(b"broken")
	assert cached(server.url + "/f.json", tmp_path) == b"abc"


def test_update_survives_a_broken_registry(server, empty, monkeypatch):
	modified = {"Last-Modified": "Mon, 21 Dec 2026 05:00:00 GMT", "ETag": '"a"'}
	server.replies = {
		"/arin": [(200, modified, body("arin")), (304, {}, b"")],
		"/apnic": [(200, {}, b"<html>maintenance</html>")],
		"/nro": [(200, modified, DELEGATED), (304, {}, b"")],
		"/iana": [(404, {}, b"")],
	}
	monkeypatch.setattr(sources, "TRANSFER_URLS", {k: f"{server.url}/{k}" for k in ("arin", "apnic")})
	monkeypatch.setattr(sources, "DELEGATED_URL", server.url + "/nro")
	monkeypatch.setattr(sources, "IANA_URL", server.url + "/iana")
	changed, errors = ingest.update(empty, lambda _: None)
	assert changed and len(errors) == 2
	assert build.rebuild(empty, Directory.load())["transfers"] > 0
	changed, _ = ingest.update(empty, lambda _: None)
	assert not changed
	assert db.overlapping(empty, 4, 10 << 24, (11 << 24) - 1)
