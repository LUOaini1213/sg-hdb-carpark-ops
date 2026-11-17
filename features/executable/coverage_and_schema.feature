@E1
Feature: Coverage and payload structure
  As an operations-technology analyst
  I want the feed reconciled with the master list and every payload checked against the schema
  So that missing car parks and silent format changes are noticed on the day they happen

  @S-04
  Scenario: Missing and unknown car parks are listed
    Given the master list holds car parks "A1, B2, C3"
    And the feed reports car parks "A1, B2, X9"
    When the feed is reconciled with the master list
    Then "C3" is listed as missing from the feed
    And "X9" is listed as missing from the master list

  @S-06
  Scenario: A payload in the published format passes
    Given a payload in the published format
    When it is validated against the contract schema
    Then it passes

  @S-06
  Scenario Outline: A payload that changes the published format is rejected
    Given a payload in the published format
    And the payload's <field> is changed to <value>
    When it is validated against the contract schema
    Then it fails on "<field>"

    Examples:
      | field           | value       |
      | lots_available  | number 12   |
      | update_datetime | missing     |
      | lot_type        | text "Z"    |
      | timestamp       | text "noon" |
