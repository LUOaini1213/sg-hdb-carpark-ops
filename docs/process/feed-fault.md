# Process 1: a car park reports wrong availability counts

> Desk study on public data, not affiliated with HDB or any agency. The As-Is model is **ILLUSTRATIVE**: no public
> source describes how availability-feed faults are handled today, so it is a generic, assumed process written to make
> the measured problems concrete. The To-Be is the author's proposal.

## Why this process

The availability feed is what drivers and parking apps see. The data-quality section of the [README](../../README.md#the-availability-feed-and-its-quality)
measures what goes wrong with it over four weeks: car parks whose count stopped changing while their update time kept
advancing, car parks that stopped updating altogether, impossible totals, and car parks that are in the master list but
not in the feed. A frozen count is the dangerous case: the record looks fresh, so nothing downstream questions it.

## As-Is (illustrative)

![As-Is: feed fault](../../process/rendered/feed-fault-as-is.svg)

Source: [`process/feed-fault-as-is.bpmn`](../../process/feed-fault-as-is.bpmn) (opens in bpmn.io or Camunda Modeler).

1. A motorist or app user complains that a count looks wrong, or someone happens to notice.
2. An operations officer logs the case by email or in a spreadsheet and checks the car park on site or by phone.
3. If the count is wrong, the officer emails the vendor's helpdesk and waits; the vendor schedules a visit, repairs or
   resets the counter, and emails back.
4. The officer checks again on site; if it still is not right, the loop repeats; otherwise the case is closed.

## Pain points

| ID | Pain point | Evidence | Answered by |
|---|---|---|---|
| **F1** | Detection waits for a complaint or a chance observation | Frozen counters in the four weeks ran from the first snapshot to the last without any visible correction (README, data quality) | Rules on every snapshot (S-01 to S-03) |
| **F2** | No shared case record: email and spreadsheets | Assumed As-Is; no public ticket data exists | One ticket per car park and rule (S-07) |
| **F3** | Wrong counts stay published while the fault is open | The open feed carries frozen and impossible counts with fresh-looking timestamps | Withhold failing records (S-05) |
| **F4** | Every fix needs another site visit to verify | Assumed As-Is | Evidence pack and automatic verification (S-07, S-09) |
| **F5** | No timestamps, so no detection or repair times and no vendor performance figures | Assumed As-Is | Clocks and times on every ticket (S-08, S-10) |

## To-Be (proposal)

![To-Be: feed fault](../../process/rendered/feed-fault-to-be.svg)

Source: [`process/feed-fault-to-be.bpmn`](../../process/feed-fault-to-be.bpmn).

| Change | Type | Pain point |
|---|---|---|
| Contract rules run on every snapshot (record rules, staleness, flat-lines, coverage) | Automate | F1 |
| Records that fail a rule are withheld and published as "no data" with a reason code | Eliminate | F3 |
| A breach opens one ticket per car park and rule, de-duplicated, with the readings attached | Digitalise | F2 |
| The vendor diagnoses from the evidence pack and resets remotely where possible | Simplify | F4 |
| A fix is verified by the rules (counts move and pass for two hours), not by a visit | Automate | F4 |
| Severity clocks and detection/repair times on every ticket feed the monthly vendor review | Digitalise | F5 |

The detection rules exist already as reference code in [`hdbcp/quality.py`](../../hdbcp/quality.py), with thresholds
read from the [data contract](data-contract.md); the executable scenarios in
[`features/executable`](../../features/executable) check them. After go-live the process runs under the
[runbook](runbook.md) and is measured by the [KPIs](kpis.md).

## Requirements for the vendor

User stories S-01 to S-11 in [`backlog/stories.yaml`](../../backlog/stories.yaml), with Gherkin acceptance criteria in
[`features/`](../../features). Executable scenarios run in the test suite against the reference implementation; the
others specify systems that do not exist yet.
