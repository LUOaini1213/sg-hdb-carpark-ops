@E4
Feature: Feed-health reporting
  Specification for a report that does not exist yet.

  @S-11
  Scenario: The weekly report compares each service level with its target
    Given a week of checked snapshots
    When the weekly feed-health report is produced
    Then it shows completeness, freshness, validity and liveness for the week
    And each is shown next to its target from the data contract
    And any measure below target is marked with an icon and the words "below target"

  @S-11
  Scenario: The report lists the car parks behind a miss
    Given liveness is below target for the week
    When the weekly feed-health report is produced
    Then it lists the car parks with frozen counters, longest first
