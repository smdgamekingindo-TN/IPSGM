import unittest

from ipsgm.services.participant_mapping_service import ParticipantMappingService


class ParticipantMappingServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = ParticipantMappingService()

    def test_maps_rows_using_operator_selected_column_indexes(self):
        rows = [
            ["001", "Student One", "100m", "F"],
            ["002", "Student Two", "Long Jump", "M"],
        ]
        result = self.service.map_rows(rows, {
            0: "pin_number",
            1: "participant_name",
            3: "gender",
        })
        self.assertEqual(result[0]["participant_name"], "Student One")
        self.assertEqual(result[1]["pin_number"], "002")
        self.assertNotIn("event_name", result[0])

    def test_rejects_two_columns_mapped_to_same_field(self):
        with self.assertRaisesRegex(ValueError, "only one source column"):
            self.service.map_rows([["A", "B"]], {0: "participant_name", 1: "participant_name"})

    def test_rejects_unknown_target_field(self):
        with self.assertRaisesRegex(ValueError, "Unknown target"):
            self.service.map_rows([["x"]], {0: "made_up_field"})

    def test_rejects_negative_source_column_indexes(self):
        with self.assertRaisesRegex(ValueError, "non-negative integers"):
            self.service.map_rows([["PIN-1", "Student"]], {-1: "participant_name"})

    def test_rejects_non_integer_source_column_indexes(self):
        with self.assertRaisesRegex(ValueError, "non-negative integers"):
            self.service.map_rows([["PIN-1", "Student"]], {"0": "participant_name"})

    def test_empty_mapping_returns_no_records(self):
        self.assertEqual(self.service.map_rows([["x"], ["y"]], {}), [])


if __name__ == "__main__":
    unittest.main()
