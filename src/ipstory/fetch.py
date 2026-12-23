"""HTTP with retries, conditional requests, and an on-disk cache. Standard library only."""

from __future__ import annotations

import gzip
import hashlib
import http.client
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import __version__

USER_AGENT = f"ipstory/{__version__}"
RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}


class FetchError(RuntimeError):
	pass


@dataclass(slots=True)
class Response:
	body: bytes | None  # None: not modified
	etag: str | None = None
	last_modified: str | None = None

	@property
	def sha256(self) -> str:
		return hashlib.sha256(self.body or b"").hexdigest()


def fetch(
	url: str,
	*,
	etag: str | None = None,
	last_modified: str | None = None,
	accept: str | None = None,
	attempts: int = 4,
	timeout: float = 60,
	sleep=time.sleep,
) -> Response:
	headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
	if accept:
		headers["Accept"] = accept
	if etag:
		headers["If-None-Match"] = etag
	if last_modified:
		headers["If-Modified-Since"] = last_modified
	for attempt in range(1, attempts + 1):
		try:
			request = urllib.request.Request(url, headers=headers)
			with urllib.request.urlopen(request, timeout=timeout) as reply:
				body = reply.read()
				if reply.headers.get("Content-Encoding", "").lower() == "gzip":
					body = gzip.decompress(body)
				return Response(body, reply.headers.get("ETag"), reply.headers.get("Last-Modified"))
		except urllib.error.HTTPError as exc:
			if exc.code == 304:
				return Response(None, etag, last_modified)
			error: Exception = exc
			if exc.code not in RETRY_STATUS:
				break
		except (OSError, EOFError, http.client.HTTPException) as exc:
			error = exc
		if attempt < attempts:
			sleep(2**attempt)
	raise FetchError(f"{url}: {error}")


def cached(url: str, cache_dir: Path) -> bytes:
	"""Fetch an immutable file (dated archives) once and keep it, compressed, on disk."""
	path = cache_dir / (hashlib.sha256(url.encode()).hexdigest()[:16] + "-" + url.rsplit("/", 1)[-1] + ".gz")
	if path.exists():
		try:
			return gzip.decompress(path.read_bytes())
		except (OSError, EOFError):
			pass  # A damaged cache file is simply downloaded again.
	body = fetch(url).body or b""
	cache_dir.mkdir(parents=True, exist_ok=True)
	partial = path.with_suffix(f".{os.getpid()}.part")
	partial.write_bytes(gzip.compress(body, 6))
	partial.replace(path)
	return body
