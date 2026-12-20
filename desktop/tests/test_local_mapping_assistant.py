import unittest
from unittest.mock import patch
from urllib.error import URLError

from ipsgm.services.local_mapping_assistant import LocalMappingAssistant, LocalModelError


class LocalMappingAssistantTests(unittest.TestCase):
    @patch("ipsgm.services.local_mapping_assistant.urlopen")
    def test_parses_and_filters_model_suggestions(self, mock_urlopen):
        class Response:
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def read(self):
                return b'{"choices":[{"message":{"content":"{\\"mappings\\":[{\\"index\\":0,\\"target_field\\":\\"participant_name\\",\\"confidence\\":0.92},{\\"index\\":8,\\"target_field\\":\\"not_a_field\\",\\"confidence\\":1}]}"}}]}'

        mock_urlopen.return_value = Response()
        result = LocalMappingAssistant().suggest(
            [{"index": 0, "header": "Candidate"}],
            [["Student One"]],
            "local-model",
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["target_field"], "participant_name")

    @patch("ipsgm.services.local_mapping_assistant.urlopen", side_effect=URLError("offline"))
    def test_reports_server_unavailable(self, _mock_urlopen):
        with self.assertRaises(LocalModelError):
            LocalMappingAssistant().suggest([{"index": 0, "header": "Name"}], [], "local-model")

    def test_dedicated_dataset_mapping_does_not_depend_on_classifier_winner(self):
        columns = [
            {"index": 0, "header": "PIN Number"},
            {"index": 1, "header": "Name"},
            {"index": 2, "header": "College Name"},
            {"index": 3, "header": "Sports"},
        ]
        result = LocalMappingAssistant._fallback_sheet_analysis(
            columns, dataset_type="students")
        self.assertEqual(result["dataset_type"], "students")
        self.assertEqual(
            {item["index"]: item["target_field"] for item in result["mappings"]},
            {0: "pin_number", 1: "participant_name", 2: "college_name", 3: "sports"},
        )

    def test_staff_mapping_requires_name_and_cfms_id(self):
        columns = [
            {"index": 0, "header": "Name"},
            {"index": 1, "header": "CFMS ID"},
            {"index": 2, "header": "Cricket"},
        ]
        result = LocalMappingAssistant._fallback_sheet_analysis(
            columns, dataset_type="staff")
        self.assertEqual(result["dataset_type"], "staff")
        self.assertEqual(
            {item["index"]: item["target_field"] for item in result["mappings"]},
            {0: "full_name", 1: "staff_code"},
        )
        self.assertEqual(result["confidence"], 1.0)

    def test_dedicated_room_mapping_uses_room_fields(self):
        columns = [
            {"index": 0, "header": "Host College Code"},
            {"index": 1, "header": "Room No."},
            {"index": 2, "header": "Room Capacity"},
        ]
        result = LocalMappingAssistant._fallback_sheet_analysis(
            columns, dataset_type="rooms")
        self.assertEqual(
            {item["index"]: item["target_field"] for item in result["mappings"]},
            {0: "college_code", 1: "room_number", 2: "capacity"},
        )


if __name__ == "__main__":
    unittest.main()
