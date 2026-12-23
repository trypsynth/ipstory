# Historical reconstruction

These commands work offline on the imported database:

```sh
ipstory snapshot 9/8 --at 2024-06 --json
ipstory diff 9/8 --from 2020 --to 2026 --csv
ipstory descendants IBM --limit 0
ipstory ancestors Amazon --match auto
ipstory portfolio "US Marshals Service" --at 2025
ipstory snapshot 2001:db8::/32 --at 2020
ipstory diff AS64496-AS64511 --from 2019 --to 2026
```

These are query examples, not claims about the results in your database. IPv6 documentation addresses
and documentation ASNs are included to illustrate syntax.

Dates accept a year, month, or full date. Every endpoint means the end of that period in UTC,
including both endpoints' days. Thus `--from 2020` compares the state at the end of 2020, rather
than before 2020. February uses its actual last day; invalid full dates are errors. Reversed diff
endpoints return exit code 1; missing arguments and malformed dates return 2. Empty results succeed.
Without `--at`, portfolio uses the latest available transfer evidence, not a live lookup.

## What the commands count

All results consist of **disjoint intervals**, counted separately by family. A merge into a larger
transfer does not erase the histories of the smaller pieces. Returning to an earlier holder does not
create a second copy of the addresses. There are no address-by-address operations in production.

- `snapshot RESOURCE --at DATE` partitions the entire requested resource, including areas with no
  transfer history. Each interval gives its inferred last recipient or an unknown holder. A future
  source is never projected backward to fill an earlier unknown interval.
- `diff RESOURCE --from DATE --to DATE` uses a common partition and shows both endpoint states,
  including unchanged and unknown intervals. `holder_changed` is null if either endpoint lacks a
  unique inferred holder. `evidence_changed` can be true even when the holder is the same, for
  example after a transfer out and a recorded return. It compares evidence, not just net volume.
- `descendants ORGANIZATION` takes the union of the space the matched names are reported to have
  sent outside their entity, and partitions it by latest inferred recipient, including returns to
  the queried organization. It follows address intervals through every subsequent transfer,
  regardless of who appears as an intermediate source. A gap leaves a geographic relationship with
  uncertain continuity; it does not prove an unreported transfer or a corporate relationship.
- `ancestors ORGANIZATION` takes the union of space reported as received from outside the entity,
  including space subsequently sent away. Its additive summary partitions that union by earliest
  recorded source, which may be unknown. Each interval also lists `recorded_ancestors`: source names
  appearing in its history through the last receipt by a matched name. This list is unordered and
  can include the queried organization after returns. With ambiguous ordering these are possible
  predecessors, not a proven sequence. An ambiguous receipt includes every possible source in its
  entire overlapping date batch; reference-ID order never cuts off the candidate list. Later,
  unambiguously ordered sources after the last receipt are excluded. Transfer IDs preserve evidence. Counts
  for different intermediate ancestors must never be added together; their address sets can overlap.
- `portfolio ORGANIZATION [--at DATE]` selects intervals whose unique last reported recipient is a
  matched name. Ambiguous final states naming that organization as a candidate appear as
  `possible_holding`, excluded from `totals` and counted in `possible_totals`. This is a transfer
  portfolio, not a census of holdings. Source-only organizations can have empty portfolios.

The same `--match auto`, `--match words`, and `--match exact` behavior as `org` applies. Word matches
may include unrelated organizations; names are listed in text and JSON. Curated groups and normalized
names define entity continuity even with exact name selection. Internal entity transfers remain in
evidence and update the last published recipient name, but do not seed external ancestry or descendants.
Group membership is the database's current curated interpretation, not a dated corporate genealogy.

## Summary-first output

Text starts with absolute totals, distinct named organization counts, and the largest groups:
latest recipients for descendants, earliest recorded sources for ancestors, recipients within each
family for portfolio, holders for snapshot, and holder transitions for diff. Normalized names and
curated entities aggregate together; published names remain in JSON. Unknown attribution and unresolved
ambiguity are counted explicitly and excluded from named organization counts. Percentages use the
complete scope within that family, never a sum across IPv4, IPv6, and ASNs. Possible portfolio holdings
are separate; their percentages use the possible-holdings total. Rounded percentages may not sum to 100.

Diff distinguishes same inferred holder, different inferred holders, and unknown at either endpoint.
Changed evidence is a separate, potentially overlapping measure: an out-and-back transfer can change
evidence while leaving the same holder at both endpoints. Each transition also distinguishes changed
and unchanged evidence, including unknown-to-unknown results. Evidence qualifications include past
gaps or disagreements even if a later transfer establishes a unique inferred recipient.

Large IPv6 counts are spoken as equivalent /48 and /64 prefix quantities, with any remaining addresses
stated exactly. These are cardinality equivalents, not assertions of allocated or aligned prefixes.
IPv4 quantities say addresses; ASN quantities say AS numbers. Machine counts remain exact decimal strings.

Default text shows up to 10 summary groups. `--limit` and `--offset` page groups; `--limit 0` shows all.
Add `--details` for provenance intervals after the summary, including matched names, candidate holders,
and per-interval qualifications. In detail mode the summary keeps the 10 largest groups, while
`--limit` and `--offset` page intervals (default 50). Adjacent detail ranges coalesce only when every
state and provenance field agrees, including transfer IDs and identity evidence. Underlying rows survive.

JSON and CSV always retain interval detail; `--details` does not change them. Their existing field names,
decimal-string counts, 50-interval default, `--limit 0`, and offset behavior are preserved. JSON adds
a full-scope `summary`, alongside the existing `organizations`, `segments`, and `total_intervals` fields.
New `identity_resolutions` fields are additive. Totals and summaries always cover the complete scope,
even when interval rows are paged. CSV continues to carry uncertainty and provenance on each row.

## Evidence and uncertainty

An inferred holder is **never a verified registrant**. Every state has `verified_registrant: false`,
`history_complete: false`, and `prehistory: "unknown"`. A reported transfer is evidence of what the
registry said, not proof of continuous ownership, a sale, or an original allocation.

Reconstruction uses the reports retained in each registry's newest imported transfer file, applying
their effective transfer dates. It does not recreate what a registry's website said on the requested
date. Withdrawn and replaced claims remain available through `history` and `show`, but do not become
historical transfer events again. Registry production dates and the first and last reported transfer
dates are returned as coverage metadata. These dates do not establish complete coverage between them.
Missing registries, missing names, unpublished transactions, reallocation by a registry, and events
before the available logs remain possible. Even an unbroken reported chain has unknown prehistory.

Each interval retains its transfer IDs, original block metadata, and uncertainty codes:

- `ambiguous_order`: overlapping events cannot be uniquely ordered by meaningful timestamps or
  inferred recipient-to-source links, or the constraints form a cycle. The batch leaves an unknown
  holder and candidate recipients. Arbitrary IDs and alphabetical order never break the tie.
- `report_date_disagreement`: reconciled claims have different dates. Between their earliest and
  latest dates, `uncertain_transfer_date` leaves the holder unknown. Overlapping date windows are
  evaluated together. A later unambiguous report can establish a new inferred holder while the
  earlier uncertainty remains in the provenance.
- `missing_intermediate_transfer`: the next named source differs from the last inferred recipient.
  This includes possible unrecorded returns. The engine does not invent the missing events or dates.
- `unknown_intermediate_history` or `missing_party`: the chain cannot establish continuity because a
  holder or published party is missing.
- `contradictory_src_names`, `contradictory_dst_names`, or `registry_disagreement`: evidence conflicts
  after normalization and curated entity matching. Conflicting recipient names leave the holder
  unknown, retaining the candidate names, even though the conventional transfer view chooses a lead
  registry's name. Source contradictions qualify ancestry without silently rewriting the source.

Same-day recipient-to-source links are explicitly inferences. Distinct meaningful timestamps take
precedence over such links; RIPE NCC and LACNIC's fixed times are already discarded by the parsers.
Multiple possible orders remain unknown even when they might share a final recipient. This is a
deliberately conservative result, not a claim to enumerate all possible historical worlds.

Future-only reports are removed before an endpoint sweep. They cannot introduce spurious boundaries
into earlier snapshots, portfolio intervals, or diffs ending before those reports. Unrelated space
cannot affect those historical states. Coverage metadata can still change when new files are imported;
revised claims, newly matched counterpart reports, and changes to curated groups can legitimately
change interpretations of earlier evidence. This is reconstruction from current evidence, not immutable
historical knowledge.

## Identifiers and names in paired reports

Some foreign-registry reports put an organization handle in the `name` field. This is not automatically
a competing named claimant. The engine can interpret that field locally to a matched event when the
same party's own registry supplies one unambiguous named entity in that party slot and all reports agree
on registry direction. A bare identifier must match a supported registry-specific format and have no
published country. Formats currently cover numeric or legacy `-Z` ARIN handles and `ORG-...-RIPE` or
`ORG-...-AP` identifiers. An explicit `Name [identifier]` annotation also needs an exact normalized or
curated match to the own-registry name and the correct registry's identifier format. An explicit
`(legal name Name)` assertion needs the same exact named match.

Every resolution preserves both original reported strings, the registry, the method, and the claim and
source-record IDs in `identity_resolutions`. Inspect the untouched records with `ipstory show ID`.
The interpretation inherits the uncertainty of cross-registry event pairing. It is not independent
verification of identity or historical registration, and creates no global aliases or changes to
organization search membership. Unstructured acronyms, similar names, possible typos, conflicting
own-registry names, and incompatible registry directions remain unresolved. A handle in a different
event is not silently assigned this event's name. RDAP cache contents do not affect reconstruction.

See [the local review and captured output](HISTORY_REVIEW.md) for the measured before-and-after
breakdown across all five registries, unresolved examples, and performance comparisons.

The existing cross-registry reconciliation window is still an inference that two reports describe
the same event. It requires overlapping resources, matching registry direction (with the documented
route-conflict fallback), and nearby dates. Different reporting splits are partitioned before names
are assigned. Contradictory names and dates remain attached as evidence. A nearest-date pairing can
still be mistaken when repeated transactions lack distinguishing information; it is not verification.

Delegated statistics are **registration observations**, including anonymous holder IDs. Snapshot
returns only observations whose file `as_of` is no later than the endpoint, labelled by baseline or
current layer and observation date. An observation is not projected forward as a verified holder.
Overlapping observations from different registries are retained individually, without adding their
volumes to transfer totals. A delegation's registration date does not prove its holder at that earlier
date. `original_block_metadata` means a transfer report's original range, not an original allocation
to a named organization. The database contains no verified named original-allocation ledger.

JSON and CSV `units` and per-family totals are **decimal strings** for every family. This preserves
IPv6 counts, including 2^128, in consumers that cannot represent large JSON numbers exactly. SQLite
stores IPv6 endpoints as fixed 16-byte big-endian blobs; interval arithmetic and counts use Python
integers. IPv4 units are addresses; ASN units are AS numbers. IPv6 address counts are exact cardinalities,
not an economic measure comparable to IPv4 volumes. Never sum totals across families.

## Invented example: splits, retransfers, and a return

Suppose these are the only reports, with the dates shown:

```text
2000-01-01: A sends 10.0.0.0/16 to B
2001-01-01: B sends 10.0.0.0/18 to C
2002-01-01: C sends 10.0.0.0/20 to D
2003-01-01: D sends 10.0.0.0/22 to A
```

The descendants partition for A contains 49,152 addresses attributed to B, 12,288 to C,
3,072 to D, and 1,024 returned to A. The total remains 65,536. D's ancestors cover 4,096
addresses, with A as earliest recorded source and A, B, C as recorded predecessors. D's
latest transfer portfolio contains 3,072 addresses. None of those statements establishes
A's original allocation or any organization's complete holdings. These numbers are tested
against invented data; they are not real registry output.

## Implementation and validation

`historical.py` is shared by all five commands. It reuses reconciled events, organization identities,
resource parsing, the overlap index, registrations, and CLI output helpers. It does not treat the old
`segments` and `successions` indexes as historical truth: those retain only the final event or one
predecessor. The endpoint sweep produces atoms with identical covering evidence, then replays each
atom with unique topological ordering of overlapping date batches. These atoms keep distinct
provenance through later covering transfers. Counts are sums of disjoint interval lengths.

The sweep takes O(N log N + K) time before replay, where K is the total covering evidence across
the resulting intervals. Batch ordering is quadratic in overlapping batch depth. Organization queries
use the derived `historical_parties` index to seed the union of space mentioning matched names, including
names in conflicting claims. They use the existing CIDR overlap index to load every transfer intersecting
that union, not just direct counterparties. Covering merges, later splits, gaps, and returns remain in
the selected history. Resource queries also use the overlap index. No work
depends on how many individual addresses a range contains. Very deep overlapping histories can be
expensive, and interval output can be large.

This change also fixes the earlier reconciliation of different recipient subranges into one holder,
overlapping duplicate claims being counted separately, and same-day transactions with distinct real
timestamps being collapsed. Timestamp precedence now also applies to the existing succession builder.
Registration lookup no longer assumes entries from different registries cannot overlap. Single-address
`trace` and `history` use the new engine for their final inferred holder, so an arbitrary same-day sort
does not decide that answer. Reference generation retains old IDs and now terminates even for many
events with identical legacy reference fields. Derived build version 3 adds the party-selection index and requires one offline
`ipstory rebuild`; the evidence schema and stored registry records do not change.

Tests include seeded enumeration-based differential checks over 32-unit invented spaces in all three
families, at multiple dates, comparing snapshots, diffs, portfolios, ancestors, and descendants.
They assert conservation and non-overlap, including randomized gaps, internal moves, merges, partial
retransfers, and returns. Deterministic tests cover uncertainty, duplicate reports, contradictory names,
registration overlap, UTC boundaries, unknown prehistory, and full-size IPv6 arithmetic. Production
code never imports the reference model or enumerates individual addresses.

Run the local benchmark without downloading data:

```sh
python scripts/benchmark_history.py PATH_TO_DATABASE --rebuild --org IBM --resource 9/8
```

It opens the source database read-only and, with `--rebuild`, rebuilds an in-memory copy. For a database
outside a writable directory, first make a consistent SQLite backup in the workspace; SQLite may need
WAL sidecars even for a read-only connection. The script prints sizes, counts, and timings, not registry
records. Organization configuration is loaded from the database directory when present.

Before the summary and targeted-query revisions, a local run on 2026-12-23 used a 246,059,008-byte copy of the database, rebuilt to
138,330 transfers from 151,534 claims (one unreadable record). Rebuild took 11.458 seconds.
Three runs, including JSON serialization, measured:

| Command | Seconds, minimum to maximum | Intervals |
| --- | ---: | ---: |
| snapshot, 9/8 at end of 2024 | 0.148–0.172 | 110 |
| diff, 9/8 between ends of 2020 and 2026 | 0.155–0.171 | 110 |
| descendants, IBM | 4.754–4.885 | 247 |
| ancestors, IBM | 4.870–5.036 | 173 |
| portfolio, IBM | 4.747–4.957 | 165 |

These are local performance measurements, not published example ownership results or performance
guarantees. The source database was left unchanged. See the benchmark script to repeat on your data.
