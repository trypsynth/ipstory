# Example queries with real results

Output from a database built on 2026-12-21, after `ipstory update` and `ipstory import-history`. Yours will differ as
registries publish more.

For the new `snapshot`, `diff`, `descendants`, `ancestors`, and `portfolio` commands, see
[Historical reconstruction](HISTORY.md). It includes query examples and a clearly labelled invented
split-and-return example. The captured output below predates the historical engine. Its old phrase
"Inferred original holders" means first recorded sources, and does not establish original allocations.

## What is the full history of 45.62.56.0/21, including Micfo and the US Marshals Service?

ARIN calls the forfeiture a merger or acquisition. ipstory shows that label as reported and adds the forfeiture as an inference.

```
> ipstory history 45.62.56.0/21

Transfer history of 45.62.56.0/21, 2,048 addresses.
3 recorded transfers, 3 between different organizations.
2,048 addresses, 100 percent, have changed hands at least once.
IANA lists 45.0.0.0/8 as legacy: Administered by ARIN, 1995-01.
Registered as of 2003-11-20, before the transfer market:
  45.0.0.0/8: assigned by ARIN, US, registration date 1991-09-09

1. 2019-05-23: 45.62.32.0/19, 8,192 addresses
This transfer covered a larger block containing 45.62.56.0/21.
From: Univera Network (US)
To: Micfo, LLC. (US)
Reported by ARIN as: merger or acquisition.
Record: T3e9bfa98

2. 2024-05-08: 45.62.32.0/19, 8,192 addresses
This transfer covered a larger block containing 45.62.56.0/21.
From: Micfo, LLC. (US)
To: U.S. Marshals Service in accordance with the Final Order of Forfeiture (US)
Reported by ARIN as: merger or acquisition.
Inferred from the recipient's name: government forfeiture.
Record: T7148cefb

3. 2026-12-16: 45.62.56.0/21, 2,048 addresses
From: DOJ-USMS (US)
To: Ping Technology Labs LTD (GB)
Between registries: ARIN to RIPE NCC, confirmed by both. Reported as: resource transfer.
Split from: 45.62.48.0/20
Record: Te800a886
Inferred link: U.S. Marshals Service in accordance with the Final Order of Forfeiture and DOJ-USMS are treated as one organization by a curated group.

Registry statistics as of 2026-12-21:
  45.62.56.0/21: assigned by RIPE NCC, GB, registration date 2015-01-16
  These statistics do not name the holder. Use --live to look it up.

Outside context, not from registry data:
  45.62.32.0/19: Forfeited to the United States by the Preliminary Order of Forfeiture against Micfo, LLC (US District Court, South Carolina, case 2:19-cr-00441); the order attributes it to the entity Univera Network.
  Source: https://www.supremecourt.gov/docket/docketfiles/html/public/25-6167.html
```

## How much of IBM's 9.0.0.0/8 has been transferred, when, and to whom?

```
> ipstory legacy 9.0.0.0/8 --limit 12

Legacy analysis of 9.0.0.0/8.
6,684,928 of 16,777,216 addresses, 39.85 percent, have changed hands at least once, in 97 transfers.
Counting repeat transfers of the same space: 6,816,000.
IANA status: legacy, Administered by ARIN, 1992-08.
Registered as of 2003-11-20:
  9.0.0.0/8: assigned by ARIN, US, registration date 1988-12-16
Now split into 87 pieces with 22 holders.
Registry entries: RIPE NCC 64, ARIN 52, APNIC 3.

Inferred original holders: source of the first recorded transfer of each address.
IBM: 6,684,928

Recipients, including later resales:
1. Microsoft: 2,490,368 addresses, 37 transfers, 2023-12-06 to 2025-05-20
2. Brightspeed: 524,288 addresses, 8 transfers, 2025-03-28 to 2025-09-22
3. CloudIP LLC: 524,288 addresses, 7 transfers, 2026-09-15 to 2026-12-10
4. Amazon: 524,288 addresses, 8 transfers, 2026-12-09
5. SpaceX: 458,752 addresses, 4 transfers, 2026-06-15 to 2026-12-15
6. Aviation RE LLC: 393,216 addresses, 5 transfers, 2025-08-26 to 2026-04-01
7. Saudi Telecom Company JSC: 327,680 addresses, 4 transfers, 2025-10-21 to 2026-05-12
8. EMIRATES TELECOMMUNICATIONS GROUP COMPANY (ETISALAT GROUP) PJSC: 327,680 addresses, 5 transfers, 2026-04-28
9. INTAC Services GmbH: 262,144 addresses, 4 transfers, 2026-03-24
10. Crown Castle Fiber LLC: 131,072 addresses, 2 transfers, 2025-09-04
11. Zayo Bandwidth: 131,072 addresses, 2 transfers, 2026-06-01
12. Cisco OpenDNS LLC: 131,072 addresses, 1 transfer, 2026-06-29

By year:
2017: 256 addresses, 1 transfer
2023: 262,144 addresses, 3 transfers
2024: 1,572,864 addresses, 24 transfers
2025: 1,572,864 addresses, 24 transfers
2026: 3,407,872 addresses, 45 transfers

For each transfer: ipstory history 9.0.0.0/8 --limit 0
```

## Who has 9.252.0.1 now?

```
> ipstory trace 9.252.0.1

Transfer history of 9.252.0.1/32, 1 address.
1 recorded transfer, 1 between different organizations.
IANA lists 9.0.0.0/8 as legacy: Administered by ARIN, 1992-08.
Registered as of 2003-11-20, before the transfer market:
  9.0.0.0/8: assigned by ARIN, US, registration date 1988-12-16

1. 2026-12-15: 9.252.0.0/14, 262,144 addresses
From: IBM (US)
To: SpaceX Services, Inc. (US)
Reported by ARIN as: resource transfer.
Record: T77436335

Registry statistics as of 2026-12-21:
  9.252.0.0/14: assigned by ARIN, US, registration date 2026-12-15
  These statistics do not name the holder. Use --live to look it up.
Inferred last known holder: SpaceX Services, Inc., since 2026-12-15.
```

## Whose addresses does Dropbox use?

Captured on 2026-12-30. A host name is looked up in DNS first, so the address can change.

```
> ipstory trace dropbox.com

dropbox.com points to 162.125.248.18 right now. The address may belong to a hosting company.
Other addresses, not searched: 2620:100:6040:18::a27d:f812.
Transfer history of 162.125.248.18/32, 1 address.
1 recorded transfer, 1 between different organizations.
IANA lists 162.0.0.0/8 as legacy: Administered by ARIN, 1993-05.
Registered as of 2003-11-20, before the transfer market:
  162.125.0.0/16: assigned by ARIN, US

1. 2015-11-20: 162.125.0.0/16, 65,536 addresses
From: Pabst Brewing Company (US)
To: Dropbox, Inc. (US)
Reported by ARIN as: resource transfer.
Record: Tb2114676

Registry statistics as of 2026-12-21:
  162.125.0.0/16: assigned by ARIN, US, registration date 2015-11-20
  These statistics do not name the holder. Use --live to look it up.
Inferred last known holder: Dropbox, Inc.
```

## How much IPv4 space has Amazon acquired through recorded transfers?

Transfers between Amazon companies are kept out of the totals.

```
> ipstory org Amazon --limit 1

Amazon: recorded IPv4 transfers.
Received: 184,110,592 unique addresses in 2,518 transfers. Adding up repeat transfers of the same space gives 184,372,736.
Sent: 2,529,536 unique addresses in 85 transfers. Adding up repeat transfers of the same space gives 2,660,608.
Net change through transfers: plus 181,712,128 addresses.
Moved between the matched names, not counted above: 3,763,712 unique addresses in 81 transfers.
Inferred: 181,717,248 addresses have this organization as their latest recorded recipient, at any date. Space never transferred is not included.
Also: 2 AS number transfers received, 2 AS number transfers sent, 2 IPv6 transfers received, 1 IPv6 transfers sent.

Matched the curated group Amazon, 12 published names:
  AMAZON DATA SERVICES URUGUAY S.R.L. (affiliate)
  Amazon Asia-Pacific Resources Private Limited (affiliate)
  Amazon Connection Technology Services (Beijing) Co., LTD (affiliate)
  Amazon Corporate LLC (affiliate)
  Amazon Data Services European Sovereign Cloud GmbH (affiliate)
  Amazon Data Services Ireland Ltd (affiliate)
  Amazon Data Services Japan KK (affiliate)
  Amazon Technologies Inc. (affiliate)
  Amazon Technologies, Inc. (affiliate)
  Amazon Web Services, Inc. (affiliate)
  Amazon.com Services, LLC (affiliate)
  Amazon.com, Inc.
Note: Amazon Connection Technology Services (Beijing) is included as an affiliate because of its name.

Largest sources, by unique addresses:
1. General Electric Company: 16,908,288 in 6 transfers
2. T-Mobile USA, Inc.: 15,794,176 in 16 transfers
3. Massachusetts Institute of Technology: 14,680,064 in 180 transfers
4. United States Postal Service: 13,762,560 in 210 transfers
5. Merck and Co., Inc.: 13,172,736 in 70 transfers

Largest recipients, by unique addresses:
1. DXC US Latin America Corporation: 1,179,648 in 20 transfers
2. China Internet Network Information Center/sinnet: 393,216 in 8 transfers
3. China Internet Network Information Center/WESTCLOUDDATA: 344,064 in 8 transfers
4. Level 3 Parent, LLC: 200,704 in 39 transfers
5. China Internet Network Information Center/CHINANETCENTER: 131,072 in 1 transfer

By year, adding up every transfer:
2011: received 1,048,576, sent 0
2012: received 1,048,576, sent 0
2013: received 4,718,592, sent 0
2014: received 2,621,440, sent 131,072
2015: received 8,388,608, sent 0
2016: received 9,043,968, sent 131,072
2017: received 8,880,128, sent 65,536
2018: received 26,516,480, sent 16,384
2019: received 20,168,704, sent 149,504
2020: received 9,700,864, sent 147,456
2021: received 11,369,472, sent 0
2022: received 23,267,328, sent 1,016,064
2023: received 18,966,272, sent 720,896
2024: received 17,377,280, sent 200,704
2025: received 10,449,664, sent 8,192
2026: received 10,806,784, sent 73,728

Transfers, newest first:
Showing 1 to 1 of 2,693. Use --offset 1 for more, or --limit 0 for all.

1. 2026-12-18: 198.231.128.0/17, 32,768 addresses
From: BT Americas, Inc (US)
To: Amazon Technologies Inc. (US)
Reported by ARIN as: resource transfer.
Record: Ta41ad553
```

## Which universities have transferred the most IPv4 space?

```
> ipstory leaderboard --senders --universities --limit 10

Organizations that sent the most IPv4 space, by unique addresses.
Transfers within one organization are excluded. Mergers are included unless --type is given.
Universities are recognized by words in their names, so some are missed and some are not schools.
Showing 10 of 264 organizations.
1. Massachusetts Institute of Technology: 14,680,064 unique addresses, 180 transfers
2. California State University, Office of the Chancellor: 492,544 unique addresses, 10 transfers
3. University of Nebraska: 208,896 unique addresses, 5 transfers
4. Indiana University - Purdue University Fort Wayne: 131,072 unique addresses, 3 transfers
5. Indiana University-Purdue University at Indianapolis: 131,072 unique addresses, 2 transfers
6. University of Pittsburgh: 131,072 unique addresses, 2 transfers
7. University of Waikato: 131,072 unique addresses, 2 transfers
8. University of Idaho: 98,560 unique addresses, 33 transfers
9. Purdue University Fort Wayne: 98,304 unique addresses, 5 transfers
10. University of Nebraska-Lincoln: 73,728 unique addresses, 3 transfers
```

## Which address blocks have changed hands most often?

```
> ipstory churn --limit 3

Blocks that changed hands most often, by recorded changes of holder.
Moves within one organization, and repeat transfers to the same recipient, are not counted.

1. 15.211.0.0/16, 65,536 addresses: 7 changes of holder
First recorded source: Hewlett-Packard Company
2017-06-07: to HEWLETT PACKARD ENTERPRISE COMPANY
2018-09-14: to Enterprise Services Latin America Corporation
2021-01-28: to Amazon Technologies Inc.
2022-04-04: to DXC US Latin America Corporation
2022-07-11: to Amazon.com, Inc.
2023-07-11: to DXC US Latin America Corporation
2025-07-17: to Ziply Fiber

2. 66.51.196.0/23, 512 addresses: 6 changes of holder
First recorded source: DSL Extreme
2018-09-13: to Telecom Evolutions, LLC
2020-05-26: to Canopy Flow, LLC
2020-05-27: to Telecom Evolutions, LLC
2021-12-30: to SYNDEO LLC
2022-03-04: to SavaSeniorCare Administrative & Consulting, LLC
2024-01-05: to Convene

3. 146.123.0.0/16, 65,536 addresses: 6 changes of holder
First recorded source: Hewlett-Packard Company
2017-06-07: to HEWLETT PACKARD ENTERPRISE COMPANY
2018-09-14: to Enterprise Services Latin America Corporation
2021-01-28: to Amazon.com, Inc.
2022-06-22: to DXC US Latin America Corporation
2022-07-11: to Amazon.com, Inc.
2023-11-09: to DXC US Latin America Corporation
```

## Which organizations receive space and pass it on soon afterward?

`--type resource` leaves out steps reported as mergers. Several entries starting with Japan Network Information Center are members of the Japanese national registry.

```
> ipstory flips --days 90 --by-org --type resource --limit 10

Space received and passed on by the same organization within 90 days.
This shows timing only. It does not show that anything was sold.
IPv4 only. Showing 10 of 73 organizations.
1. Address Limited: 28 flips, 49,920 unique addresses, median 71 days held
2. DuPont Specialty Products USA LLC: 21 flips, 6,656 unique addresses, median 58 days held
3. Reliance Jio Infocomm Pte.Ltd: 19 flips, 2,621,440 unique addresses, median 48 days held
4. Japan Network Information Center/GMO-BRS: 19 flips, 174,080 unique addresses, median 48 days held
5. Japan Network Information Center/BBIXINTLNET: 13 flips, 1,118,208 unique addresses, median 35 days held
6. Japan Network Information Center/vectant: 6 flips, 181,248 unique addresses, median 26 days held
7. Earth Telecommunication ( pvt ) Limited: 6 flips, 7,168 unique addresses, median 38 days held
8. Japan Network Information Center/jcn: 4 flips, 45,056 unique addresses, median 0 days held
9. Japan Network Information Center/JPNE: 4 flips, 24,576 unique addresses, median 77 days held
10. GMO-Z.COM PTE. LTD.: 4 flips, 3,328 unique addresses, median 32 days held
```

## How much space has passed through DOJ-USMS?

The 261,120 addresses received equal the total in the federal forfeiture order, block for block.

```
> ipstory org DOJ-USMS --limit 1

US Marshals Service: recorded IPv4 transfers.
Received: 261,120 unique addresses in 64 transfers.
Sent: 233,216 unique addresses in 103 transfers.
Net change through transfers: plus 27,904 addresses.
Inferred: 27,904 addresses have this organization as their latest recorded recipient, at any date. Space never transferred is not included.

Matched the curated group US Marshals Service, 2 published names:
  DOJ-USMS
  U.S. Marshals Service in accordance with the Final Order of Forfeiture
Note: ARIN records forfeited space arriving under the long name and mostly leaving as DOJ-USMS. No record links the two names. ipstory treats them as one agency because USMS is its abbreviation.
Outside context: The court in the Micfo fraud case ordered forfeiture of part of the address rights obtained from ARIN.
Source: https://www.supremecourt.gov/docket/docketfiles/html/public/25-6167.html

Largest sources, by unique addresses:
1. Micfo: 261,120 in 64 transfers

Largest recipients, by unique addresses:
1. Nimbus Limited.: 28,672 in 14 transfers
2. Core IP Solutions LLC: 26,624 in 8 transfers
3. PhoenixNAP LLC: 16,384 in 1 transfer
4. Velocity Network, Inc.: 16,384 in 1 transfer
5. Japan Network Information Center/GLBBADM: 12,288 in 2 transfers

By year, adding up every transfer:
2024: received 261,120, sent 0
2025: received 0, sent 85,504
2026: received 0, sent 147,712

Transfers, newest first:
Showing 1 to 1 of 167. Use --offset 1 for more, or --limit 0 for all.

1. 2026-12-18: 209.161.108.0/22, 1,024 addresses
From: DOJ-USMS (US)
To: THUNDERBOX INC (US)
Reported by ARIN as: resource transfer.
Record: T9af5c6bf
```

## Which single-holder /8 blocks are the most fragmented?

45.0.0.0/8 leads because its first holder returned most of it to ARIN, which gave it out again in small pieces. That is not a transfer, so only part of it shows as transferred.

```
> ipstory legacy --limit 10

/8 blocks registered as one undivided entry in 2003 and 2004 data, most fragmented first.
Pieces are runs of neighbouring space with one holder in current registry statistics.
Showing 10 of 43.
1. 45.0.0.0/8: 9,713 pieces, 7,229 holders, 34.16 percent transferred in 3,802 transfers, first recorded source mostly AT&T Internet Services
2. 43.0.0.0/8: 1,632 pieces, 1,411 holders, 89.9 percent transferred in 490 transfers, first recorded source mostly APIDTT PTY LTD
3. 51.0.0.0/8: 141 pieces, 31 holders, 6.49 percent transferred in 16 transfers, first recorded source mostly S.C. GVM SISTEM 2003 S.R.L.
4. 52.0.0.0/8: 136 pieces, 116 holders, 100.0 percent transferred in 184 transfers, first recorded source mostly E.I. du Pont de Nemours and Co., Inc.
5. 57.0.0.0/8: 116 pieces, 21 holders, 11.33 percent transferred in 28 transfers, first recorded source mostly SITA Switzerland Sarl
6. 40.0.0.0/8: 103 pieces, 12 holders, 59.96 percent transferred in 96 transfers, first recorded source mostly Eli Lilly and Company
7. 9.0.0.0/8: 87 pieces, 22 holders, 39.85 percent transferred in 97 transfers, first recorded source mostly IBM
8. 56.0.0.0/8: 64 pieces, 2 holders, 82.03 percent transferred in 210 transfers, first recorded source mostly United States Postal Service.
9. 15.0.0.0/8: 60 pieces, 13 holders, 100.0 percent transferred in 145 transfers, first recorded source mostly Hewlett-Packard Company
10. 54.0.0.0/8: 59 pieces, 7 holders, 83.98 percent transferred in 83 transfers, first recorded source mostly Merck and Co., Inc.
```

## How has the volume of transfers between registries changed?

```
> ipstory trends --inter-rir --since 2022

IPv4 transfer volume by year.
Volume adds up every transfer. Unique counts each address once per period.
The last period, 2026, may be incomplete.
2022: 10,686,720 addresses, 461 transfers between registries
  ARIN to RIPE NCC: 6,434,048
  RIPE NCC to ARIN: 2,183,680
  APNIC to ARIN: 900,608
  ARIN to APNIC: 371,968
  LACNIC to RIPE NCC: 370,432
  APNIC to RIPE NCC: 209,920
  RIPE NCC to APNIC: 194,048
  LACNIC to ARIN: 14,336
  ARIN to LACNIC: 5,632
  RIPE NCC to LACNIC: 2,048
2023: 11,050,752 addresses, 508 transfers between registries
  ARIN to RIPE NCC: 7,736,576
  RIPE NCC to ARIN: 2,007,296
  APNIC to RIPE NCC: 674,816
  RIPE NCC to APNIC: 286,208
  APNIC to ARIN: 185,600
  ARIN to APNIC: 53,504
  LACNIC to APNIC: 38,912
  LACNIC to RIPE NCC: 35,328
  LACNIC to ARIN: 14,336
  ARIN to LACNIC: 7,680
  APNIC to LACNIC: 7,424
  RIPE NCC to LACNIC: 3,072
2024: 14,104,064 addresses, 734 transfers between registries
  ARIN to RIPE NCC: 7,870,720
  RIPE NCC to ARIN: 4,170,752
  APNIC to RIPE NCC: 1,330,176
  APNIC to ARIN: 423,680
  ARIN to APNIC: 193,024
  RIPE NCC to APNIC: 65,792
  LACNIC to ARIN: 16,384
  APNIC to LACNIC: 14,336
  LACNIC to RIPE NCC: 8,192
  RIPE NCC to LACNIC: 5,632
  ARIN to LACNIC: 4,352
  LACNIC to APNIC: 1,024
2025: 20,671,744 addresses, 1,363 transfers between registries
  ARIN to RIPE NCC: 10,132,224
  LACNIC to ARIN: 7,117,824
  RIPE NCC to ARIN: 1,113,856
  ARIN to APNIC: 847,360
  APNIC to ARIN: 648,960
  RIPE NCC to APNIC: 314,624
  APNIC to RIPE NCC: 300,032
  ARIN to LACNIC: 149,504
  LACNIC to RIPE NCC: 37,632
  RIPE NCC to LACNIC: 5,376
  LACNIC to APNIC: 4,096
  APNIC to LACNIC: 256
2026: 14,428,416 addresses, 1,617 transfers between registries
  ARIN to RIPE NCC: 6,891,264
  ARIN to APNIC: 2,621,952
  RIPE NCC to ARIN: 1,340,416
  LACNIC to ARIN: 1,100,032
  LACNIC to RIPE NCC: 1,075,200
  RIPE NCC to APNIC: 615,424
  LACNIC to APNIC: 344,064
  APNIC to RIPE NCC: 223,232
  APNIC to ARIN: 107,776
  ARIN to LACNIC: 76,800
  RIPE NCC to LACNIC: 31,744
  APNIC to LACNIC: 512
```
