import unittest

from ipsgm.services.participant_eligibility_service import (
    EligibilityRules,
    ParticipantEligibilityService,
)


class ParticipantEligibilityServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = ParticipantEligibilityService(EligibilityRules(current_ipsm_year=2026))

    def student(self, **overrides):
        value = {
            "participant_name": "Student One",
            "pin_number": "26010-CM-053",
            "date_of_birth": "2007-01-01",
            "gender": "Male",
            "regular_student": True,
        }
        value.update(overrides)
        return value

    def test_age_under_21_on_commencement_date_is_eligible(self):
        result = self.service.evaluate(self.student(date_of_birth="2005-06-02"), "Regional")
        self.assertFalse(any("Age" in item for item in result["errors"]))
        self.assertTrue(any("under 21" in item for item in result["passed"]))

    def test_age_21_on_commencement_date_is_ineligible(self):
        result = self.service.evaluate(self.student(date_of_birth="2005-06-01"), "Regional")
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("must be under 21" in item for item in result["errors"]))

    def test_missing_or_invalid_dob_is_ineligible(self):
        result = self.service.evaluate(self.student(date_of_birth=""), "Regional")
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("Date of birth" in item for item in result["errors"]))

    def test_participation_history_limit_by_current_study_year(self):
        first_year = self.service.evaluate(
            self.student(pin_number="26010CM001"), "Regional",
            participation_history_count=3, participation_history_verified=True,
        )
        second_year = self.service.evaluate(
            self.student(pin_number="25010-CM-001"), "Regional",
            participation_history_count=2, participation_history_verified=True,
        )
        third_year = self.service.evaluate(
            self.student(pin_number="24010-CM-001"), "Regional",
            participation_history_count=1, participation_history_verified=True,
        )
        for result in (first_year, second_year, third_year):
            self.assertEqual(result["status"], "INELIGIBLE")
            self.assertTrue(any("Participation history limit reached" in e for e in result["errors"]))

    def test_unverified_participation_history_requires_review(self):
        result = self.service.evaluate(self.student(), "Regional")
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertTrue(any("history has not been verified" in item for item in result["reviews"]))

    def test_gender_mismatch_is_ineligible_during_eligibility_check(self):
        result = self.service.evaluate(
            self.student(gender="Female"), "Regional",
            [{"event_id": 3, "event_name": "Boys Kabaddi", "gender_category": "Male", "sport_type": "games"}],
        )
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("Gender mismatch" in item for item in result["errors"]))

    def test_college_event_roster_capacity_is_checked(self):
        result = self.service.evaluate(
            self.student(), "Regional",
            college_event_counts={12: {"assigned": 13, "capacity": 12}},
        )
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("College event capacity exceeded" in item for item in result["errors"]))

    def test_pin_cohorts_2024_2025_2026_are_eligible_for_2026_ipsm(self):
        for pin in ("24010-CM-053", "25010-CM-053", "26010CS053"):
            with self.subTest(pin=pin):
                result = self.service.evaluate(self.student(pin_number=pin), "Regional")
                self.assertNotEqual(result["status"], "INELIGIBLE")
                self.assertTrue(any("PIN admission year" in item for item in result["passed"]))

    def test_pin_cohort_2023_is_too_old_for_2026_ipsm(self):
        result = self.service.evaluate(self.student(pin_number="23010-CM-053"), "Regional")
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("outside the eligible range 2024-2026" in item for item in result["errors"]))

    def test_future_pin_cohort_is_not_eligible(self):
        result = self.service.evaluate(self.student(pin_number="27010-CM-053"), "Regional")
        self.assertEqual(result["status"], "INELIGIBLE")

    def test_invalid_pin_year_is_rejected(self):
        result = self.service.evaluate(self.student(pin_number="PIN-001"), "Regional")
        self.assertEqual(result["status"], "INELIGIBLE")

    def test_industrial_training_in_academic_schedule_is_accepted(self):
        result = self.service.evaluate(
            self.student(regular_student=False, industrial_training=True,
                         industrial_training_in_academic_schedule=True),
            "Regional",
        )
        self.assertFalse(any("Student is not confirmed" in item for item in result["errors"]))

    def test_boys_athletics_three_track_two_field_is_valid(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(3)
        ] + [
            {"sport_type": "athletics", "event_type": "field"} for _ in range(2)
        ]
        result = self.service.evaluate(self.student(), "Regional", events)
        self.assertFalse(any("athletics participation must total" in item for item in result["reviews"]))

    def test_boys_athletics_two_track_three_field_is_also_valid(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(2)
        ] + [
            {"sport_type": "athletics", "event_type": "field"} for _ in range(3)
        ]
        result = self.service.evaluate(self.student(), "Regional", events)
        self.assertFalse(any("athletics participation must total" in item for item in result["reviews"]))

    def test_incomplete_boys_athletics_mix_requires_review(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(2)
        ] + [
            {"sport_type": "athletics", "event_type": "field"} for _ in range(2)
        ]
        result = self.service.evaluate(self.student(), "Regional", events)
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertTrue(any("allowed track/field combination" in item for item in result["reviews"]))

    def test_boys_athletics_total_cannot_exceed_five_events(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(4)
        ] + [
            {"sport_type": "athletics", "event_type": "field"} for _ in range(2)
        ]
        result = self.service.evaluate(self.student(), "Regional", events)
        self.assertEqual(result["status"], "INELIGIBLE")

    def test_girls_athletics_limit_two_track_two_field(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(3)
        ]
        result = self.service.evaluate(self.student(gender="Female"), "Regional", events)
        self.assertEqual(result["status"], "INELIGIBLE")

    def test_girls_athletics_counts_are_maximums_not_required_exact_counts(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"},
            {"sport_type": "athletics", "event_type": "field"},
        ]
        result = self.service.evaluate(self.student(gender="Female"), "Regional", events)
        self.assertNotEqual(result["status"], "INELIGIBLE")
        self.assertFalse(any("participation must total" in item for item in result["reviews"]))

    def test_duplicate_event_registration_is_ineligible(self):
        proposed = [{"event_id": 12, "sport_type": "games", "event_name": "Kabaddi"}]
        existing = [{"event_id": 12, "sport_type": "games", "event_name": "Kabaddi"}]
        result = self.service.evaluate(self.student(), "Regional", proposed, existing)
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("Duplicate event participation" in item for item in result["errors"]))

    def test_unclassified_athletics_event_requires_review(self):
        result = self.service.evaluate(
            self.student(), "Regional",
            [{"sport_type": "athletics", "event_name": "Relay"}],
        )
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertTrue(any("must be classified" in item for item in result["reviews"]))


if __name__ == "__main__":
    unittest.main()
