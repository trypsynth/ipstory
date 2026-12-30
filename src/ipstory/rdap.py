"""Optional live lookup of today's registration. Only this and host name lookups send a query off the machine."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta

from .fetch import fetch
from .ingest import utc_now
from .resources import ASN, Resource, format_ip
from .sources import RDAP_URL

CACHE_FOR = timedelta(days=1)


def _entity_name(entity: dict) -> str | None:
	card = (entity.get("vcardArray") or [None, []])[1]
	return next((f[3] for f in card if len(f) > 3 and f[0] == "fn" and f[3]), None)


def lookup(con: sqlite3.Connection, res: Resource) -> dict:
	path = f"autnum/{res.start}" if res.family == ASN else f"ip/{format_ip(res.family, res.start)}"
	row = con.execute("SELECT * FROM rdap_cache WHERE query = ?", (path,)).fetchone()
	if row and datetime.fromisoformat(row["fetched_at"]) > datetime.now(UTC) - CACHE_FOR:
		fetched, body = row["fetched_at"], row["body"]
	else:
		reply = fetch(RDAP_URL + path, accept="application/rdap+json", timeout=20, attempts=2)
		fetched, body = utc_now(), (reply.body or b"").decode("utf-8", "replace")
		json.loads(body)
		con.execute("INSERT OR REPLACE INTO rdap_cache VALUES (?,?,?)", (path, fetched, body))
	data = json.loads(body)
	registrants = [
		{"handle": e.get("handle"), "name": _entity_name(e)}
		for e in data.get("entities", [])
		if "registrant" in e.get("roles", [])
	]
	events = {e.get("eventAction"): (e.get("eventDate") or "")[:10] for e in data.get("events", [])}
	first = data.get("startAddress") or data.get("startAutnum")
	last = data.get("endAddress") or data.get("endAutnum")
	source = next((x["href"] for x in data.get("links", []) if x.get("rel") == "self" and "href" in x), None)
	return {
		"range": f"{first} to {last}",
		"network_name": data.get("name"),
		"type": data.get("type"),
		"country": data.get("country"),
		"registrants": registrants,
		"registered": events.get("registration"),
		"last_changed": events.get("last changed"),
		"source": source,
		"fetched_at": fetched,
	}
