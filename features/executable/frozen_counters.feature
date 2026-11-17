@E1 @S-03
Feature: Frozen counters
  As an operations-technology analyst
  I want car parks whose count stops changing to be flagged
  So that a stuck counter is caught even while its feed still looks alive

  Background:
    Given the data contract sets flatline_min_hours to 24 and flatline_max_gap_min to 120

  Scenario: A stuck count with an advancing update time is a frozen counter
    Given car park "FZ1" reports 37 lots available every half hour for 30 hours with its update time advancing
    When the flat-line check runs
    Then car park "FZ1" is classed "frozen_count"

  Scenario: A stuck count with a stuck update time is a dead feed
    Given car park "DD1" reports 37 lots available every half hour for 30 hours with its update time frozen
    When the flat-line check runs
    Then car park "DD1" is classed "flat_dead"

  Scenario: A count that keeps changing is healthy
    Given car park "OK1" reports a count that changes every hour for 30 hours
    When the flat-line check runs
    Then car park "OK1" is classed "healthy"

  Scenario: A quiet night is not a fault
    Given car park "NT1" reports 12 lots available every half hour for 10 hours with its update time advancing
    When the flat-line check runs
    Then car park "NT1" is classed "healthy"

  Scenario: A short gap in the feed does not hide a frozen counter
    Given car park "GP1" reports 37 lots available every half hour for 30 hours with its update time advancing
    And car park "GP1" is missing from the feed for 90 minutes in the middle
    When the flat-line check runs
    Then car park "GP1" is classed "frozen_count"
