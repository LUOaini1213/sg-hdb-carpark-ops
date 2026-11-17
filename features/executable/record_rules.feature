@E1
Feature: Record rules from the data contract
  As an operations-technology analyst
  I want every car park record checked against the contract's record rules
  So that impossible or out-of-date counts are caught before anyone relies on them

  Background:
    Given the data contract sets stale_after_min to 60, dead_after_hours to 24 and clock_skew_tolerance_min to 5

  @S-01
  Scenario Outline: Impossible counts are flagged
    Given a car-lot record with total_lots "<total>" and lots_available "<available>" updated 2 minutes before the snapshot
    When the record rules run
    Then the record is flagged "<flag>"

    Examples:
      | total | available | flag                    |
      | 100   | 120       | available_exceeds_total |
      | 0     | 0         | nonpositive_total       |
      | 50    | -1        | negative_available      |
      | 50    | abc       | unparseable             |

  @S-01
  Scenario: A plausible count passes every rule
    Given a car-lot record with total_lots "100" and lots_available "37" updated 2 minutes before the snapshot
    When the record rules run
    Then the record has no flags

  @S-02
  Scenario Outline: The age of the last update decides whether a record is current
    Given a car-lot record with total_lots "100" and lots_available "37" updated <age> minutes before the snapshot
    When the record rules run
    Then the record is <verdict>

    Examples:
      | age  | verdict                    |
      | 59   | current                    |
      | 61   | flagged "stale"            |
      | 1500 | flagged "dead"             |
      | -6   | flagged "future_timestamp" |
      | -4   | current                    |
