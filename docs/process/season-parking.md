# Process 2: buying and keeping season parking

> Desk study on public data, not affiliated with HDB or any agency. The motorist's side of the As-Is follows HDB's
> public pages (sources H4 to H7 in [DATA_SOURCES.md](../../DATA_SOURCES.md), read on 18 November 2026, no login).
> Back-office steps are **assumptions** and are labelled as such. Pain points are hypotheses drawn from the published
> rules, to be checked against e-service data; the To-Be is a proposal.

## As-Is

![As-Is: season parking](../../process/rendered/season-parking-as-is.svg)

Source: [`process/season-parking-as-is.bpmn`](../../process/season-parking-as-is.bpmn).

What the public pages say a motorist does (paraphrased):

1. Check lot availability online and buy season parking through the e-Service (HDB InfoWEB or the MyHDB app),
   paying by credit card or direct debit (H4).
2. At car parks with high occupancy, sales open on different days of the month for different priority groups: a
   household's first vehicle first, then second and subsequent vehicles, then other groups such as non-residents
   (H4). Sales are first come, first served, and a lot is allocated only if one is available at the point of
   purchase. Popular car parks may also need supporting documents, such as a company letter for a company vehicle (H4).
3. Season parking is sold by calendar month, in advance. The motorist either sets up auto-renewal by GIRO or card,
   which needs its own application for each season parking record, or renews manually through the e-Service or AXS
   before expiry (H5). Motorists without the listed internet banking can apply for GIRO on a paper form sent by post (H5).
4. If it expires, the vehicle may not use season lots and pays short-term charges, which are not refunded (H5).
5. Terminating season parking refunds the unexpired part from the day after the request; it does not cancel the
   GIRO arrangement, which has to be cancelled separately (H5, H6).

Assumed back office: document checks for popular car parks are done by staff; lots are sold against an availability
count at the moment of purchase.

## Pain points (hypotheses from the published rules)

| ID | Pain point | Evidence from the public pages | Answered by |
|---|---|---|---|
| **S1** | At high-occupancy car parks, sales open on fixed days and go to whoever books first, so motorists race on the opening day | H4 describes booking days per priority group and first come, first served sales | Waitlist with offers when a lot is released (S-16) |
| **S2** | Supporting documents for popular car parks are checked as a separate step | H4 lists documents to submit for verification | Record checks against existing data where sharing allows; staff see exceptions only (To-Be) |
| **S3** | Auto-renewal is a separate application per record, and terminating does not stop GIRO | H5 says each record needs its own application and that termination does not cancel GIRO | Renewal consent at purchase (S-14); termination ends renewal (S-13) |
| **S4** | A missed manual renewal costs the motorist short-term charges | H5 says expired holders pay short-term charges, not refunded | Reminder before expiry (S-15) |
| **S5** | Lots are sold against availability at the point of purchase, not against how full the car park actually gets | H4 describes allocation at point of purchase; this study's utilisation analysis shows which car parks are persistently saturated or under-used | Quota informed by observed night occupancy (S-12, S-16) |

## To-Be (proposal)

![To-Be: season parking](../../process/rendered/season-parking-to-be.svg)

Source: [`process/season-parking-to-be.bpmn`](../../process/season-parking-to-be.bpmn).

| Change | Type | Pain point |
|---|---|---|
| One application covers the car park, the vehicle and the renewal consent (GIRO or card) | Simplify | S3 |
| Eligibility and documents checked against existing records; staff handle exceptions only | Automate | S2 |
| A quota per car park, set from observed night occupancy, decides offers | Digitalise | S5 |
| Waitlist with notification replaces the booking-day race | Eliminate | S1 |
| Termination cancels the renewal mandate in the same step | Eliminate | S3 |
| Reminder before expiry for manual renewers | Automate | S4 |

What stays HDB's policy and is not changed here: who belongs to which priority group, the Tier 1 and Tier 2 rates,
and the order of allocation. The waitlist keeps that order.

## Requirements for the vendor

User stories S-12 to S-16 in [`backlog/stories.yaml`](../../backlog/stories.yaml), acceptance criteria in
[`features/spec/season_parking.feature`](../../features/spec/season_parking.feature) and
[`features/executable/carpark_classification.feature`](../../features/executable/carpark_classification.feature).
