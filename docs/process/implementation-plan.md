# Implementation plan: feed monitoring first, then the vendor workflow, then season parking

> Desk study on public data, not affiliated with HDB or any agency. Durations, roles and the meeting cadence are
> **assumptions** (provenance: ASSUMPTION and ILLUSTRATIVE) for a plan that would be re-made with the real team, vendor
> contract and budget. Week numbers count from project start.

## Scope and releases

| Release | What goes live | Stories | Why this order |
|---|---|---|---|
| R1 Feed monitoring | Contract rules on every poll, frozen-counter detection, daily reconciliation, schema check, withholding failing records | `S-01` to `S-06` | Biggest measured problem; no dependency on the vendor's systems beyond the existing feed |
| R2 Vendor workflow and reporting | Tickets with evidence packs, severity clocks, automatic verification, detection and repair times, weekly service-level report, saturated and under-used lists | `S-07` to `S-12` | Needs R1's rule results; changes how the vendor works, so it follows a contract amendment |
| R3 Season parking | Termination ends auto-renewal, renewal consent at purchase, expiry reminders, waitlist | `S-13` to `S-16` | Customer-facing e-Service change with its own testing and communications |

## Milestones

| Week | Milestone | Exit criteria | Accountable (generic role) |
|---|---|---|---|
| 2 | Discovery complete | Current fault-handling process confirmed with operations staff; As-Is model corrected; access to feed logs and the master list agreed | Product owner |
| 4 | Data contract signed off (v1.0) | Producer, publisher and steward agree fields, rules, thresholds and service levels; change requests logged with owners | Operations-technology lead |
| 6 | R1 build complete | Executable scenarios pass in CI; mutation check catches every planted defect; rules run on a live poll in a test environment | Vendor delivery lead |
| 8 | R1 parallel run done | Two weeks of rules running beside current practice; alert thresholds re-calibrated on per-minute polling; false alarms reviewed | Operations-technology lead |
| 9 | R1 go-live | Runbook rehearsed; on-call rota in place; backlog clearance plan agreed with the vendor | Operations manager |
| 9-13 | Hypercare and backlog clearance | Day-one backlog of car-park tickets worked down in agreed weekly batches; daily stand-up with the vendor | Operations manager |
| 14 | R2 go-live | Contract amendment for tickets and clocks signed; UAT of `S-07` to `S-12` signed off | Product owner |
| 18 | Handover to business as usual | KPIs reported for a month; first monthly vendor review held on ticket data | Operations manager |
| 20-28 | R3 delivery | e-Service changes tested with motorists; communications ready; go-live in a low-renewal week | Product owner |

## Governance and meetings

| Meeting | When | Who | Purpose |
|---|---|---|---|
| Project meeting | Weekly | Product owner, operations-technology lead, vendor delivery lead, business analyst | Progress against milestones, RAID log, decisions needed, next week's priorities |
| Vendor stand-up | Daily in build and hypercare | Analyst and vendor engineers | Blockers, open tickets |
| Steering group | Monthly | Operations manager, IT lead, vendor account lead | Scope, budget, risks above the project's tolerance, go/no-go decisions |
| Vendor service review | Monthly after go-live | Operations manager, vendor account lead | Service levels against the contract, detection and repair times, recurring faults |

Project meeting agenda (thirty minutes): status by milestone (on track, at risk, late) with evidence; RAID changes;
decisions and owners; actions due. A one-page status report goes out the same day.

## RAID log (starting entries)

| Type | Item | Owner | Response |
|---|---|---|---|
| Risk | The vendor cannot reset counters remotely, so every frozen counter needs a site visit | Vendor delivery lead | Confirm in discovery; size the backlog clearance plan in site visits |
| Risk | Withholding counts makes apps show "no data" for many car parks on day one | Operations-technology lead | Clear the worst backlog first; brief consumers before go-live with sample payloads |
| Risk | Thresholds tuned on half-hourly public data misfire on per-minute polling | Analyst | Parallel run and re-calibration before go-live |
| Assumption | The feed's producer can add an offset to timestamps and lot counts to the master list | Operations-technology lead | Logged as change requests in the contract |
| Issue | Car parks with electronic parking that never appear in the feed, including the barrier-free pilot car parks | Operations-technology lead | Confirm with the master-list owner which should report; add them to the producer's scope |
| Dependency | Ticketing tool and its integration interface | IT lead | Choose in discovery; `S-07` estimate assumes an existing tool with an API |

## RACI

| Activity | Product owner | Operations-technology lead | Analyst | Vendor | Operations manager |
|---|---|---|---|---|---|
| Data contract | A | R | C | C | I |
| Rules and monitoring (R1) | A | R | R | C | I |
| Ticket workflow and clocks (R2) | A | C | R | R | C |
| Backlog clearance | I | C | R | R | A |
| UAT sign-off | A | R | R | C | C |
| Post-go-live operations | I | R | R | R | A |

R responsible, A accountable, C consulted, I informed.
