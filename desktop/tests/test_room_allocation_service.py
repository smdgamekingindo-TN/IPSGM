import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.room_allocation_service import (
    DEFAULT_HOST_COLLEGE_CODE,
    DEFAULT_HOST_COLLEGE_NAME,
    RoomAllocationService,
    ensure_default_host_college,
)
from ipsgm.services.student_service import StudentService


class RoomAllocationServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.context = get_connection(Path(self.temp_dir.name) / "rooms.sqlite3")
        self.connection = self.context.__enter__()
        run_migrations(self.connection, Path(__file__).resolve().parents[1] / "migrations")
        self.college_id = self.connection.execute(
            "INSERT INTO colleges (college_code,name) VALUES ('010','Host College')"
        ).lastrowid
        self.other_college_id = self.connection.execute(
            "INSERT INTO colleges (college_code,name) VALUES ('020','Visiting College')"
        ).lastrowid
        self.service = RoomAllocationService(self.connection)
        self.student_service = StudentService(self.connection)

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def test_default_host_is_separate_from_participant_college_code_010(self):
        self.connection.execute(
            "UPDATE colleges SET name='Government Polytechnic Ongole' WHERE id=?",
            (self.college_id,),
        )
        room_id = self.service.create_room(
            host_college_id=self.college_id, room_number="OLD-01", student_capacity=20
        )

        host_id = ensure_default_host_college(self.connection)

        host = self.connection.execute(
            "SELECT college_code, name FROM colleges WHERE id=?", (host_id,)
        ).fetchone()
        participant = self.connection.execute(
            "SELECT college_code, name FROM colleges WHERE id=?", (self.college_id,)
        ).fetchone()
        room = self.connection.execute(
            "SELECT host_college_id FROM accommodation_rooms WHERE id=?", (room_id,)
        ).fetchone()

        self.assertNotEqual(host_id, self.college_id)
        self.assertEqual(host["college_code"], DEFAULT_HOST_COLLEGE_CODE)
        self.assertEqual(host["name"], DEFAULT_HOST_COLLEGE_NAME)
        self.assertEqual(participant["college_code"], "010")
        self.assertEqual(participant["name"], "Government Polytechnic Ongole")
        self.assertEqual(int(room["host_college_id"]), host_id)
        self.assertEqual(ensure_default_host_college(self.connection), host_id)

    def add_students(self, count):
        for index in range(count):
            self.student_service.create_student({
                "college_id": self.other_college_id,
                "pin_number": f"26020-CM-{index + 1:03d}",
                "participant_name": f"Student {index + 1}",
                "gender": "Male",
                "date_of_birth": "2007-05-01",
                "regular_student": True,
            })

    def test_allocate_college_counts_students_and_staff_together(self):
        self.add_students(3)
        for index in range(2):
            self.connection.execute(
                """INSERT INTO staff_members
                   (college_id, staff_code, full_name, staff_category)
                   VALUES (?, ?, ?, 'PARTICIPATING_FACULTY')""",
                (self.other_college_id, f"F{index+1}", f"Faculty {index+1}"),
            )
        self.service.create_room(
            host_college_id=self.college_id, room_number="M-01", student_capacity=4
        )
        outcome = self.service.allocate_college(
            host_college_id=self.college_id,
            participant_college_id=self.other_college_id,
            competition_level="Regional",
        )
        self.assertEqual(outcome["student_count"], 3)
        self.assertEqual(outcome["staff_count"], 2)
        self.assertEqual(outcome["required_participants"], 5)
        self.assertEqual(outcome["total_allocated_students"], 5)
        self.assertEqual(outcome["remaining_students"], 0)
        room = self.service.list_rooms()[0]
        self.assertEqual(int(room["student_capacity"]), 5)

    def test_small_remainder_expands_last_room_instead_of_using_another_room(self):
        self.add_students(154)
        room_ids = [
            self.service.create_room(
                host_college_id=self.college_id,
                room_number=f"R-{index}",
                student_capacity=30,
            )
            for index in range(1, 7)
        ]
        outcome = self.service.allocate_college(
            host_college_id=self.college_id,
            participant_college_id=self.other_college_id,
            competition_level="Regional",
        )
        allocations = self.service.list_allocations(competition_level="Regional")
        by_room = {
            row["room_number"]: int(row["allocated_students"])
            for row in allocations
        }
        self.assertEqual(by_room, {"R-1": 30, "R-2": 30, "R-3": 30, "R-4": 30, "R-5": 34})
        self.assertNotIn("R-6", by_room)
        rooms = {row["room_number"]: int(row["student_capacity"]) for row in self.service.list_rooms()}
        self.assertEqual(rooms["R-5"], 34)
        self.assertEqual(rooms["R-6"], 30)
        self.assertEqual(outcome["remaining_students"], 0)
        self.assertEqual(outcome["total_allocated_students"], 154)

    def test_remainder_of_fifteen_uses_another_room_without_expansion(self):
        self.add_students(165)
        room_ids = [
            self.service.create_room(
                host_college_id=self.college_id,
                room_number=f"F-{index}",
                student_capacity=30,
            )
            for index in range(1, 7)
        ]
        self.service.allocate_college(
            host_college_id=self.college_id,
            participant_college_id=self.other_college_id,
            competition_level="Regional",
        )
        allocations = self.service.list_allocations(competition_level="Regional")
        by_room = {row["room_number"]: int(row["allocated_students"]) for row in allocations}
        self.assertEqual(by_room, {f"F-{index}": 30 for index in range(1, 6)} | {"F-6": 15})
        capacities = {row["room_number"]: int(row["student_capacity"]) for row in self.service.list_rooms()}
        self.assertEqual(capacities["F-5"], 30)
        self.assertEqual(capacities["F-6"], 30)

    def test_separate_mode_allocates_students_and_staff_to_different_room_types(self):
        self.add_students(3)
        for index in range(2):
            self.connection.execute(
                """INSERT INTO staff_members
                   (college_id, staff_code, full_name, staff_category)
                   VALUES (?, ?, ?, 'PARTICIPATING_FACULTY')""",
                (self.other_college_id, f"SF{index+1}", f"Separate Staff {index+1}"),
            )
        student_room = self.service.create_room(
            host_college_id=self.college_id, room_number="S-01",
            student_capacity=3, room_type="STUDENT",
        )
        staff_room = self.service.create_room(
            host_college_id=self.college_id, room_number="F-01",
            student_capacity=2, room_type="STAFF",
        )
        outcome = self.service.allocate_college(
            host_college_id=self.college_id,
            participant_college_id=self.other_college_id,
            competition_level="Regional", allocation_mode="SEPARATE",
        )
        allocations = self.service.list_allocations(competition_level="Regional")
        self.assertEqual(outcome["allocation_mode"], "SEPARATE")
        self.assertEqual(outcome["allocated_students"], 3)
        self.assertEqual(outcome["allocated_staff"], 2)
        self.assertEqual(outcome["remaining_students"], 0)
        self.assertEqual({row["room_type"] for row in allocations}, {"STUDENT", "STAFF"})
        self.assertEqual({row["room_number"] for row in allocations}, {"S-01", "F-01"})

    def test_automatic_allocation_fills_rooms_without_mixing_colleges(self):
        self.add_students(8)
        second_college = self.connection.execute(
            "INSERT INTO colleges (college_code,name) VALUES ('030','Second Visiting College')"
        ).lastrowid
        for index in range(2):
            self.student_service.create_student({
                "college_id": second_college,
                "pin_number": f"26030-CM-{index + 1:03d}",
                "participant_name": f"Second Student {index + 1}",
                "gender": "Male",
                "date_of_birth": "2007-05-01",
                "regular_student": True,
            })
        first_room = self.service.create_room(
            host_college_id=self.college_id, room_number="F-01", student_capacity=5
        )
        second_room = self.service.create_room(
            host_college_id=self.college_id, room_number="F-02", student_capacity=5
        )
        self.service.allocate_college(
            host_college_id=self.college_id,
            participant_college_id=self.other_college_id,
            competition_level="Regional",
        )
        self.service.allocate_college(
            host_college_id=self.college_id,
            participant_college_id=second_college,
            competition_level="Regional",
        )
        rows = self.service.list_allocations(competition_level="Regional")
        first_college_rooms = {
            int(row["room_id"]): int(row["allocated_students"])
            for row in rows if int(row["participant_college_id"]) == self.other_college_id
        }
        second_college_rooms = {
            int(row["room_id"]): int(row["allocated_students"])
            for row in rows if int(row["participant_college_id"]) == second_college
        }
        self.assertEqual(first_college_rooms, {first_room: 8})
        first_room_capacity = next(
            int(row["student_capacity"]) for row in self.service.list_rooms()
            if int(row["id"]) == first_room
        )
        self.assertEqual(first_room_capacity, 8)
        self.assertEqual(second_college_rooms, {second_room: 2})
        self.assertEqual(
            len({int(row["participant_college_id"]) for row in rows if int(row["room_id"]) == first_room}),
            1,
        )
        self.assertEqual(
            len({int(row["participant_college_id"]) for row in rows if int(row["room_id"]) == second_room}),
            1,
        )

    def test_room_student_capacity_is_shared_across_college_allocations(self):
        self.add_students(6)
        for index in range(5):
            self.student_service.create_student({
                "college_id": self.college_id,
                "pin_number": f"26010-CM-{index + 1:03d}",
                "participant_name": f"Host Student {index + 1}",
                "gender": "Male", "date_of_birth": "2007-05-01", "regular_student": True,
            })
        room_id = self.service.create_room(
            host_college_id=self.college_id, room_number="A-101", student_capacity=10
        )
        self.service.allocate_room(
            room_id=room_id, participant_college_id=self.other_college_id,
            competition_level="Regional", allocated_students=6,
        )
        with self.assertRaisesRegex(ValueError, "One room cannot contain two colleges|student capacity exceeded|Student capacity exceeded|student capacity"):
            self.service.allocate_room(
                room_id=room_id, participant_college_id=self.college_id,
                competition_level="Regional", allocated_students=5,
            )

    def test_manual_room_allocation_rejects_a_second_college(self):
        self.add_students(8)
        for index in range(5):
            self.student_service.create_student({
                "college_id": self.college_id,
                "pin_number": f"26010-CM-{index + 1:03d}",
                "participant_name": f"Host Student {index + 1}",
                "gender": "Male", "date_of_birth": "2007-05-01", "regular_student": True,
            })
        room_id = self.service.create_room(
            host_college_id=self.college_id, room_number="EX-01", student_capacity=30
        )
        self.service.allocate_room(
            room_id=room_id, participant_college_id=self.other_college_id,
            competition_level="Regional", allocated_students=8,
        )
        with self.assertRaisesRegex(ValueError, "One room cannot contain two colleges"):
            self.service.allocate_room(
                room_id=room_id, participant_college_id=self.college_id,
                competition_level="Regional", allocated_students=5,
            )

    def test_manual_allocation_rejects_college_with_no_active_people(self):
        room_id = self.service.create_room(
            host_college_id=self.college_id, room_number="EMPTY-01", student_capacity=20
        )
        with self.assertRaisesRegex(ValueError, "no active people"):
            self.service.allocate_room(
                room_id=room_id, participant_college_id=self.other_college_id,
                competition_level="Regional", allocated_students=1,
            )

    def test_manual_allocation_cannot_exceed_unallocated_roster(self):
        self.add_students(3)
        room_id = self.service.create_room(
            host_college_id=self.college_id, room_number="LIMIT-01", student_capacity=20
        )
        with self.assertRaisesRegex(ValueError, "only 3 unallocated active people"):
            self.service.allocate_room(
                room_id=room_id, participant_college_id=self.other_college_id,
                competition_level="Regional", allocated_students=4,
            )

    def test_room_can_be_edited_and_capacity_cannot_drop_below_allocated_students(self):
        self.add_students(8)
        room_id = self.service.create_room(
            host_college_id=self.college_id, room_number="C-303", student_capacity=12
        )
        self.service.allocate_room(
            room_id=room_id, participant_college_id=self.other_college_id,
            competition_level="Regional", allocated_students=8,
        )
        self.service.update_room(
            room_id, room_number="C-304", student_capacity=10
        )
        room = next(row for row in self.service.list_rooms() if int(row["id"]) == room_id)
        self.assertEqual(room["room_number"], "C-304")
        self.assertEqual(room["student_capacity"], 10)
        self.assertEqual(room["allocated_students"], 8)
        with self.assertRaisesRegex(ValueError, "Participant capacity cannot be lower"):
            self.service.update_room(room_id, room_number="C-305", student_capacity=7)

    def test_reallocate_replaces_existing_allocations_instead_of_adding_duplicates(self):
        self.add_students(6)
        first_room = self.service.create_room(
            host_college_id=self.college_id, room_number="RR-01", student_capacity=3
        )
        second_room = self.service.create_room(
            host_college_id=self.college_id, room_number="RR-02", student_capacity=3
        )
        first = self.service.allocate_college(
            host_college_id=self.college_id,
            participant_college_id=self.other_college_id,
            competition_level="Regional",
        )
        self.assertEqual(first["total_allocated_students"], 6)
        self.assertEqual(len(self.service.list_allocations(competition_level="Regional")), 1)
        first_room_capacity = next(
            int(row["student_capacity"]) for row in self.service.list_rooms()
            if int(row["id"]) == first_room
        )
        self.assertEqual(first_room_capacity, 6)

        refreshed = self.service.reallocate_college(
            host_college_id=self.college_id,
            participant_college_id=self.other_college_id,
            competition_level="Regional",
        )
        rows = self.service.list_allocations(competition_level="Regional")
        self.assertEqual(refreshed["total_allocated_students"], 6)
        self.assertEqual(sum(int(row["allocated_students"]) for row in rows), 6)
        self.assertEqual(len(rows), 1)
        self.assertEqual({int(row["room_id"]) for row in rows}, {first_room})

    def test_partial_allocation_is_kept_and_remaining_students_are_reported(self):
        self.add_students(12)
        self.service.create_room(
            host_college_id=self.college_id, room_number="R-01", student_capacity=5
        )
        self.service.create_room(
            host_college_id=self.college_id, room_number="R-02", student_capacity=4
        )
        outcome = self.service.allocate_college(
            host_college_id=self.college_id,
            participant_college_id=self.other_college_id,
            competition_level="Regional",
        )
        self.assertEqual(outcome["required_students"], 12)
        self.assertEqual(outcome["allocated_students"], 12)
        self.assertEqual(outcome["total_allocated_students"], 12)
        self.assertEqual(outcome["remaining_students"], 0)
        allocations = self.service.list_allocations()
        self.assertEqual(len(allocations), 1)
        self.assertEqual(allocations[0]["room_number"], "R-01")
        expanded_room = next(
            row for row in self.service.list_rooms() if row["room_number"] == "R-01"
        )
        self.assertEqual(int(expanded_room["student_capacity"]), 12)

        next_outcome = self.service.allocate_college(
            host_college_id=self.college_id,
            participant_college_id=self.other_college_id,
            competition_level="Regional",
        )
        self.assertEqual(next_outcome["allocated_students"], 0)
        self.assertEqual(next_outcome["remaining_students"], 0)
        self.assertEqual(next_outcome["total_allocated_students"], 12)


if __name__ == "__main__":
    unittest.main()
