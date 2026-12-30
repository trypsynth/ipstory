# ipstory

A searchable history of who passed which Internet addresses to whom. ipstory downloads the public transfer logs of all five Regional Internet Registries into one local SQLite file and reconstructs what happened to each block.

It covers IPv4, IPv6, and AS numbers. It needs Python 3.12 or later and nothing else: no other packages, server, account, or key.

## Install and first run

You need [uv](https://docs.astral.sh/uv/).

    uv tool install ipstory
    ipstory update
    ipstory import-history

`update` downloads about 130 megabytes and takes about a minute. `import-history` is optional: it adds archived logs and registrations from 2003 and 2004, which `ipstory legacy` relies on. It takes a few minutes the first time, mostly waiting for AFRINIC's slow server. The database takes about 250 megabytes.

Run `ipstory update` again whenever you like. It downloads only files that changed.

## Things to try

    ipstory history 45.62.56.0/21 --live
    ipstory trace 9.252.0.1
    ipstory trace dropbox.com
    ipstory legacy 9.0.0.0/8
    ipstory org "Amazon" --since 2020
    ipstory transfers --to "SpaceX" --sort size
    ipstory transfers --since 2025 --min-addresses 65536 --value
    ipstory leaderboard --senders --universities
    ipstory flips --days 90 --by-org
    ipstory churn
    ipstory trends --inter-rir

[docs/EXAMPLES.md](https://github.com/trypsynth/ipstory/blob/main/docs/EXAMPLES.md) shows real answers to questions like these.

## Commands

- `history RESOURCE`: every transfer touching a block, range, address, or AS number.
- `trace ADDRESS`: the same for one address, through every block that contained it.
- `snapshot RESOURCE --at DATE`: disjoint historical intervals, with inferred holders and unknown history.
- `diff RESOURCE --from DATE --to DATE`: compare historical interval states at two period ends.
- `descendants ORGANIZATION`: latest inferred holders of space the organization sent, through splits and retransfers.
- `ancestors ORGANIZATION`: recorded predecessors of space the organization received.
- `portfolio ORGANIZATION [--at DATE]`: last recorded receipts still attributed to it, not complete holdings.
- `org NAME`: totals, main partners, yearly volume, and transfers of an organization.
- `transfers`: search by sender, recipient, date, size, type, registry, or resource.
- `leaderboard`: who sent or received the most.
- `legacy [BLOCK]`: how an original block was split up. Without a block, ranks all of them.
- `flips`: space passed on soon after it was received.
- `churn`: blocks that changed hands most often.
- `trends`: volume by year or month.
- `show ID`: one transfer with its untouched source records.
- `whois RESOURCE`: today's registrant, from a live lookup.
- `stats`, `groups`, `pricing`: what is in the database, and the assumptions behind it.
- `update`, `import-history`, `rebuild`: maintain the database.

`ipstory COMMAND --help` lists the options. Dates can be `2020`, `2020-05`, or `2020-05-17`. Resources can be `9/8`, `9.0.0.0/8`, `1.2.3.0-1.2.5.255`, `2001:db8::/32`, or `AS9168`. `history`, `trace`, and `whois` also accept a host name such as `dropbox.com`, which they look up in DNS first.

For historical commands, each date means the end of that UTC day, month, or year:

    ipstory snapshot 9/8 --at 2024-06 --json
    ipstory diff 9/8 --from 2020 --to 2026 --csv
    ipstory descendants IBM --limit 0
    ipstory ancestors Amazon
    ipstory portfolio "US Marshals Service" --at 2025

These are query examples, not captured results. Historical holders are inferred from reported transfers,
never verified registrants. Unknown ordering, missing steps, conflicting claims, and unknown prehistory
remain explicit. Address provenance survives splits, merges, and returns without counting the same
address twice. Historical JSON and CSV counts use decimal strings to preserve large IPv6 integers.
See [Historical reconstruction](docs/HISTORY.md) for exact command scopes, an invented worked example,
uncertainty rules, and local benchmark measurements. Existing databases need `ipstory rebuild` once.

Historical text starts with holder or transition summaries. Add `--details` for individual provenance
intervals; `--limit` and `--offset` page the selected view. JSON and CSV retain their interval data and
exact decimal-string counts. IPv6 text uses equivalent prefix quantities. See the
[local usability and correctness review](docs/HISTORY_REVIEW.md) for real captured examples, identity
contradiction findings, and before-and-after timing and memory measurements.

## Output

Text output is made for screen readers: one fact per line, no tables, colours, symbols, or moving progress bars. Add `--brief` for one line per transfer. Lists are short by default and say how to get more; `--limit 0` shows everything.

`--json` and `--csv` are for scripts. Progress and errors go to standard error, so piping stays clean. The exit code is 0 for success, 1 for a problem, and 2 for a mistyped command.

## Reading the results

- **Unique and cumulative.** "Unique addresses" counts each address once. "Adding up repeat transfers" counts an address every time it moves. ipstory shows both when they differ.
- **Reported and inferred.** The type of a transfer is what the registry reported. Anything ipstory worked out itself starts with "Inferred", "Unexplained step" or "Unrecorded return".
- **A transfer is not proof of a sale.** Registries do not publish prices or reasons.
- **Estimated values** appear only with `--value`, only for IPv4, and are never sale prices.
- **Names** are matched ignoring case, accents, punctuation, and spellings such as Limited and Ltd. Similar names are never merged by guesswork. A short list of curated groups, such as IBM or Amazon, joins known names, and output lists every name it used. `--match exact` or `--match words` bypasses the groups.

[docs/DATA_SOURCES.md](https://github.com/trypsynth/ipstory/blob/main/docs/DATA_SOURCES.md) explains what each registry leaves out.

## Your own groups and prices

Run `ipstory groups` or `ipstory pricing` to see the data folder. Files there override the built-in ones:

- `organizations.toml`: more groups. Copy the layout of `src/ipstory/data/organizations.toml`, then run `ipstory rebuild`.
- `pricing.toml`: your own price model. Start from `src/ipstory/data/pricing.toml`.

Set `IPSTORY_HOME` to move the data folder, or use `--db FILE` for a single command.

## How it works

1. `sources.py` and `ingest.py` download files and store every distinct record as published, with the dates it was first and last seen. Importing a file twice changes nothing.
2. `build.py` turns records into claims, joins claims about the same event, puts events in order, and replays them over the number space to learn who followed whom. All of this can be rebuilt offline with `ipstory rebuild`.
3. `queries.py` answers questions and `cli.py` words the answers.
4. `historical.py` sweeps interval endpoints and replays range-specific evidence for historical queries.

Ranges need not be CIDR blocks. Each is stored whole and also split into CIDR blocks for the index, so finding everything that overlaps a block takes at most 33 lookups for IPv4 (129 for IPv6) plus one range scan. In a test with 3 million synthetic transfers, a single-address lookup took about 0.2 milliseconds.

## Development

    uv run pytest
    uv run ruff format .
    uv run ruff check .

Tests use invented records with the same quirks as the real files, and need no network access.

## License

MIT. See [LICENSE](https://github.com/trypsynth/ipstory/blob/main/LICENSE). The license covers the code, not the registries' data. Each registry has its own terms, and RIPE NCC restricts republishing. See [docs/DATA_SOURCES.md](https://github.com/trypsynth/ipstory/blob/main/docs/DATA_SOURCES.md) before sharing a database.
