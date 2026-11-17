@E3
Feature: Season parking e-service changes
  Specification of proposed changes. Today's rules come from the public HDB pages listed in
  DATA_SOURCES.md (H4 to H7); nothing here describes how HDB's systems work internally.

  @S-13
  Scenario: Terminating season parking cancels its auto-renewal
    Given a motorist whose season parking renews by GIRO
    When the motorist terminates the season parking
    Then the GIRO arrangement for that season parking record is cancelled in the same transaction
    And the confirmation says that no further deductions will be made

  @S-14
  Scenario: Auto-renewal is chosen during the purchase
    Given a motorist buying season parking for two vehicles
    When the motorist chooses card auto-renewal during the purchase
    Then both season parking records renew automatically
    And no separate auto-renewal application is needed

  @S-15
  Scenario: A manual renewer is reminded before the season parking lapses
    Given a motorist who renews manually and whose season parking expires at the end of the month
    When there are seven days left
    Then the motorist receives a reminder with a link to renew
    And the reminder says that short-term charges apply after expiry

  @S-16
  Scenario: A waitlisted motorist is offered a released lot
    Given a high-occupancy car park whose season quota is full
    And a motorist on its waitlist in first position
    When a season parking holder at that car park terminates
    Then the first motorist on the waitlist is offered the lot
    And the offer lapses if not accepted within the offer period

  @S-16
  Scenario: Waitlist order follows the published priority groups
    Given two motorists on the same waitlist, one in the first priority group and one in the third
    When a lot is released
    Then the motorist in the first priority group is offered it first
