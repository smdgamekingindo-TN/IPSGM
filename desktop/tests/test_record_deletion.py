import sqlite3
import unittest

from ipsgm.database.record_deletion import delete_record_tree


class RecordDeletionTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.executescript(
            """
            CREATE TABLE students (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE event_assignments (
                id INTEGER PRIMARY KEY,
                student_id INTEGER NOT NULL REFERENCES students(id)
            );
            CREATE TABLE assignment_notes (
                assignment_id INTEGER NOT NULL REFERENCES event_assignments(id),
                note TEXT NOT NULL
            );
            CREATE TABLE student_tags (
                student_id INTEGER NOT NULL REFERENCES students(id),
                tag TEXT NOT NULL
            );
            CREATE TABLE unrelated_rows (id INTEGER PRIMARY KEY, value TEXT);
            INSERT INTO students (id, name) VALUES (1, 'Selected'), (2, 'Keep');
            INSERT INTO event_assignments (id, student_id) VALUES (10, 1), (20, 2);
            INSERT INTO assignment_notes (assignment_id, note) VALUES (10, 'remove'), (20, 'keep');
            INSERT INTO student_tags (student_id, tag) VALUES (1, 'remove'), (2, 'keep');
            INSERT INTO unrelated_rows (id, value) VALUES (1, 'unrelated');
            """
        )

    def tearDown(self):
        self.connection.close()

    def test_deletes_only_selected_student_and_all_fk_dependants(self):
        deleted = delete_record_tree(self.connection, "students", "id", 1)
        self.assertTrue(deleted)
        self.assertIsNone(
            self.connection.execute("SELECT id FROM students WHERE id=1").fetchone()
        )
        self.assertIsNotNone(
            self.connection.execute("SELECT id FROM students WHERE id=2").fetchone()
        )
        self.assertEqual(
            self.connection.execute("SELECT COUNT(*) FROM event_assignments WHERE student_id=1").fetchone()[0],
            0,
        )
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM assignment_notes WHERE note='remove'"
            ).fetchone()[0],
            0,
        )
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM student_tags WHERE student_id=1"
            ).fetchone()[0],
            0,
        )
        self.assertEqual(
            self.connection.execute("SELECT COUNT(*) FROM unrelated_rows").fetchone()[0],
            1,
        )

    def test_returns_false_for_missing_record(self):
        self.assertFalse(delete_record_tree(self.connection, "students", "id", 999))

    def test_deletes_matching_student_payment_markers_only(self):
        self.connection.executescript(
            """
            CREATE TABLE payment_records (id INTEGER PRIMARY KEY, notes TEXT);
            INSERT INTO payment_records (notes) VALUES
                ('PERSON_PAYMENT|STUDENT|1|REGIONAL'),
                ('PERSON_PAYMENT|STUDENT|1|STATE'),
                ('PERSON_PAYMENT|STUDENT|10|REGIONAL'),
                ('PERSON_PAYMENT|STUDENT|2|REGIONAL'),
                ('PERSON_PAYMENT|STAFF|1|REGIONAL');
            """
        )
        self.assertTrue(delete_record_tree(self.connection, "students", "id", 1))
        remaining = {
            row["notes"] for row in self.connection.execute("SELECT notes FROM payment_records")
        }
        self.assertEqual(
            remaining,
            {
                "PERSON_PAYMENT|STUDENT|10|REGIONAL",
                "PERSON_PAYMENT|STUDENT|2|REGIONAL",
                "PERSON_PAYMENT|STAFF|1|REGIONAL",
            },
        )


if __name__ == "__main__":
    unittest.main()
