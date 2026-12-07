import unittest
from datetime import date

from ipsgm.services.participant_eligibility_service import (
    EligibilityRules,
    ParticipantEligibilityService,
)


class ParticipantEligibilityServiceTests(unittest.TestCase):
    def setUp(self):
        rules = EligibilityRules(
            participation_history_requires_review=False,
            regional_to_state_requires_review=False,
        )
        self.service = ParticipantEligibilityService(rules)

    def student(self, **overrides):
        value = {
            "participant_name": "Student One",
            "pin_number": "PIN-001",
            "date_of_birth": "2007-05-01",
            "gender": "Male",
            "regular_student": True,
        }
        value.update(overrides)
        return value

    def test_under_21_on_reference_date_passes_age_check(self):
        result = self.service.evaluate(self.student(), "Regional")
        self.assertTrue(any("Age requirement satisfied" in item for item in result["passed"]))

    def test_turning_21_on_reference_date_is_ineligible(self):
        result = self.service.evaluate(
            self.student(date_of_birth="2005-06-01"), "Regional"
        )
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("under 21" in item for item in result["errors"]))

    def test_missing_dob_requires_review_not_auto_rejection(self):
        result = self.service.evaluate(self.student(date_of_birth=None), "Regional")
        self.assertEqual(result["status"], "NEEDS_REVIEW")

    def test_industrial_training_in_academic_schedule_is_accepted(self):
        result = self.service.evaluate(
            self.student(regular_student=False, industrial_training=True,
                         industrial_training_in_academic_schedule=True),
            "Regional",
        )
        self.assertFalse(any("Student is not confirmed" in item for item in result["errors"]))

    def test_boys_athletics_allows_four_track_and_one_field(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(4)
        ] + [{"sport_type": "athletics", "event_type": "field"}]
        result = self.service.evaluate(self.student(), "Regional", events)
        self.assertNotEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("total is within the limit (5/5)" in item for item in result["passed"]))

    def test_incomplete_boys_athletics_event_mix_requires_review(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(2)
        ] + [
            {"sport_type": "athletics", "event_type": "field"} for _ in range(2)
        ]
        result = self.service.evaluate(self.student(), "Regional", events)
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertTrue(any("3-track/2-field or 4-track/1-field" in item for item in result["reviews"]))

    def test_boys_athletics_total_cannot_exceed_five_events(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(4)
        ] + [
            {"sport_type": "athletics", "event_type": "field"} for _ in range(2)
        ]
        result = self.service.evaluate(self.student(), "Regional", events)
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("total exceeded: 6 events; maximum is 5" in item for item in result["errors"]))

    def test_boys_athletics_cannot_exceed_four_track_events(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(5)
        ]
        result = self.service.evaluate(self.student(), "Regional", events)
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("track events; maximum is 4" in item for item in result["errors"]))

    def test_girls_athletics_limit_2_track_and_2_field(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(3)
        ]
        result = self.service.evaluate(self.student(gender="Female"), "Regional", events)
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("track events; maximum is 2" in item for item in result["errors"]))

    def test_existing_and_proposed_entries_are_counted_together(self):
        existing = [{"sport_type": "athletics", "event_type": "track"} for _ in range(2)]
        proposed = [{"sport_type": "athletics", "event_type": "track"}]
        result = self.service.evaluate(self.student(), "Regional", proposed, existing)
        self.assertTrue(any("count is within the limit (3/4)" in item for item in result["passed"]))

    def test_duplicate_event_registration_is_ineligible(self):
        proposed = [{"event_id": 12, "sport_type": "games", "event_name": "Kabaddi"}]
        existing = [{"event_id": 12, "sport_type": "games", "event_name": "Kabaddi"}]
        result = self.service.evaluate(self.student(), "Regional", proposed, existing)
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("Duplicate event participation" in item for item in result["errors"]))

    def test_unclassified_athletics_event_requires_review(self):
        result = self.service.evaluate(
            self.student(),
            "Regional",
            [{"sport_type": "athletics", "event_name": "Relay"}],
        )
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertTrue(any("must be classified" in item for item in result["reviews"]))

    def test_state_qualification_is_not_guessed(self):
        service = ParticipantEligibilityService(EligibilityRules(
            participation_history_requires_review=False,
            regional_to_state_requires_review=True,
        ))
        result = service.evaluate(self.student(), "State")
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertTrue(any("qualification must be confirmed" in item for item in result["reviews"]))


if __name__ == "__main__":
    unittest.main()
