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

    def test_pin_cohorts_2024_2025_2026_are_eligible_for_2026_ipsm(self):
        for pin in ("24010-CM-053", "25010-CM-053", "26010CS053"):
            with self.subTest(pin=pin):
                result = self.service.evaluate(self.student(pin_number=pin), "Regional")
                self.assertNotEqual(result["status"], "INELIGIBLE")
                self.assertTrue(any("PIN admission year" in item for item in result["passed"]))

    def test_exact_supplied_pin_formats_extract_joining_year(self):
        for pin in ("24010-CM-0011", "25010-CM-001", "26010CS001"):
            with self.subTest(pin=pin):
                result = self.service.evaluate(self.student(pin_number=pin), "Regional")
                self.assertNotEqual(result["status"], "INELIGIBLE")
                self.assertTrue(any("PIN admission year" in item for item in result["passed"]))

    def test_joining_year_window_moves_with_configured_ipsm_year(self):
        service = ParticipantEligibilityService(EligibilityRules(current_ipsm_year=2027))
        for pin in ("25010-CM-001", "26010CS001", "27010-CM-001"):
            with self.subTest(pin=pin):
                result = service.evaluate(self.student(pin_number=pin), "Regional")
                self.assertNotEqual(result["status"], "INELIGIBLE")
        old = service.evaluate(self.student(pin_number="24010-CM-001"), "Regional")
        self.assertEqual(old["status"], "INELIGIBLE")

    def test_age_is_not_checked_when_dob_is_missing(self):
        result = self.service.evaluate(self.student(date_of_birth=None), "Regional")
        self.assertNotEqual(result["status"], "INELIGIBLE")
        self.assertFalse(any("age" in item.casefold() for item in result["errors"] + result["reviews"]))

    def test_age_is_not_checked_even_when_dob_is_present(self):
        result = self.service.evaluate(
            self.student(date_of_birth="2000-01-01"), "Regional"
        )
        self.assertNotEqual(result["status"], "INELIGIBLE")
        self.assertFalse(any("age" in item.casefold() for item in result["errors"] + result["passed"] + result["reviews"]))

    def test_valid_regular_student_is_eligible_without_global_history_warning(self):
        result = self.service.evaluate(self.student(), "Regional")
        self.assertEqual(result["status"], "ELIGIBLE")
        self.assertEqual(result["reviews"], [])

    def test_missing_student_status_requires_review(self):
        result = self.service.evaluate(
            self.student(regular_student=None, industrial_training=None,
                         industrial_training_in_academic_schedule=None),
            "Regional",
        )
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertTrue(any("Student status needs confirmation" in item for item in result["reviews"]))

    def test_missing_date_of_birth_does_not_require_manual_review(self):
        result = self.service.evaluate(self.student(date_of_birth=None), "Regional")
        self.assertEqual(result["status"], "ELIGIBLE")
        self.assertFalse(any("date of birth" in item.casefold() for item in result["reviews"]))

    def test_invalid_date_of_birth_is_ignored_when_age_checks_are_disabled(self):
        result = self.service.evaluate(self.student(date_of_birth="not-a-date"), "Regional")
        self.assertEqual(result["status"], "ELIGIBLE")
        self.assertFalse(any("date of birth" in item.casefold() for item in result["errors"]))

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

    def test_boys_athletics_three_field_events_exceed_the_limit(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(2)
        ] + [
            {"sport_type": "athletics", "event_type": "field"} for _ in range(3)
        ]
        result = self.service.evaluate(self.student(), "Regional", events)
        self.assertEqual(result["status"], "INELIGIBLE")
        self.assertTrue(any("field events; maximum is 2" in item for item in result["errors"]))

    def test_boys_athletics_two_track_two_field_is_allowed(self):
        events = [
            {"sport_type": "athletics", "event_type": "track"} for _ in range(2)
        ] + [
            {"sport_type": "athletics", "event_type": "field"} for _ in range(2)
        ]
        result = self.service.evaluate(self.student(), "Regional", events)
        self.assertNotEqual(result["status"], "INELIGIBLE")
        self.assertFalse(any("allowed track/field combination" in item for item in result["reviews"]))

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
