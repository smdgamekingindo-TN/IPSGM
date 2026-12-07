import io
import unittest

from mobile.file_transfer import _copy_stream


class MobileFileTransferTests(unittest.TestCase):
    def test_copy_stream_reports_exact_bytes_written(self):
        payload = b"IPSGM SQLite backup data" * 100
        source = io.BytesIO(payload)
        destination = io.BytesIO()

        copied = _copy_stream(source, destination)

        self.assertEqual(copied, len(payload))
        self.assertEqual(destination.getvalue(), payload)

    def test_copy_stream_handles_empty_input(self):
        destination = io.BytesIO()

        copied = _copy_stream(io.BytesIO(b""), destination)

        self.assertEqual(copied, 0)
        self.assertEqual(destination.getvalue(), b"")


if __name__ == "__main__":
    unittest.main()
