@E4 @S-12
Feature: Saturated and under-used car parks
  As a car park planning officer
  I want car parks classified from valid readings only
  So that quotas, charger siting and repurposing start from observed use

  Background:
    Given the analysis calls a car park saturated when at least 50% of its readings are 95% full or more
    And under-used when its 95th-percentile occupancy is below 50%
    And it needs valid readings in at least 80% of snapshots
    And it leaves out car parks with fewer than 10 lots

  Scenario: A car park that is nearly full most of the time is saturated
    Given car park "SAT" has 100 lots and 60 of its 100 readings have at most 3 lots free
    When car parks are classified
    Then car park "SAT" is classed "saturated"

  Scenario: A car park that is never half full is under-used
    Given car park "UND" has 100 lots and all of its 100 readings have at least 60 lots free
    When car parks are classified
    Then car park "UND" is classed "underused"

  Scenario: A busy but not full car park is normal
    Given car park "MID" has 100 lots and all of its 100 readings have 20 lots free
    When car parks are classified
    Then car park "MID" is classed "normal"

  Scenario: A loading bay that is always full is too small to classify
    Given car park "LUB" has 4 lots and 90 of its 100 readings have at most 0 lots free
    When car parks are classified
    Then car park "LUB" is classed "small"

  Scenario: Too few valid readings are not classified
    Given car park "GAP" has 100 lots and 60 of its 100 readings have at most 3 lots free
    And only 50 of its readings are valid
    When car parks are classified
    Then car park "GAP" is classed "insufficient"
