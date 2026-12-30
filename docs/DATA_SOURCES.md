# Data sources

What each source really contains, checked against the live files on 2026-12-21. Counts are from that day.

## Transfer logs

All five registries publish a file named `transfers_latest.json`. It is cumulative: every run of `ipstory update`
sees the full history. No key or account is needed. The shared format is described in
[ARIN's README](https://ftp.arin.net/pub/stats/arin/transfers/README.md) and
[transfer_log.jcr](https://ftp.arin.net/pub/stats/arin/transfers/transfer_log.jcr). There is no combined file from
the NRO; the NRO only defines the format.

### ARIN

- URL: https://ftp.arin.net/pub/stats/arin/transfers/transfers_latest.json
- 47,149 records, from 2009-10-12. IPv4, IPv6, and AS numbers.
- Has organization names, countries, original block, earlier registration date, and real timestamps.
- Separates mergers from other transfers. Forfeitures to the US Marshals Service are labelled as mergers.
- Pads IPv4 addresses with zeros, such as `009.009.009.000`. Python's `ipaddress` rejects these.
- Sometimes lists one deal twice at two sizes, such as 52.0.0.0/11 and both of its halves.
- Daily archive from 2017. Files from 2017 write `RIPE_NCC` instead of `RIPE NCC`.

### RIPE NCC

- URL: https://ftp.ripe.net/pub/stats/ripencc/transfers/transfers_latest.json
- 79,443 records, from 2012-10-17. IPv4, IPv6, and AS numbers. Separates mergers.
- The source organization is empty for space arriving from another registry, and the recipient is empty for space
  leaving. The other registry usually supplies the name.
- Most records have no country. Every record has the same time of day, so only the date means anything.
- No archive, so ipstory cannot detect records RIPE NCC removed before your first update.
- The log can show one block going from A to B several times with no return in between.

### APNIC

- URL: https://ftp.apnic.net/stats/apnic/transfers/transfers_latest.json
- 8,280 records, from 2010-11-19. IPv4 and AS numbers; no IPv6 records.
- Labels everything `RESOURCE_TRANSFER`, so mergers cannot be told apart. Has no original block.
- AS numbers are strings. Country `ZZ` means unknown.
- Members of national registries appear under a joint name, such as `Japan Network Information Center/jcn`.
- Daily archive from 2017. An older log at https://ftp.apnic.net/public/transfers/apnic/ goes back to 2010, but its
  current file held no address range missing from the JSON file, so ipstory does not use it.

### LACNIC

- URL: https://ftp.lacnic.net/pub/stats/lacnic/transfers/transfers_latest.json
- 1,994 records, from 2016-09-14. IPv4 only.
- `ip4nets` is a list where the format calls for an object. RIPE NCC is written three ways.
- The current file labels everything `RESOURCE_TRANSFER`. The file of 2023-12-31 labelled 24 records as mergers.
  `ipstory show ID` lists such earlier versions.
- Archive from 2016. Files from 2016 to 2019 use other field names (`completion_date`, `ipv4nets`) and policy codes.
- The file of 2025-12-31 has one record with empty addresses. ipstory stores and skips it.

### AFRINIC

- URL: https://ftp.afrinic.net/stats/afrinic/transfers/transfers_latest.json
- 130 records, from 2018-02-12, all inside AFRINIC. IPv4, IPv6, and AS numbers. Separates mergers.
- No original block. The server is slow; a connection often takes 45 seconds.
- Archive from 2018.

## How the two sides of a transfer are matched

A transfer between registries is normally reported by both. ipstory joins reports that have the same resource type,
the same sending and receiving registry, overlapping addresses, and dates at most 45 days apart.

- 6,623 transfers were confirmed by both sides. Almost all are dated within one day of each other.
- The longest delay found was 21 days, for a large move from V.tal in Brazil to GlobeNet in 2025.
- 403 were reported only by the recipient. 394 of them are one V.tal move that ARIN dated 2026-12-14.
- 7 were reported only by the sender.
- In 5 cases the registries disagreed about where the space came from. Reports with the same range and destination are
  still joined, the sender's statement is kept, and the disagreement is shown.
- The sender is trusted for the source name. In 2022 ARIN named Amazon as the source of a /16 that RIPE NCC says came
  from Honeywell Europe.

## Registries change old records

267 of the 7,341 records in ARIN's file of 2017-12-31 no longer appear in the same form, mostly because of respelled
registry names. Every version is kept with the dates it was first and last seen. Only records in a registry's newest
file count as transfers. `ipstory history` lists the others separately.

## Registration statistics

- Current: https://ftp.ripe.net/pub/stats/ripencc/nro-stats/latest/nro-delegated-stats covers all registries. It gives
  the registry, country, date, status, and an anonymous holder ID, but no names. ipstory uses it to count pieces and
  holders.
- Early: one file each from [ARIN, 2003-11-20](https://ftp.arin.net/pub/stats/arin/archive/2003/),
  [RIPE NCC, 2004-01-02](https://ftp.ripe.net/pub/stats/ripencc/2004/), and
  [APNIC, 2004-01-01](https://ftp.apnic.net/stats/apnic/2004/). These show blocks such as 9.0.0.0/8 before they were
  split. They do not name holders. No comparable early file was found for LACNIC or AFRINIC.
- [IANA's /8 list](https://www.iana.org/assignments/ipv4-address-space/ipv4-address-space.csv) marks legacy blocks.
  It no longer names original holders; 9.0.0.0/8 is now "Administered by ARIN".

These sources do not establish the original named allocation holder of a legacy block. The source of
the first recorded transfer is only the first recorded source; earlier allocation and transfers remain unknown.

The historical commands retain this distinction, including overlapping registration observations,
contradictory transfer claims, and report date disagreements. See [Historical reconstruction](HISTORY.md).

An offline audit found identifiers in some foreign-registry organization `name` fields, including
APNIC's use of `AMAZO-4` where ARIN names Amazon.com, Inc. Historical reconstruction now interprets
supported identifier forms in the context of the same matched party slot and an own-registry named
claim. Explicit identifier/name annotations can also establish exact local correspondence. Original
records and identifiers are preserved. This does not establish a global alias, use fuzzy matching,
or turn inferred holders into verified registrants. Unsupported abbreviations and conflicting names
remain unresolved. [The review report](HISTORY_REVIEW.md) quantifies all five registries and shows examples.

## Today's holder

`--live` and `ipstory whois` ask the public RDAP service at https://rdap.arin.net/registry/, which redirects to the
responsible registry. The address you look up is sent to that service. Answers are kept for one day.
`history`, `trace`, and `whois` accept host names, which your system's DNS resolver looks up. Every other query is local.

## Prices

No registry publishes prices, and no reliable free data set by date and block size was found. IPv4.Global has a prior
sales page, but no documented download or API, and the site asks search engines not to index it, so ipstory does not
collect from it. The built-in model instead joins a few price levels quoted in public articles. Run `ipstory pricing`
to see each figure and its source. Treat the results as rough.

## Outside context

`src/ipstory/data/annotations.toml` lists the 63 blocks in the forfeiture order against Micfo, taken
from the appendix filed in a [public court case](https://www.supremecourt.gov/docket/docketfiles/html/public/25-6167.html).
They total 261,120 addresses and match ARIN's transfers to the US Marshals Service exactly. This context is always
labelled and never affects counts.

## Terms of use

Checked on 2026-12-22. This is a plain reading, not legal advice.

- APNIC and AFRINIC say in their files that they are freely available for download and use, without warranty.
- RIPE NCC's [copyright statement](https://www.ripe.net/about-us/legal/copyright-statement/) allows private, public
  non-commercial, research, educational, and demonstration use of unmodified material identified as theirs. Other
  copying needs written permission.
- ARIN's file claims copyright and points to https://www.arin.net/tos, which no longer exists. Its current terms could
  not be read.
- LACNIC's file claims copyright and points to a manual section that could not be found.

ipstory therefore ships no registry files. Each user downloads the data directly, and the tests use invented records.
Read the registries' terms before you publish or sell a database built with ipstory.

## General limits

- Space that moved before a registry's log begins is invisible.
- Space returned to a registry and given out again is not a transfer.
- Company sales that did not change the registration are invisible.
- A record does not show whether money changed hands.
