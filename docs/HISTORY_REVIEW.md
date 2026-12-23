# Historical usability, identity, and performance review

This is an offline review on 2026-12-23 with Python 3.12.11 on Windows. It used a workspace copy
of the available 246,439,936-byte local database: 138,330 reconciled transfers and 151,534 claims.
The original database was not rebuilt or changed. Only the copy received the new derived index.
No registry downloads or live RDAP requests were made. Findings describe this imported evidence,
not universal facts about all registry history.

## Organization identity findings

The previous engine flagged 3,250 transfers with a contradiction in at least one party field.
There were 1,518 contradictory source fields and 2,178 contradictory recipient fields. One transfer
can contribute to both field counts. After contextual reconciliation, 1,274 transfers remain unresolved:
704 source fields and 718 recipient fields. Thus 1,976 transfers no longer have any unresolved
party-name contradiction. Their original names, identifiers, and source records are preserved.

The resolved field counts are:

- 802 source fields and 1,394 recipient fields: a supported foreign identifier in the same matched
  party slot as an unambiguous own-registry named claim. No published country accompanies the bare identifier.
- 66 recipient fields: an explicit `Name [identifier]` annotation with the exact normalized or curated
  named counterpart and the correct registry namespace.
- 12 source fields: an explicit `(legal name Name)` declaration matching the own-registry named claim.

These are event-local interpretations of paired reports. They do not prove a global alias or a historical
registrant. The cross-registry event matching itself remains an inference, with its date and route caveats.
No name-similarity threshold, edit distance, acronym expansion, substring guess, or company-name guess is used.

All five registries were audited. The following are incidences of a registry's claims in contradictory
party fields, not attribution of blame. A paired field can appear under both registries, so do not add
these registry counts to obtain the global total:

- ARIN: source fields 1,159 before, 563 after; recipient fields 1,146 before, 585 after.
- RIPE NCC: source fields 401 before, 172 after; recipient fields 1,369 before, 380 after.
- APNIC: source fields 1,438 before, 635 after; recipient fields 1,771 before, 401 after.
- LACNIC: source fields 38 before and after; recipient fields 70 before and after.
- AFRINIC: zero paired contradictory fields before and after in this database. This says nothing
  about completeness, unpublished history, or possible gaps in AFRINIC's records.

The original organization objects were inspected across all stored source-record versions, including
archives. No separate `handle` property appeared in these objects. ARIN, RIPE NCC, APNIC, and AFRINIC
primarily use `name` and `country_code`; ARIN also has objects with only a name or no published party.
LACNIC has 202 organization-object occurrences with `registration_id` and `log_id` in addition to name
and country. Those identifiers remain in the original JSON; they are not inferred to be cross-registry
aliases. The audit script records the complete object-field-shape counts. Those raw-object counts include
archived versions, whereas contradiction counts above use current reconciled transfer evidence.

### Representative original evidence

The transfer IDs below can be inspected with `ipstory show ID` against the same imported evidence.
Source-record IDs identify the local original JSON rows; they are not registry-issued identifiers.

- `T000797e6`, 110.239.18.0/23, 2025-01-13: ARIN source record 40584 says the recipient is
  `Amazon.com, Inc.` with country `US`. APNIC source record 134742 says the recipient is `AMAZO-4`
  with country `ZZ`, on the same APNIC-to-ARIN route and date. This is interpreted as a foreign
  identifier in the matched recipient slot, backed by ARIN's own-member named claim. It no longer
  forces an unknown holder or treats those strings as two candidate organizations. Both strings and
  the two claim/record references remain in `identity_resolutions`.
- `T50d278a0`: ARIN source record 44579 explicitly says `Microsoft Limited [ORG-MA42-RIPE]`;
  RIPE NCC source record 121095 says `Microsoft Limited`. The named part matches exactly and the
  annotation belongs to the recipient registry's namespace. This Microsoft form accounts for 64
  of the 66 resolved annotation fields.
- `T58a233e5`: ARIN source record 43950 explicitly says
  `MOACKCOLTD-KR (legal name MOACK Co., Ltd.)`. APNIC source record 136155 names its source member
  `MOACK.Co.LTD`. Normalization makes the explicitly declared legal names equal. The reports disagree
  by one UTC date; that date uncertainty remains even after interpreting the name declaration.
- `T8748b1f9`: ARIN says `Astrazeneca AB`, RIPE NCC says `AstraZaneca AB`. This appears consistent
  with a spelling variation, but that is not independent identity evidence. The mismatch remains
  unresolved; this pair occurs in 17 source fields.
- `T0c50d794`: the receiving registry is ARIN and names `Resound Networks, LLC`. APNIC's recipient
  field says `ORG-AOSB1-AP`, an APNIC namespace identifier. The namespaces do not supply a justified
  correspondence in that recipient slot, so this is not resolved by identifier shape.
- `T1fdf8083`: ARIN names `Google LLC` as both source and recipient, while APNIC names `StackPath, LLC.`
  as source and `GL-946` as recipient. The recipient identifier can be interpreted locally, but the
  named source disagreement remains. The code does not invent a rename or silently move a party
  from one slot to the other.
- `Tc455ee65`: LACNIC names `Larus Limited` as recipient, while RIPE NCC names `Larus Media Group Limited`.
  A possible affiliation or rename does not establish identity. The disagreement remains unresolved.

The remaining 1,422 unresolved fields fall into these mutually exclusive observational categories:

- 6 supported-identifier-shaped strings without sufficient correct-slot/namespace evidence.
- 11 source disagreements where one report names the same string as both source and recipient.
- 239 slash-qualified names, including national-registry/member forms such as
  `Japan Network Information Center/GMO-BRS` versus a separately named organization.
- 494 unstructured uppercase tokens or possible acronyms/identifiers, such as `UK-PSINET` versus
  `TELSTRA LIMITED`. Their meaning is not established by shape or a suggestive expansion.
- 672 other differing named strings, including possible spelling, spacing, legal-form, affiliation,
  or substantive claimant differences. The audit does not claim to know the true cause of each one.

Classification checks use this priority order. These categories describe the evidence, not verified
corporate relationships. Unsupported abbreviations and suggestive proper-name variations remain visible.

For `ancestors Amazon`, interval provenance carrying `contradictory_dst_names` falls from 186 intervals
to 1. This is a count of intervals whose history carries the qualification, not distinct transfers.
The latest transfer portfolio's uniquely inferred IPv4 total changes from 179,982,848 to 181,717,248:
1,734,400 addresses move from possible holdings to uniquely inferred receipts under the documented local
identifier interpretation. This is a correctness change, not an effect of targeted query selection.

## Ordering and temporal stability

The old ancestry code cut off predecessor names at a receipt's position in `transfer_ids`. Within an
ambiguous batch, that position was reference-ID order, so changing arbitrary identifiers could exclude
a possible predecessor. Ancestry now uses chronological date batches: uniquely ordered batches stop at
the actual last receipt, while an ambiguous receipt includes the possible source names from its whole
overlapping batch. It never treats an arbitrary reference ordering as a historical conclusion.

Regression tests rename references and permute events, including same-day ambiguity, overlapping date
windows, and later sources that must be excluded after an unambiguous receipt. There were no changed
`recorded_ancestors` sets in the captured Amazon query; the bug is reproduced with invented fixtures
instead of claiming an observed real-world error that was not found there.

Snapshots previously swept future events and only discarded them during replay, leaving future-only
boundaries behind. Reports outside the endpoint are now removed before the sweep. For the local `9/8`
snapshot at the end of 2024, the full-fidelity partition shrinks from 110 to 48 intervals, with the
same address totals and historical holder meanings. Diffs also ignore events strictly after their
later endpoint. Adding unrelated space or strictly later reports is tested not to change earlier
interval states. New evidence that revises or reconciles an earlier event can still legitimately
change reconstruction; coverage metadata and current curated interpretations are not immutable history.

## Targeted selection and measurements

The new derived `historical_parties` table indexes all published party names by organization ID and
transfer ID, including disputed names omitted by a chosen lead report. It selects seed intervals;
the existing CIDR index then retrieves every transfer overlapping their union. Selection is spatial,
not just a graph walk through named counterparties: splits, covering merges, gaps, and returns survive.
The table is rebuilt offline with derived build version 3. Evidence tables are unchanged.

The optimized engine and the current engine with selection disabled produced exactly equal results
for descendants, ancestors, and portfolio for IBM, Amazon, and US Marshals Service: nine local comparisons.
Seeded differential fixtures also compare both paths, in addition to the independent enumeration oracle.

The following fresh-process measurements compare the saved implementation from commit `ed28c47` with
the revised engine, on the same workspace database. Three interleaved trials were run per case.
Times include reconstruction and complete JSON serialization, exclude imports and organization matching,
and do not include rebuilding or CLI text rendering. Memory is the whole subprocess's peak working set
reported by Windows `GetProcessMemoryInfo`, including imports, matching, Python objects, and SQLite.
It is not just Python allocations or an incremental memory delta. Host timings varied substantially;
the medians and full ranges are reported rather than selecting the fastest trial.

- IBM descendants: median 13.099 seconds before, 1.593 after. Time ranges 9.122–13.560 and
  0.933–1.945 seconds. Median peak memory 444.55 MiB before, 42.88 after.
- Amazon ancestors: median 13.360 seconds before, 2.649 after. Time ranges 13.248–17.646 and
  2.098–2.790 seconds. Median peak memory 443.73 MiB before, 61.09 after.
- Amazon portfolio: median 12.050 seconds before, 2.750 after. Time ranges 11.904–14.649 and
  1.105–3.187 seconds. Median peak memory 445.45 MiB before, 59.71 after.
- Snapshot 9/8 at end of 2024: median 1.492 seconds before, 1.358 after. Time ranges 0.753–1.594 and
  0.775–1.390 seconds. Median peak memory 41.33 MiB before, 41.24 after.
- Diff 9/8 between ends of 2020 and 2026: median 1.167 seconds before, 1.293 after. Time ranges
  0.844–1.732 and 0.801–1.533 seconds. Median peak memory 41.38 MiB before, 41.25 after.

Organization queries show a substantial measured reduction. Resource-query timings are mixed; this
review does not claim a speedup for diff. All per-trial times, exact memory byte counts, result counts,
and totals are preserved in [HISTORY_MEASUREMENTS.json](HISTORY_MEASUREMENTS.json). The earlier one-run
measurements were faster on this host; they were not substituted for the repeated results above.

To repeat offline against a consistent SQLite backup:

```sh
python scripts/audit_identities.py BACKUP --output identity-audit.json
python scripts/measure_history.py BACKUP ancestors Amazon
python scripts/measure_history.py BACKUP ancestors Amazon --full-scan
python scripts/compare_history.py BACKUP IBM Amazon "US Marshals Service"
```

`measure_history.py --module PATH` can load a saved baseline `historical.py` from the old revision.
Each invocation is a new process. The audit includes original record references and syntactic
classifications; the comparison script fails if complete results differ. Neither script downloads data.

## Captured summary output

The following output was captured from the revised commands against the workspace copy on 2026-12-23.
The commands were also passed `--db` with that copy's path; only the local path is omitted below.
These are reconstructed transfer results with the qualifications shown, not verified holdings.

### Captured command: descendants

```text
> ipstory descendants IBM --limit 5

Historical descendants: IBM.
Total: 8,544,768 IPv4 addresses; 29 distinct named organizations.
Unknown attribution: 458,752 IPv4 addresses.
Unresolved ambiguity within unknown results: 458,752 IPv4 addresses.
Evidence qualifications affect 475,136 IPv4 addresses.
Total: IPv6 address count equivalent to 1,245,184 /48 prefixes; 4 distinct named organizations.
Total: 29 AS numbers; 4 distinct named organizations.
Microsoft: 2,818,048 IPv4 addresses; 32.98 percent.
Kyndryl: 1,057,536 IPv4 addresses; 12.38 percent.
Amazon: 606,208 IPv4 addresses; 7.09 percent.
Brightspeed: 524,288 IPv4 addresses; 6.14 percent.
CloudIP LLC: 524,288 IPv4 addresses; 6.14 percent.
Showing 5 of 38 summary groups. Use --limit 0 for all summary groups.
Inferred from reports; never a verified registrant. Earlier and unpublished history remain unknown.
Grouped by latest inferred recipient of space sent, including returns and gaps in the chain.
Matched 17 published names by group. Use --details to list them.
Organization grouping note: SoftLayer is not in this group. IBM bought it in 2013, but ARIN recorded its space moving to IBM years later, so that space appears here as received from SoftLayer.
Similar names not included: 3. Use --details to list them.
Use --details for individual intervals and their qualifications.
```

### Captured command: ancestors

```text
> ipstory ancestors Amazon --limit 5

Historical ancestors: Amazon.
Total: 184,110,592 IPv4 addresses; 332 distinct named organizations.
Evidence qualifications affect 15,654,912 IPv4 addresses.
Total: IPv6 address count equivalent to 1,048,576 /48 prefixes; 2 distinct named organizations.
Total: 2 AS numbers; 2 distinct named organizations.
Hewlett-Packard Company: 20,905,984 IPv4 addresses; 11.36 percent.
General Electric Company: 16,842,752 IPv4 addresses; 9.15 percent.
Massachusetts Institute of Technology: 14,680,064 IPv4 addresses; 7.97 percent.
Sprint Communications, Inc.: 14,483,456 IPv4 addresses; 7.87 percent.
United States Postal Service: 13,762,560 IPv4 addresses; 7.48 percent.
Showing 5 of 336 summary groups. Use --limit 0 for all summary groups.
Inferred from reports; never a verified registrant. Earlier and unpublished history remain unknown.
Grouped by earliest recorded source of space received; original allocation holders are unknown.
Matched 14 published names by group. Use --details to list them.
Organization grouping note: Amazon Connection Technology Services (Beijing) is included as an affiliate because of its name.
Use --details for individual intervals and their qualifications.
```

### Captured command: portfolio

```text
> ipstory portfolio Amazon --limit 5

Historical portfolio: Amazon.
Total: 181,717,248 IPv4 addresses; 1 distinct named organization.
Evidence qualifications affect 14,213,120 IPv4 addresses.
Total: IPv6 address count equivalent to 1,048,576 /48 prefixes; 1 distinct named organization.
Total: 4 AS numbers; 1 distinct named organization.
Amazon: 181,717,248 IPv4 addresses; 100.00 percent.
Amazon: IPv6 address count equivalent to 1,048,576 /48 prefixes; 100.00 percent.
Amazon: 4 AS numbers; 100.00 percent.
Inferred from reports; never a verified registrant. Earlier and unpublished history remain unknown.
Transfer portfolio only. Other holdings are unknown.
Matched 14 published names by group. Use --details to list them.
Organization grouping note: Amazon Connection Technology Services (Beijing) is included as an affiliate because of its name.
Use --details for individual intervals and their qualifications.
```

### Captured command: snapshot

```text
> ipstory snapshot 9/8 --at 2024 --limit 5

Historical snapshot: 9.0.0.0/8.
Through the end of 2024-12-31 UTC.
Total: 16,777,216 IPv4 addresses; 2 distinct named organizations.
Unknown attribution: 14,941,952 IPv4 addresses.
Unknown: 14,941,952 IPv4 addresses; 89.06 percent.
Microsoft: 1,835,008 IPv4 addresses; 10.94 percent.
Quad9: 256 IPv4 addresses; less than 0.01 percent.
Inferred from reports; never a verified registrant. Earlier and unpublished history remain unknown.
Use --details for individual intervals and their qualifications.
```

### Captured command: diff

```text
> ipstory diff 9/8 --from 2020 --to 2026 --limit 5

Historical diff: 9.0.0.0/8.
Comparing the ends of 2020-12-31 and 2026-12-31 UTC.
Total: 16,777,216 IPv4 addresses; 17 distinct named organizations.
Same inferred holder: 256 IPv4 addresses.
Different inferred holders: 0 IPv4 addresses.
Changed evidence: 6,684,672 IPv4 addresses; may overlap the holder categories.
Unknown at one or both endpoints: 16,776,960 IPv4 addresses.
Unresolved ambiguity within unknown results: 458,752 IPv4 addresses.
Evidence qualifications affect 458,752 IPv4 addresses.
Unknown to Unknown; evidence unchanged: 10,092,288 IPv4 addresses; 60.15 percent.
Unknown to Microsoft; evidence changed: 2,490,368 IPv4 addresses; 14.84 percent.
Unknown to Amazon; evidence changed: 524,288 IPv4 addresses; 3.12 percent.
Unknown to Brightspeed; evidence changed: 524,288 IPv4 addresses; 3.12 percent.
Unknown to CloudIP LLC; evidence changed: 524,288 IPv4 addresses; 3.12 percent.
Showing 5 of 19 summary groups. Use --limit 0 for all summary groups.
Inferred from reports; never a verified registrant. Earlier and unpublished history remain unknown.
Use --details for individual intervals and their qualifications.
```
