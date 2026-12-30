"""Command line interface.

Output is written for screen readers: one fact per line, the most important fact first, no tables,
colour, symbols, or redrawn lines. Progress and warnings go to standard error.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import __version__, build, db, historical, historical_output, hostname, ingest, queries, rdap
from .fetch import FetchError
from .orgs import Directory
from .pricing import PriceModel
from .queries import Filters, OrgMatch
from .resources import FAMILY_IDS, IPV4, Resource, parse_resource
from .sources import RIR_LABELS, FormatError

TYPES = {"merger": "MERGER_ACQUISITION", "resource": "RESOURCE_TRANSFER"}
TYPE_TEXT = {"MERGER_ACQUISITION": "merger or acquisition", "RESOURCE_TRANSFER": "resource transfer"}


REPORTERS = {"both": "confirmed by both sides", "sender": "sender only", "recipient": "recipient only"}


class UserError(Exception):
	"""A problem the user can act on; shown without a traceback."""


@dataclass
class Output:
	"""One result in three shapes: text lines, a JSON document, and rows for CSV."""

	text: list[str] = field(default_factory=list)
	data: object = None
	rows: list[dict] = field(default_factory=list)


# --- Text helpers ----------------------------------------------------------------------------


def num(value: int) -> str:
	return f"{value:,}"


def count(value: int, noun: str, plural: str | None = None) -> str:
	return f"{value:,} {noun if value == 1 else plural or noun + 's'}"


def sentence(text: str) -> str:
	"""End with one full stop, also after names such as "Example, Inc."."""
	return text if text.endswith(".") else text + "."


def rir(name: str) -> str:
	return RIR_LABELS.get(name, name)


def party(name: str | None, country: str | None) -> str:
	return (name or "not published") + (f" ({country})" if country else "")


def money(estimate: dict) -> str:
	return (
		f"Estimated market value, not a sale price: about {estimate['middle']:,} {estimate['currency']}, "
		f"range {estimate['low']:,} to {estimate['high']:,}, at {estimate['per_address']} per address."
	)


def reported(row: sqlite3.Row) -> str:
	kind = TYPE_TEXT.get(row["type"], row["type"])
	if not row["inter_rir"]:
		note = "; APNIC does not separate mergers" if row["src_rir"] == "apnic" else ""
		return f"Reported by {rir(row['src_rir'])} as: {kind}{note}."
	route = f"{rir(row['src_rir'])} to {rir(row['dst_rir'])}"
	if row["reported_by"] == "both":
		gap = row["date_gap"]
		dates = f", dated {count(abs(gap), 'day')} apart" if gap else ""
		if row["route_conflict"]:
			dates += f", although {rir(row['dst_rir'])} says it came from {rir(row['route_conflict'])}"
		return f"Between registries: {route}, confirmed by both{dates}. Reported as: {kind}."
	only = rir(row["src_rir"] if row["reported_by"] == "sender" else row["dst_rir"])
	return f"Between registries: {route}, reported only by {only}. Reported as: {kind}."


def transfer_lines(row: sqlite3.Row, number: int | None = None, prices: PriceModel | None = None) -> list[str]:
	res = queries._resource(row)
	size = f", {count(row['addresses'], 'address', 'addresses')}" if row["addresses"] else ""
	lines = [
		f"{f'{number}. ' if number else ''}{row['date']}: {res}{size}",
		f"From: {party(row['src_name'], row['src_country'])}",
		f"To: {party(row['dst_name'], row['dst_country'])}",
		reported(row),
	]
	if row["orig_start"] is not None:
		original = queries._resource(row, "orig_start", "orig_end")
		if original != res:
			lines.append(f"Split from: {original}")
	if row["same_org"]:
		lines.append("Inferred: both sides are the same organization, so this is not a change of holder.")
	if row["tag"] == "forfeiture":
		lines.append("Inferred from the recipient's name: government forfeiture.")
	if prices and not row["same_org"]:
		estimate = prices.estimate(row["addresses"], row["date"])
		lines.append(money(estimate) if estimate else "Estimated market value: not available.")
	lines.append(f"Record: {row['ref']}")
	return lines


def brief_line(row: sqlite3.Row) -> str:
	size = f", {num(row['addresses'])} addresses" if row["addresses"] else ""
	route = sentence(f"{row['src_name'] or 'not published'} to {row['dst_name'] or 'not published'}")
	return f"{row['date']}: {queries._resource(row)}{size}, {route} {row['ref']}"


def listing(args, rows: list[sqlite3.Row], total: int, prices: PriceModel | None = None) -> list[str]:
	lines = []
	if total > len(rows):
		first = args.offset + 1
		lines.append(
			f"Showing {num(first)} to {num(args.offset + len(rows))} of {num(total)}. "
			f"Use --offset {args.offset + len(rows)} for more, or --limit 0 for all."
			if rows
			else f"No results at this offset. There are {num(total)} in total."
		)
	for i, row in enumerate(rows, args.offset + 1):
		if args.brief:
			lines.append(f"{i}. {brief_line(row)}")
		else:
			lines += ["", *transfer_lines(row, i, prices)]
	return lines


def org_lines(match: OrgMatch) -> list[str]:
	names = list(match.ids.values())
	if match.how == "group":
		lines = [f"Matched the curated group {match.group.name}, {count(len(names), 'published name')}:"]
		for name in names:
			relation = next(
				(r for n, r in match.group.members.items() if queries.normalize(n) == queries.normalize(name)), "same"
			)
			lines.append(f"  {name}" + ("" if relation == "same" else f" ({relation})"))
	else:
		lines = [f"Matched {count(len(names), 'published name')} by {match.how}. They may be unrelated companies:"]
		lines += [f"  {n}" for n in names[:15]]
		if len(names) > 15:
			lines.append(f"  and {len(names) - 15} more")
	if match.group and match.group.note:
		lines.append(f"Note: {match.group.note}")
	if match.others:
		shown = "; ".join(match.others[:8]) + (f"; and {len(match.others) - 8} more" if len(match.others) > 8 else "")
		lines.append(sentence(f"Similar names not included: {shown}"))
		lines.append("Use --match words to include every name containing your words.")
	return lines


def volume_line(label: str, v: dict) -> str:
	if not v["transfers"]:
		return f"{label}: none."
	line = f"{label}: {num(v['unique_addresses'])} unique addresses in {count(v['transfers'], 'transfer')}."
	if v["cumulative_addresses"] != v["unique_addresses"]:
		line += f" Adding up repeat transfers of the same space gives {num(v['cumulative_addresses'])}."
	return line


# --- Shared lookups --------------------------------------------------------------------------


class Context:
	def __init__(self, args):
		self.args = args
		self.home = Path(args.db).parent if args.db else db.data_dir()
		self.path = Path(args.db) if args.db else self.home / "ipstory.db"
		self.con: sqlite3.Connection = None  # type: ignore[assignment]
		self.directory = Directory.load(self.home / "organizations.toml")

	def open(self, need_data: bool = True) -> sqlite3.Connection:
		if need_data and not self.path.exists():
			raise UserError(f"No database yet at {self.path}. Run: ipstory update")
		self.con = db.connect(self.path)
		if need_data:
			if not self.con.execute("SELECT 1 FROM transfers LIMIT 1").fetchone():
				raise UserError("The database has no transfers yet. Run: ipstory update")
			if db.get_meta(self.con, "build_version") != build.BUILD_VERSION:
				raise UserError("This database was built by another ipstory version. Run: ipstory rebuild")
		return self.con

	def prices(self) -> PriceModel | None:
		return self.price_model() if getattr(self.args, "value", False) else None

	def price_model(self) -> PriceModel:
		return PriceModel.load(self.home / "pricing.toml")

	def orgs(self, query: str) -> OrgMatch:
		match = queries.find_orgs(self.con, self.directory, query, self.args.match)
		if not match.ids:
			hints = queries.suggest_orgs(self.con, query)
			extra = " " + sentence(f"Similar published names: {'; '.join(hints)}") if hints else ""
			raise UserError(f"No published organization name matches {query!r}.{extra}")
		return match


def _date(text: str, month_day: str) -> str:
	"""Accept YYYY, YYYY-MM, or YYYY-MM-DD, completing short forms from month_day."""
	if not re.fullmatch(r"\d{4}(-(0[1-9]|1[0-2])(-(0[1-9]|[12]\d|3[01]))?)?", text):
		raise argparse.ArgumentTypeError(f"{text!r} is not a date. Use YYYY, YYYY-MM, or YYYY-MM-DD.")
	try:
		date.fromisoformat(text + "-01-01"[len(text) - 4 :])
	except ValueError:
		raise argparse.ArgumentTypeError(f"{text!r} is not a valid calendar date.") from None
	return text + month_day[len(text) - 4 :]


def since_date(text: str) -> str:
	return _date(text, "-01-01")


def until_date(text: str) -> str:
	result = _date(text, "-12-31")
	if len(text) == 7:
		return text + f"-{monthrange(int(text[:4]), int(text[5:7]))[1]:02d}"
	return result


def resource_arg(text: str) -> Resource:
	try:
		return parse_resource(text)
	except ValueError as exc:
		raise argparse.ArgumentTypeError(str(exc)) from None


def resource_or_host(text: str) -> Resource | str:
	"""Like resource_arg, but host names pass through. They are looked up later, not while parsing."""
	return text.rstrip(".") if hostname.is_hostname(text) else resource_arg(text)


def positive(text: str) -> int:
	value = int(text.replace(",", "").replace("_", ""))
	if value < 0:
		raise argparse.ArgumentTypeError("must not be negative")
	return value


def common_filters(args) -> Filters:
	return Filters(
		since=args.since,
		until=args.until,
		inter_rir=getattr(args, "inter_rir", False),
		type=TYPES.get(getattr(args, "type", None)),
		registry=getattr(args, "registry", None),
		min_addresses=getattr(args, "min_addresses", None),
	)


def valued(row: sqlite3.Row, prices: PriceModel | None) -> dict:
	item = queries.as_dict(row)
	if prices:
		estimate = None if row["same_org"] else prices.estimate(row["addresses"], row["date"])
		item["estimated_market_value"] = estimate
	return item


# --- Commands --------------------------------------------------------------------------------


def say(message: str) -> None:
	print(message, file=sys.stderr, flush=True)


def _finish_import(ctx: Context, changed: bool, errors: list[str]) -> Output:
	con = ctx.con
	empty = not con.execute("SELECT 1 FROM transfers LIMIT 1").fetchone()
	stale = db.get_meta(con, "build_version") != build.BUILD_VERSION
	out = Output()
	if (changed or empty or stale) and con.execute("SELECT 1 FROM source_records LIMIT 1").fetchone():
		say("Rebuilding history from source records. This usually takes under a minute.")
		counts = build.rebuild(con, ctx.directory)
		db.set_meta(con, "build_version", build.BUILD_VERSION)
		out.text = [
			f"Done. {num(counts['transfers'])} transfers reconciled from {num(counts['claims'])} registry entries."
		]
		out.data = counts
	else:
		out.text, out.data = ["Done. No transfer records changed."], {}
	if errors:
		out.text.append(f"{count(len(errors), 'source')} failed. Run the command again to retry:")
		out.text += errors
		ctx.args.exit_code = 1
	out.data = {**out.data, "errors": errors}
	return out


def cmd_update(ctx: Context) -> Output:
	ctx.open(need_data=False)
	return _finish_import(ctx, *ingest.update(ctx.con, say, force=ctx.args.force))


def cmd_import_history(ctx: Context) -> Output:
	con = ctx.open(need_data=False)
	if not con.execute("SELECT 1 FROM snapshots LIMIT 1").fetchone():
		raise UserError("Import current data first. Run: ipstory update")
	return _finish_import(ctx, *ingest.import_history(con, ctx.home / "cache", say))


def cmd_rebuild(ctx: Context) -> Output:
	ctx.open(need_data=False)
	return _finish_import(ctx, True, [])


def registration_text(entries: list[dict], limit: int = 5) -> list[str]:
	lines = []
	for e in entries[:limit]:
		where = f", {e['country']}" if e["country"] else ""
		since = f", registration date {e['date']}" if e["date"] else ""
		lines.append(f"  {e['resource']}: {e['status']} by {rir(e['registry'])}{where}{since}")
	if len(entries) > limit:
		lines.append(f"  and {num(len(entries) - limit)} more entries")
	return lines


def link_text(p: dict) -> str | None:
	"""Explain how a transfer follows the previous one, whenever that is not self-evident."""
	before, now = p["previous_recipient"], p["source_now"]
	if p["link"] == "match" and queries.normalize(before) != queries.normalize(now):
		return f"Inferred link: {before} and {now} are treated as one organization by a curated group."
	if p["link"] == "returned":
		return (
			f"Unrecorded return: {now} had already passed this space to {before} on {p['previous_date']}. "
			"It probably came back without a published record, for example after a temporary transfer."
		)
	if p["link"] == "gap":
		return (
			f"Unexplained step: the last recorded recipient was {before} on {p['previous_date']}, "
			f"but the source here is {sentence(now)} A rename or an unpublished change is possible."
		)
	return None


def find_resource(target: Resource | str) -> tuple[Resource, list[str], dict]:
	"""The resource to query, plus text lines and JSON fields explaining a host name lookup."""
	if isinstance(target, Resource):
		return target, [], {}
	say(f"Looking up {target} in DNS.")
	first, *others = hostname.resolve(target)
	lines = [f"{target} points to {first} right now. The address may belong to a hosting company."]
	if others:
		lines.append(f"Other addresses, not searched: {', '.join(others)}.")
	return parse_resource(first), lines, {"hostname": target, "hostname_addresses": [first, *others]}


def live_lines(ctx: Context, res: Resource, data: dict) -> list[str]:
	try:
		live = rdap.lookup(ctx.con, res)
	except (FetchError, ValueError) as exc:
		data["live_registration"] = {"error": str(exc)}
		return ["", f"Live registration lookup failed: {exc}"]
	data["live_registration"] = live
	found = [r["name"] or r["handle"] or "unnamed" for r in live["registrants"]]
	# RIPE NCC lists maintainer objects as registrants too; hide them if a real name is present.
	names = ", ".join([n for n in found if not re.search(r"^MNT-|-MNT$", n, re.IGNORECASE)] or found) or "not published"
	lines = ["", f"Registered today, from a live registry lookup at {live['fetched_at'][:10]}:"]
	lines.append(f"  Range: {live['range']}")
	lines.append(f"  Registrant: {names}")
	if live["network_name"]:
		lines.append(f"  Network name: {live['network_name']}" + (f" ({live['country']})" if live["country"] else ""))
	return lines


def cmd_history(ctx: Context) -> Output:
	args = ctx.args
	res, host_lines, host_data = find_resource(args.resource)
	h = host_data | queries.history(ctx.con, res)
	rows, items = h.pop("rows"), h["transfers"]
	prices = ctx.prices()
	tracing = args.command == "trace"
	size = f", {count(res.size, 'address', 'addresses')}" if res.family == IPV4 else ""
	lines = [*host_lines, f"Transfer history of {res}{size}."]
	changes = sum(not r["same_org"] for r in rows)
	if rows:
		lines.append(f"{count(len(rows), 'recorded transfer')}, {num(changes)} between different organizations.")
		if res.size > 1 and res.family == IPV4 and h["transferred"]:
			share = 100 * h["transferred"] / res.size
			lines.append(f"{num(h['transferred'])} addresses, {share:.4g} percent, have changed hands at least once.")
	else:
		lines.append("No transfer of this space is recorded. Transfer logs begin between 2009 and 2018.")
	if h["iana"]:
		lines.append(
			f"IANA lists {h['iana']['octet']}.0.0.0/8 as {h['iana']['status'].lower()}: "
			f"{h['iana']['designation']}, {h['iana']['date']}."
		)
	if h["early_registrations"]:
		lines.append(f"Registered as of {h['early_registrations'][0]['as_of']}, before the transfer market:")
		lines += registration_text(h["early_registrations"], 3)
	total = len(items)
	shown = list(zip(rows, items, strict=True))[args.offset :]
	shown = shown[: args.limit] if args.limit else shown
	if total > len(shown):
		lines.append(f"Showing {len(shown)} of {num(total)} transfers. Use --limit 0 for all.")
	phrases = {
		"contains": f"This transfer covered a larger block containing {res}.",
		"within": f"This transfer covered part of {res}.",
		"overlaps": f"This transfer partly overlaps {res}.",
	}
	for i, (row, item) in enumerate(shown, args.offset + 1):
		if args.brief:
			lines.append(f"{i}. {brief_line(row)}")
		else:
			body = transfer_lines(row, i, prices)
			if item["relation"] in phrases and not (tracing and item["relation"] == "contains"):
				body.insert(1, phrases[item["relation"]])
			lines += ["", *body]
		lines += [text for text in map(link_text, item["previous"]) if text][:3]
		if prices:
			item["estimated_market_value"] = valued(row, prices)["estimated_market_value"]
	if h["withdrawn"]:
		lines += [
			"",
			"Records that registries published earlier and have since removed or re-dated (not counted above):",
		]
		for w in h["withdrawn"][:5]:
			lines.append(
				f"  {w['date']}: {w['resource']}, {w['source'] or 'not published'} to "
				f"{w['recipient'] or 'not published'}, last seen in {rir(w['published_by'])} data {w['last_seen']}"
			)
	if h["current_registrations"]:
		lines += ["", f"Registry statistics as of {h['current_registrations'][0]['as_of']}:"]
		lines += registration_text(h["current_registrations"])
		lines.append("  These statistics do not name the holder. Use --live to look it up.")
	if rows and res.size == 1:
		state = historical.replay(historical.reports(ctx.con, res))
		lines.append(sentence(f"Inferred last known holder: {state['inferred_holder'] or 'unknown'}"))
		h["inferred_last_holder"] = state["inferred_holder"]
		h["inferred_holder_issues"] = state["issues"]
		if state["issues"]:
			lines.append("Historical uncertainty: " + ", ".join(i.replace("_", " ") for i in state["issues"]) + ".")
	if args.live:
		lines += live_lines(ctx, res, h)
	if h["outside_context"]:
		lines += ["", "Outside context, not from registry data:"]
		for note in h["outside_context"][:5]:
			lines += [f"  {note['resource']}: {note['text']}; {note['detail']}.", f"  Source: {note['url']}"]
	for key in ("early_registrations", "current_registrations"):
		for entry in h[key]:
			entry.pop("range")
	return Output(lines, h, items)


def cmd_transfers(ctx: Context) -> Output:
	args, f = ctx.args, common_filters(ctx.args)
	matches = {}
	for option, target in (("source", "source"), ("recipient", "recipient"), ("org", "either")):
		if text := getattr(args, option):
			matches[option] = ctx.orgs(text)
			setattr(f, target, set(matches[option].ids))
	f.family = FAMILY_IDS.get(args.family)
	f.tag = "forfeiture" if args.forfeitures else None
	f.within = args.within
	total, rows = queries.search(ctx.con, f, args.sort, args.limit, args.offset)
	prices = ctx.prices()
	lines = [f"{count(total, 'matching transfer')}."]
	if total:
		_, everything = queries.search(ctx.con, f, "date")
		lines.append(volume_line("IPv4", queries.volume(everything)))
	for match in matches.values():
		lines += org_lines(match)
	if f.type:
		lines.append("Note: APNIC and LACNIC label every record a resource transfer, including mergers.")
	items = [valued(r, prices) for r in rows]
	names = {k: list(m.ids.values()) for k, m in matches.items()}
	return Output(
		lines + listing(args, rows, total, prices), {"total": total, "matched_names": names, "transfers": items}, items
	)


def cmd_org(ctx: Context) -> Output:
	args = ctx.args
	match = ctx.orgs(args.name)
	ids = set(match.ids)
	s = queries.org_summary(ctx.con, ids, args.since, args.until)
	period = "".join([f" from {args.since}" if args.since else "", f" to {args.until}" if args.until else ""])
	title = match.group.name if match.group else args.name
	lines = [f"{title}: recorded IPv4 transfers{period}.", volume_line("Received", s["received"])]
	lines.append(volume_line("Sent", s["sent"]))
	net = s["received"]["cumulative_addresses"] - s["sent"]["cumulative_addresses"]
	lines.append(f"Net change through transfers: {'plus' if net >= 0 else 'minus'} {num(abs(net))} addresses.")
	if s["internal"]["transfers"]:
		lines.append(volume_line("Moved between the matched names, not counted above", s["internal"]))
	lines.append(
		f"Inferred: {num(s['still_recorded_with'])} addresses have this organization as their latest recorded "
		"recipient, at any date. Space never transferred is not included."
	)
	if s["other_resources"]:
		kinds = [
			f"{num(v)} {k.replace('transfers', 'transfer') if v == 1 else k}" for k, v in s["other_resources"].items()
		]
		lines.append("Also: " + ", ".join(kinds) + ".")
	lines += ["", *org_lines(match)]
	if match.group:
		for note in match.group.context:
			lines += [f"Outside context: {note['text']}", f"Source: {note['url']}"]
	for title, key in (
		("Largest sources, by unique addresses:", "top_sources"),
		("Largest recipients, by unique addresses:", "top_recipients"),
	):
		if s[key]:
			lines += ["", title]
			lines += [
				f"{i}. {o['organization'] or 'not published'}: {num(o['unique_addresses'])} in "
				f"{count(o['transfers'], 'transfer')}"
				for i, o in enumerate(s[key], 1)
			]
	if s["by_year"]:
		lines += ["", "By year, adding up every transfer:"]
		lines += [f"{y['year']}: received {num(y['received'])}, sent {num(y['sent'])}" for y in s["by_year"]]
	f = Filters(either=ids, since=args.since, until=args.until)
	total, rows = queries.search(ctx.con, f, args.sort, args.limit, args.offset)
	prices = ctx.prices()
	heading = {"newest": "newest first", "date": "oldest first", "size": "largest first"}[args.sort]
	lines += ["", f"Transfers, {heading}:", *listing(args, rows, total, prices)]
	items = [valued(r, prices) for r in rows]
	context = match.group.context if match.group else []
	data = {
		"query": args.name,
		"matched_by": match.how,
		"matched_names": list(match.ids.values()),
		"similar_names_not_included": match.others,
		"outside_context": context,
		**s,
		"transfers": items,
	}
	return Output(lines, data, items)


def cmd_leaderboard(ctx: Context) -> Output:
	args = ctx.args
	side = "src" if args.senders else "dst"
	ranking = queries.leaderboard(ctx.con, side, common_filters(args), args.by, args.universities)
	page = ranking[args.offset :][: args.limit or None]
	verb = "sent" if args.senders else "received"
	measure = {"unique": "unique addresses", "volume": "total volume", "count": "number of transfers"}[args.by]
	lines = [f"Organizations that {verb} the most IPv4 space, by {measure}."]
	lines.append("Transfers within one organization are excluded. Mergers are included unless --type is given.")
	if args.universities:
		lines.append(
			"Universities are recognized by words in their names, so some are missed and some are not schools."
		)
	lines.append(f"Showing {len(page)} of {num(len(ranking))} organizations.")
	for i, o in enumerate(page, args.offset + 1):
		extra = o["cumulative_addresses"] != o["unique_addresses"]
		lines.append(
			f"{i}. {o['organization'] or 'Name not published'}: {num(o['unique_addresses'])} unique addresses, "
			f"{count(o['transfers'], 'transfer')}"
			+ (f", {num(o['cumulative_addresses'])} counting repeats" if extra else "")
		)
	flat = [{**o, "published_names": "; ".join(o["published_names"])} for o in page]
	return Output(lines, {"total": len(ranking), "organizations": page}, flat)


def cmd_legacy(ctx: Context) -> Output:
	args = ctx.args
	if not ctx.con.execute("SELECT 1 FROM delegations WHERE layer = 'baseline' LIMIT 1").fetchone():
		say("Early registration data is missing, so original blocks are unknown. Run: ipstory import-history")
	if args.resource is None:
		ranking = queries.legacy_ranking(ctx.con, args.all)
		page = ranking[args.offset :][: args.limit or None]
		what = "Legacy /8 blocks" if args.all else "/8 blocks registered as one undivided entry in 2003 and 2004 data"
		lines = [
			f"{what}, most fragmented first.",
			"Pieces are runs of neighbouring space with one holder in current registry statistics.",
			f"Showing {len(page)} of {len(ranking)}.",
		]
		for i, b in enumerate(page, args.offset + 1):
			source = f", first recorded source mostly {b['main_first_source']}" if b["main_first_source"] else ""
			lines.append(
				f"{i}. {b['block']}: {count(b['current_fragments'], 'piece')}, "
				f"{count(b['current_holders'], 'holder')}, {b['percent_transferred']} percent transferred in "
				f"{count(b['transfers'], 'transfer')}{source}"
			)
		return Output(lines, ranking, page)
	if args.resource.family != IPV4:
		raise UserError("Legacy analysis covers IPv4 only.")
	d = queries.legacy_detail(ctx.con, args.resource)
	lines = [
		f"Legacy analysis of {d['query']}.",
		f"{num(d['unique_addresses'])} of {num(d['size'])} addresses, {d['percent_transferred']} percent, have "
		f"changed hands at least once, in {count(d['transfers'], 'transfer')}.",
	]
	if d["cumulative_addresses"] != d["unique_addresses"]:
		lines.append(f"Counting repeat transfers of the same space: {num(d['cumulative_addresses'])}.")
	if d["iana"]:
		lines.append(f"IANA status: {d['iana']['status'].lower()}, {d['iana']['designation']}, {d['iana']['date']}.")
	if d["early_registrations"]:
		lines.append(f"Registered as of {d['early_registrations'][0]['as_of']}:")
		lines += registration_text(d["early_registrations"])
		if d["early_registration_count"] > 5:
			lines.append(f"  {num(d['early_registration_count'])} entries in total")
	if d["current_fragments"]:
		where = ", ".join(f"{rir(k)} {num(v)}" for k, v in d["current_registries"].items())
		lines.append(
			f"Now split into {count(d['current_fragments'], 'piece')} with {count(d['current_holders'], 'holder')}."
		)
		lines.append(f"Registry entries: {where}.")
	top = args.limit or None
	if d["first_recorded_sources"]:
		lines += ["", "First recorded sources, not proof of original allocation holders:"]
		lines += [f"{o['organization']}: {num(o['addresses'])}" for o in d["first_recorded_sources"][:top]]
	if d["recipients"]:
		lines += ["", "Recipients, including later resales:"]
		for i, o in enumerate(d["recipients"][:top], 1):
			dates = o["first_date"] if o["first_date"] == o["last_date"] else f"{o['first_date']} to {o['last_date']}"
			lines.append(
				f"{i}. {o['organization'] or 'not published'}: {num(o['unique_addresses'])} addresses, "
				f"{count(o['transfers'], 'transfer')}, {dates}"
			)
		lines += ["", "By year:"]
		lines += [
			f"{y['year']}: {num(y['unique_addresses'])} addresses, {count(y['transfers'], 'transfer')}"
			for y in d["by_year"]
		]
		lines += ["", f"For each transfer: ipstory history {d['query']} --limit 0"]
	return Output(lines, d, d["recipients"])


def cmd_flips(ctx: Context) -> Output:
	args = ctx.args
	f = common_filters(args)
	items = queries.flips(ctx.con, args.days, f, args.type == "resource")
	lines = [f"Space received and passed on by the same organization within {count(args.days, 'day')}."]
	lines.append("This shows timing only. It does not show that anything was sold.")
	if args.by_org:
		ranking = queries.flips_by_org(items)
		page = ranking[args.offset :][: args.limit or None]
		lines.append(f"IPv4 only. Showing {len(page)} of {num(len(ranking))} organizations.")
		lines += [
			f"{i}. {o['organization']}: {count(o['flips'], 'flip')}, {num(o['unique_addresses'])} unique addresses, "
			f"median {count(o['median_days'], 'day')} held"
			for i, o in enumerate(page, args.offset + 1)
		]
		return Output(lines, {"total": len(ranking), "organizations": page}, page)
	if f.min_addresses:
		items = [i for i in items if (i["addresses"] or 0) >= f.min_addresses]
	items.sort(
		key={
			"size": lambda i: -(i["addresses"] or 0),
			"days": lambda i: i["days"],
			"newest": lambda i: -int(i["passed_on"].replace("-", "")),
		}[args.sort]
	)
	page = items[args.offset :][: args.limit or None]
	page = [{k: v for k, v in i.items() if k not in ("entity", "ranges")} for i in page]
	lines.append(f"Showing {len(page)} of {num(len(items))}.")
	for i, x in enumerate(page, args.offset + 1):
		what = ", ".join(x["resources"][:3]) + (
			f" and {len(x['resources']) - 3} more" if len(x["resources"]) > 3 else ""
		)
		size = f", {count(x['addresses'], 'address', 'addresses')}" if x["addresses"] else ""
		mergers = x["types"].count("MERGER_ACQUISITION")
		lines += [
			"",
			f"{i}. {x['intermediary']} held {what}{size} for {count(x['days'], 'day')}",
			f"Received {x['received']} from {x['from'] or 'not published'}",
			f"Passed on {x['passed_on']} to {x['to'] or 'not published'}",
		]
		if mergers:
			lines.append(f"{'Both steps were' if mergers == 2 else 'One step was'} reported as merger or acquisition.")
		lines.append(f"Records: {', '.join(x['transfer_ids'])}")
	flat = [
		{
			**x,
			"resources": "; ".join(x["resources"]),
			"types": "; ".join(x["types"]),
			"transfer_ids": "; ".join(x["transfer_ids"]),
		}
		for x in page
	]
	return Output(lines, {"total": len(items), "flips": page}, flat)


def cmd_churn(ctx: Context) -> Output:
	args = ctx.args
	items = queries.churn(ctx.con, FAMILY_IDS[args.family], args.min_addresses or 1, args.limit, args.offset)
	lines = [
		"Blocks that changed hands most often, by recorded changes of holder.",
		"Moves within one organization, and repeat transfers to the same recipient, are not counted.",
	]
	for i, b in enumerate(items, args.offset + 1):
		size = f", {count(b['addresses'], 'address', 'addresses')}" if b["addresses"] else ""
		lines += ["", f"{i}. {b['resource']}{size}: {count(b['changes'], 'change')} of holder"]
		lines.append(f"First recorded source: {b['first_holder'] or 'not published'}")
		lines += [f"{c['date']}: to {c['recipient'] or 'not published'}" for c in b["chain"]]
	flat = [{**b, "chain": "; ".join(f"{c['date']} {c['recipient']}" for c in b["chain"])} for b in items]
	return Output(lines, items, flat)


def cmd_trends(ctx: Context) -> Output:
	args = ctx.args
	rows = queries.trends(ctx.con, common_filters(args), args.monthly)
	lines = ["IPv4 transfer volume by " + ("month." if args.monthly else "year.")]
	lines.append("Volume adds up every transfer. Unique counts each address once per period.")
	if rows:
		lines.append(f"The last period, {rows[-1]['period']}, may be incomplete.")
	for r in rows:
		if args.inter_rir:
			lines.append(
				f"{r['period']}: {num(r['inter_rir_addresses'])} addresses, "
				f"{count(r['inter_rir_transfers'], 'transfer')} between registries"
			)
			for route, size in r["inter_rir_routes"].items():
				a, b = route.split(" to ")
				lines.append(f"  {rir(a)} to {rir(b)}: {num(size)}")
		else:
			lines.append(
				f"{r['period']}: volume {num(r['cumulative_addresses'])}, unique {num(r['unique_addresses'])}, "
				f"{count(r['transfers'], 'transfer')}, between registries {num(r['inter_rir_addresses'])}"
			)
	flat = [{k: v for k, v in r.items() if k != "inter_rir_routes"} for r in rows]
	return Output(lines, rows, flat)


def cmd_show(ctx: Context) -> Output:
	found = queries.show(ctx.con, ctx.args.id)
	if not found:
		raise UserError(f"No transfer has the ID {ctx.args.id}. IDs look like T1a2b3c4d.")
	row = found.pop("row")
	lines = [*transfer_lines(row, None, ctx.prices()), "", "Source records, exactly as published:"]
	for e in found["evidence"]:
		copies = f", listed {e['copies']} times" if e["copies"] > 1 else ""
		lines.append(
			f"{rir(e['registry'])}{copies}, seen in files from {e['first_seen'][:10]} to {e['last_seen'][:10]}:"
		)
		lines.append(e["raw_json"])
		e["record"] = json.loads(e.pop("raw_json"))
	if found["earlier_versions"]:
		lines += ["", "Earlier versions, since replaced by the registry:"]
		for v in found["earlier_versions"]:
			lines.append(
				f"{rir(v['registry'])} until at least {v['last_seen']}: {v['date']}, "
				f"{TYPE_TEXT.get(v['type'], v['type'])}, "
				f"{v['source'] or 'not published'} to {v['recipient'] or 'not published'}"
			)
	return Output(lines, found, [found["transfer"]])


def cmd_whois(ctx: Context) -> Output:
	data: dict = {}
	res, host_lines, host_data = find_resource(ctx.args.resource)
	lines = live_lines(ctx, res, data)[1:]
	if "error" in data["live_registration"]:
		raise UserError(lines[0])
	result = host_data | data["live_registration"]
	return Output(host_lines + lines, result, [result])


def cmd_stats(ctx: Context) -> Output:
	s = queries.stats(ctx.con)
	lines = [
		f"{num(s['transfers'])} transfers between {num(s['organizations'])} published organization names.",
		volume_line("IPv4, excluding moves within one organization", s["ipv4"]),
		"By resource: " + ", ".join(f"{k} {num(v)}" for k, v in s["by_family"].items()) + ".",
		"By reported type: " + ", ".join(f"{TYPE_TEXT.get(k, k)} {num(v)}" for k, v in s["by_type"].items()) + ".",
		f"Within one organization: {num(s['same_organization'])}. Missing a party name: {num(s['missing_party'])}.",
		"Between registries: " + ", ".join(f"{REPORTERS[k]} {num(v)}" for k, v in s["inter_rir"].items()) + ".",
		"",
		"Sources:",
	]
	for r in s["snapshots"]:
		lines.append(
			f"{rir(r['registry'])}: transfers {r['first_transfer']} to {r['last_transfer']}, "
			f"{num(r['distinct_records'])} distinct records from {count(r['files'], 'file')}, "
			f"newest file {r['newest_file'][:10]}"
		)
	for r in s["registrations"]:
		label = "Current registrations" if r["layer"] == "current" else "Early registrations"
		lines.append(f"{label}: {num(r['entries'])} entries as of {r['as_of']}")
	if len(s["registrations"]) < 2:
		lines.append("Early registrations and archived logs are not imported. Run: ipstory import-history")
	lines.append(f"Database: {ctx.path}, {ctx.path.stat().st_size / 1e6:,.0f} megabytes")
	return Output(lines, s, s["snapshots"])


def cmd_groups(ctx: Context) -> Output:
	lines = [
		"Curated organization groups. Names in a group are treated as one organization.",
		f"To add your own, create {ctx.home / 'organizations.toml'} and run: ipstory rebuild",
	]
	for g in ctx.directory.groups:
		lines += ["", f"{g.name}:"] + [f"  {n}" + ("" if r == "same" else f" ({r})") for n, r in g.members.items()]
		if g.note:
			lines.append(f"  Note: {g.note}")
	rows = [{"group": g.name, "name": n, "relation": r} for g in ctx.directory.groups for n, r in g.members.items()]
	return Output(lines, rows, rows)


def cmd_pricing(ctx: Context) -> Output:
	model = ctx.price_model()
	lines = [
		"IPv4 price model used by --value. These are estimates, not transaction prices.",
		f"Model: {model.origin}. To change it, create {ctx.home / 'pricing.toml'}",
		f"Prices are {model.currency} per address, joined by straight lines between dates.",
		f"Low and high estimates are {model.spread:.0%} below and above. Nothing is estimated before the first date.",
		"IPv6 and AS numbers are never valued.",
	]
	rows = []
	for name, minimum, points in model.classes:
		lines += ["", f"Blocks {name}:"]
		for day, price, source in points:
			lines.append(f"  {day}: {price:g}, source {source}")
			rows.append({"class": name, "min_addresses": minimum, "date": str(day), "price": price, "source": source})
	lines += ["", "Sources:"] + [f"  {k}: {v}" for k, v in model.sources.items()]
	return Output(
		lines, {"spread": model.spread, "currency": model.currency, "points": rows, "sources": model.sources}, rows
	)


# --- Parser ----------------------------------------------------------------------------------


def cmd_historical(ctx: Context) -> Output:
	args = ctx.args
	if args.command == "snapshot":
		data = historical.snapshot(ctx.con, args.resource, args.at)
	elif args.command == "diff":
		data = historical.diff(ctx.con, args.resource, args.from_date, args.to_date)
	else:
		match = ctx.orgs(args.name)
		data = historical.organization(ctx.con, set(match.ids), args.command, getattr(args, "at", None))
		data.update(
			query=args.name,
			matched_by=match.how,
			matched_names=list(match.ids.values()),
			similar_names_not_included=match.others,
		)
	identities = {r["name"]: (r["entity"], r["label"]) for r in ctx.con.execute("SELECT * FROM orgs")}
	data["summary"] = historical_output.summarize(data, args.command, identities)
	lines = [f"Historical {args.command}: {data['query']}."]
	if data.get("at"):
		lines.append(f"Through the end of {data['at']} UTC.")
	if args.command == "diff":
		lines.append(f"Comparing the ends of {data['from']} and {data['to']} UTC.")
	detail_limit = args.limit if args.limit is not None else 50
	summary_limit = (args.limit if args.limit is not None else 10) if not args.details else 10
	lines += historical_output.summary_lines(
		data["summary"], args.command, summary_limit, 0 if args.details else args.offset
	)
	lines.append("Inferred from reports; never a verified registrant. Earlier and unpublished history remain unknown.")
	if args.command == "ancestors":
		lines.append("Grouped by earliest recorded source of space received; original allocation holders are unknown.")
	elif args.command == "descendants":
		lines.append("Grouped by latest inferred recipient of space sent, including returns and gaps in the chain.")
	elif args.command == "portfolio":
		lines.append("Transfer portfolio only. Other holdings are unknown.")
	missing = [rir(c["registry"]) for c in data["registry_coverage"] if not c["imported"]]
	if missing:
		lines.append("No imported transfer file: " + "; ".join(missing) + ".")
	if args.command in ("descendants", "ancestors", "portfolio"):
		if args.details:
			lines += org_lines(match)
		else:
			lines.append(f"Matched {len(match.ids)} published names by {match.how}. Use --details to list them.")
			if match.how == "words":
				lines.append("Word matches may be unrelated organizations.")
			if match.group and match.group.note:
				lines.append("Organization grouping note: " + match.group.note)
			if match.others:
				lines.append(f"Similar names not included: {len(match.others)}. Use --details to list them.")
	rows = data["segments"]
	page = rows[args.offset :][: detail_limit or None]
	if args.details and args.format == "text":
		details = historical_output.coalesce(rows)
		shown = details[args.offset :][: detail_limit or None]
		lines.append(f"Showing {len(shown)} of {len(details)} provenance intervals. Use --details --limit 0 for all.")
		for r in shown:
			amount = historical_output.quantity(r["family"], int(r["units"]))
			if args.command == "diff":
				lines.append(
					f"{r['resource']}: {r['before']['inferred_holder'] or 'Unknown'} to "
					f"{r['after']['inferred_holder'] or 'Unknown'}; {amount}."
				)
				issues = sorted(set(r["before"]["issues"] + r["after"]["issues"]))
			else:
				lines.append(f"{r['resource']}: inferred holder {r['inferred_holder'] or 'Unknown'}; {amount}.")
				if args.command == "ancestors":
					lines.append(sentence(f"First recorded source: {r['first_recorded_source'] or 'Unknown'}"))
				if r.get("relationship") == "possible_holding":
					lines.append("Possible holding only; excluded from totals.")
				if r["candidate_holders"] and r["status"] == "unknown":
					lines.append(sentence("Candidate holders: " + "; ".join(r["candidate_holders"])))
				issues = r["issues"]
			if issues:
				lines.append("Uncertainty: " + ", ".join(i.replace("_", " ") for i in issues) + ".")
		if data.get("registration_observations"):
			lines.append("Registration observations, not named historical holders:")
			lines += registration_text(data["registration_observations"])
	elif args.format == "text":
		lines.append("Use --details for individual intervals and their qualifications.")
	data.update(total_intervals=len(rows), segments=page)
	# Repeat limitations in CSV so exported interval rows retain their epistemic status.
	flat = [
		{
			"query": data["query"],
			"command": args.command,
			"at": data.get("at"),
			"from": data.get("from"),
			"to": data.get("to"),
			"limitations": data["limitations"],
			"registry_coverage": data["registry_coverage"],
			**r,
		}
		for r in page
	]
	if not flat:
		flat = [
			{"query": data["query"], "command": args.command, "limitations": data["limitations"], "total_intervals": 0}
		]
	return Output(lines, data, flat)


EXAMPLES = """examples:
  ipstory update
  ipstory trace 9.9.9.9
  ipstory trace dropbox.com
  ipstory history 45.62.56.0/21
  ipstory org "Amazon" --since 2020
  ipstory transfers --to "SpaceX" --sort size
  ipstory transfers --since 2025 --min-addresses 65536 --value
  ipstory leaderboard --senders --universities
  ipstory legacy 9.0.0.0/8
  ipstory flips --days 90 --by-org
  ipstory trends --inter-rir

Run "ipstory COMMAND --help" for the options of one command."""


def make_parser() -> argparse.ArgumentParser:
	plain = {"color": False} if sys.version_info >= (3, 14) else {}

	def options(*parents, **kw) -> argparse.ArgumentParser:
		return argparse.ArgumentParser(add_help=False, parents=parents, **kw)

	output = options()
	output.add_argument("--format", choices=["text", "json", "csv"], default="text", help="output format")
	output.add_argument("--json", dest="format", action="store_const", const="json", help="same as --format json")
	output.add_argument("--csv", dest="format", action="store_const", const="csv", help="same as --format csv")
	output.add_argument("--db", metavar="FILE", default=os.environ.get("IPSTORY_DB"), help="database file to use")

	def paging(limit: int) -> argparse.ArgumentParser:
		p = options()
		p.add_argument(
			"--limit", type=positive, default=limit, help=f"most results to show, 0 for all (default {limit})"
		)
		p.add_argument("--offset", type=positive, default=0, help="skip this many results")
		return p

	dates = options()
	dates.add_argument("--since", type=since_date, metavar="DATE", help="YYYY, YYYY-MM, or YYYY-MM-DD")
	dates.add_argument("--until", type=until_date, metavar="DATE", help="same forms; includes the whole period")
	kinds = options()
	kinds.add_argument("--type", choices=list(TYPES), help="reported type of transfer")
	kinds.add_argument("--registry", choices=list(RIR_LABELS), help="registry on either side")
	kinds.add_argument("--min-addresses", type=positive, metavar="N", help="IPv4 blocks of at least N addresses")
	inter = options()
	inter.add_argument("--inter-rir", action="store_true", help="only transfers between registries")
	value = options()
	value.add_argument("--value", action="store_true", help="add estimated IPv4 market values (never sale prices)")
	brief = options()
	brief.add_argument("--brief", action="store_true", help="one line per transfer")
	match = options()
	match.add_argument(
		"--match",
		choices=["auto", "words", "exact"],
		default="auto",
		help="auto uses a curated group if there is one, words finds every name containing the words, "
		"exact finds one name",
	)
	live = options()
	live.add_argument("--live", action="store_true", help="also ask the registry who holds it today (uses the network)")

	parser = argparse.ArgumentParser(
		prog="ipstory",
		description="Search the recorded history of IPv4, IPv6, and AS number transfers.",
		epilog=EXAMPLES,
		formatter_class=argparse.RawDescriptionHelpFormatter,
		**plain,
	)
	parser.add_argument("--version", action="version", version=f"ipstory {__version__}")
	commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)

	def add(name: str, run, text: str, *parents) -> argparse.ArgumentParser:
		p = commands.add_parser(
			name, help=text, description=text[0].upper() + text[1:] + ".", parents=[*parents, output], **plain
		)
		p.set_defaults(run=run)
		return p

	p = add("update", cmd_update, "download new data from all five registries and rebuild")
	p.add_argument("--force", action="store_true", help="download everything again and accept files that shrank")
	add("import-history", cmd_import_history, "import archived transfer logs and early registrations (about 200 MB)")
	historical_view = options()
	historical_view.add_argument(
		"--details", action="store_true", help="show individual provenance intervals after the summary"
	)
	historical_view.add_argument(
		"--limit",
		type=positive,
		default=None,
		help="maximum results, 0 for all; default 10 text summary groups or 50 intervals",
	)
	historical_view.add_argument("--offset", type=positive, default=0, help="skip results in the selected view")
	for name in ("snapshot", "diff"):
		p = add(name, cmd_historical, "reconstruct historical intervals from reported transfers", historical_view)
		p.add_argument("resource", type=resource_arg)
		if name == "snapshot":
			p.add_argument("--at", required=True, type=until_date, help="end of YYYY, YYYY-MM, or YYYY-MM-DD UTC")
		else:
			p.add_argument("--from", dest="from_date", required=True, type=until_date, metavar="DATE")
			p.add_argument("--to", dest="to_date", required=True, type=until_date, metavar="DATE")
	for name in ("descendants", "ancestors", "portfolio"):
		p = add(name, cmd_historical, "reconstruct organization address provenance", match, historical_view)
		p.add_argument("name", help="organization name or curated group")
		if name == "portfolio":
			p.add_argument(
				"--at", type=until_date, help="end of YYYY, YYYY-MM, or YYYY-MM-DD UTC; default latest evidence"
			)
	p = add(
		"history",
		cmd_history,
		"every transfer touching an address, block, range, or AS number",
		paging(50),
		brief,
		value,
		live,
	)
	p.add_argument(
		"resource",
		type=resource_or_host,
		help="for example 9.0.0.0/8, 1.2.3.0-1.2.5.255, AS9168, or example.com (host names use the network)",
	)
	p = add(
		"trace", cmd_history, "follow one address through every block that contained it", paging(50), brief, value, live
	)
	p.add_argument(
		"resource", type=resource_or_host, help="for example 9.252.0.1, or example.com (host names use the network)"
	)
	p = add("org", cmd_org, "what an organization received and sent", dates, paging(10), brief, value, match)
	p.add_argument("name", help="organization name or curated group")
	p.add_argument("--sort", choices=list(queries.ORDERS), default="newest", help="order of the transfer list")
	p = add("transfers", cmd_transfers, "search transfers", dates, kinds, inter, paging(20), brief, value, match)
	p.add_argument("--from", dest="source", metavar="NAME", help="source organization")
	p.add_argument("--to", dest="recipient", metavar="NAME", help="recipient organization")
	p.add_argument("--org", metavar="NAME", help="organization on either side")
	p.add_argument("--family", choices=list(FAMILY_IDS), help="kind of resource")
	p.add_argument("--within", type=resource_arg, metavar="RESOURCE", help="only transfers touching this resource")
	p.add_argument("--forfeitures", action="store_true", help="only inferred government forfeitures")
	p.add_argument("--sort", choices=list(queries.ORDERS), default="newest", help="order of results")
	p = add(
		"leaderboard", cmd_leaderboard, "organizations that moved the most IPv4 space", dates, kinds, inter, paging(20)
	)
	side = p.add_mutually_exclusive_group()
	side.add_argument("--senders", action="store_true", help="rank by space sent")
	side.add_argument("--recipients", action="store_true", help="rank by space received (default)")
	p.add_argument("--by", choices=["unique", "volume", "count"], default="unique", help="what to rank by")
	p.add_argument("--universities", action="store_true", help="only names that look like universities")
	p = add(
		"legacy", cmd_legacy, "how an original legacy block was split up; without a block, rank them all", paging(20)
	)
	p.add_argument("resource", type=resource_arg, nargs="?", help="for example 9.0.0.0/8")
	p.add_argument("--all", action="store_true", help="rank every IANA legacy /8, not only single-holder blocks")
	p = add("flips", cmd_flips, "space passed on soon after it was received", dates, kinds, inter, paging(20))
	p.add_argument("--days", type=positive, default=90, help="longest holding time in days (default 90)")
	p.add_argument("--by-org", action="store_true", help="rank organizations instead of listing blocks")
	p.add_argument("--sort", choices=["size", "days", "newest"], default="size", help="order of results")
	p = add("churn", cmd_churn, "blocks that changed hands most often", paging(10))
	p.add_argument("--family", choices=list(FAMILY_IDS), default="ipv4", help="kind of resource (default ipv4)")
	p.add_argument("--min-addresses", type=positive, metavar="N", help="ignore smaller blocks")
	p = add("trends", cmd_trends, "transfer volume over time", dates, kinds, inter)
	p.add_argument("--monthly", action="store_true", help="by month instead of by year")
	p = add("show", cmd_show, "one transfer with its original source records", value)
	p.add_argument("id", help="record ID, for example T1a2b3c4d")
	p = add("whois", cmd_whois, "look up today's registrant at the registry (uses the network)")
	p.add_argument("resource", type=resource_or_host, help="address, block, AS number, or host name")
	add("stats", cmd_stats, "database contents and freshness")
	add("groups", cmd_groups, "list curated organization groups")
	add("pricing", cmd_pricing, "explain the price model behind --value")
	add("rebuild", cmd_rebuild, "recompute history from stored source records without downloading")
	return parser


NO_DATA_NEEDED = {"update", "import-history", "rebuild", "groups", "pricing"}


def flat_value(value: object) -> object:
	return json.dumps(value, ensure_ascii=False) if isinstance(value, dict | list) else value


def emit(out: Output, style: str) -> None:
	if style == "json":
		print(json.dumps(out.data, indent=2, ensure_ascii=False))
	elif style == "csv":
		fields = list(dict.fromkeys(k for row in out.rows for k in row))
		writer = csv.DictWriter(sys.stdout, fields, lineterminator="\n")
		writer.writeheader()
		writer.writerows({k: flat_value(v) for k, v in row.items()} for row in out.rows)
	else:
		print("\n".join(out.text))


def main(argv: list[str] | None = None) -> int:
	for stream in (sys.stdout, sys.stderr):
		if hasattr(stream, "reconfigure"):
			# Organization names contain every script; never fail on a legacy Windows code page.
			stream.reconfigure(encoding="utf-8", errors="replace")
	args = make_parser().parse_args(argv)
	args.exit_code = 0
	ctx = None
	try:
		ctx = Context(args)
		if args.command not in NO_DATA_NEEDED:
			ctx.open()
		emit(args.run(ctx), args.format)
		return args.exit_code
	except BrokenPipeError:
		# The reader (for example `more`) closed early. Point stdout at nothing so exit stays quiet.
		os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
		return 0
	except KeyboardInterrupt:
		say("Interrupted.")
		return 130
	except (UserError, FormatError, FetchError, RuntimeError, ValueError) as exc:
		say(f"Error: {exc}")
		return 1
	except sqlite3.OperationalError as exc:
		say(f"Database error: {exc}")
		return 1
	finally:
		if ctx and ctx.con:
			ctx.con.close()
