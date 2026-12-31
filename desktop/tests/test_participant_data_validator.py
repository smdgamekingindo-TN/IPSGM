import unittest
from datetime import date, datetime

from ipsgm.services.participant_data_validator import ParticipantDataValidator


class ParticipantDataValidatorTests(unittest.TestCase):
    def setUp(self):
        self.validator = ParticipantDataValidator()

    def test_normalizes_name_pin_gender_and_ignores_old_fields(self):
        result = self.validator.validate([{
            "participant_name": "  Student   One ",
            "pin_number": " 26010-cm-001 ",
            "gender": "boy",
            "date_of_birth": "01/02/2007",
        }])
        item = result["records"][0]
        self.assertEqual(item["record"]["participant_name"], "Student One")
        self.assertEqual(item["record"]["pin_number"], "26010-CM-001")
        self.assertEqual(item["record"]["gender"], "Male")
        self.assertNotIn("date_of_birth", item["record"])
        self.assertEqual(item["status"], "valid")

    def test_duplicate_pins_mark_every_occurrence_invalid(self):
        result = self.validator.validate([
            {"participant_name": "One", "pin_number": "abc-001"},
            {"participant_name": "Two", "pin_number": " ABC-001 "},
        ])
        self.assertEqual(result["summary"]["invalid"], 2)
        self.assertTrue(all("Duplicate PIN" in item["errors"][0] for item in result["records"]))

    def test_missing_required_fields_are_errors(self):
        result = self.validator.validate([{"participant_name": "", "pin_number": ""}])
        self.assertEqual(result["summary"]["valid"], 0)
        self.assertEqual(len(result["records"][0]["errors"]), 2)

    def test_unknown_gender_warns_without_checking_removed_fields(self):
        result = self.validator.validate([{
            "participant_name": "Student",
            "pin_number": "PIN-1",
            "gender": "unknown-value",
            "date_of_birth": "not-a-date",
        }])
        item = result["records"][0]
        self.assertEqual(item["status"], "valid")
        self.assertIsNone(item["record"]["gender"])
        self.assertNotIn("date_of_birth", item["record"])
        self.assertEqual(len(item["warnings"]), 1)

    def test_ignores_excel_date_values(self):
        result = self.validator.validate([{
            "participant_name": "Student",
            "pin_number": "PIN-2",
            "date_of_birth": datetime(2007, 5, 6),
        }])
        self.assertNotIn("date_of_birth", result["records"][0]["record"])


if __name__ == "__main__":
    unittest.main()
