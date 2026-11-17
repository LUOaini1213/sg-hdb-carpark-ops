@E1 @E2
Feature: Withholding bad counts and the vendor incident workflow
  Specification for systems that do not exist yet. Severities, clocks and the verification
  window come from docs/process/runbook.md.

  @S-05
  Scenario: A frozen counter is published as "no data" with a reason
    Given car park "FZ1" is flagged "frozen_count"
    When the next snapshot is published to consumers
    Then car park "FZ1" carries no lots_available value
    And it carries the reason code "frozen_count"
    And every other car park in the snapshot is published unchanged

  @S-05
  Scenario: A car park that passes again is published again
    Given car park "FZ1" was withheld for "frozen_count"
    And its count has changed and passed every rule in the latest snapshot
    When the next snapshot is published to consumers
    Then car park "FZ1" carries its lots_available value again

  @S-07
  Scenario: A repeated breach updates the open ticket instead of opening a new one
    Given an open ticket for car park "FZ1" and rule "frozen_count"
    When the same breach is detected in the next snapshot
    Then no new ticket is opened
    And the open ticket records the latest readings

  @S-07
  Scenario: The work order carries an evidence pack
    Given a breach of rule "available_exceeds_total" at car park "A88"
    When the ticket is dispatched to the vendor
    Then the work order lists the car park, the rule, the first and latest breaching readings and the update times

  @S-08
  Scenario: A P2 ticket warns before its response clock runs out
    Given a P2 ticket opened at 09:00 with the runbook's response time for P2
    When three quarters of the response time has passed without vendor acknowledgement
    Then the duty analyst is alerted
    And the ticket shows the time left

  @S-09
  Scenario: A ticket closes only after automatic verification
    Given the vendor marks the ticket for car park "FZ1" resolved
    When the car park's counts change at least once and pass every rule for two hours
    Then the ticket closes with outcome "verified"

  @S-09
  Scenario: A fix that does not hold reopens the ticket
    Given the vendor marks the ticket for car park "FZ1" resolved
    When the car park's count is unchanged for the following two hours
    Then the ticket is reopened and returned to the vendor

  @S-10
  Scenario: Detection and repair times are recorded on closure
    Given a ticket whose first breaching reading, detection, dispatch and verification times are known
    When the ticket closes
    Then time to detect and time to repair are stored in minutes
    And the monthly vendor report includes them by fault type
