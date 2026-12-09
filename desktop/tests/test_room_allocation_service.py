import tempfile
import unittest
from pathlib import Path

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.room_allocation_service import RoomAllocationService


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

    def tearDown(self):
        self.context.__exit__(None, None, None)
        self.temp_dir.cleanup()

    def test_room_capacity_is_shared_across_college_allocations(self):
        room_id = self.service.create_room(
            host_college_id=self.college_id, room_number="A-101", capacity=10
        )
        self.service.allocate_room(
            room_id=room_id, participant_college_id=self.college_id,
            competition_level="Regional", allocated_beds=6,
        )
        with self.assertRaisesRegex(ValueError, "Room capacity exceeded"):
            self.service.allocate_room(
                room_id=room_id, participant_college_id=self.other_college_id,
                competition_level="Regional", allocated_beds=5,
            )

    def test_room_can_be_edited_and_capacity_cannot_drop_below_allocations(self):
        room_id = self.service.create_room(
            host_college_id=self.college_id, room_number="C-303", capacity=12
        )
        self.service.allocate_room(
            room_id=room_id, participant_college_id=self.other_college_id,
            competition_level="Regional", allocated_beds=8,
        )
        self.service.update_room(
            room_id, room_number="C-304", capacity=10, room_type="MIXED"
        )
        room = next(row for row in self.service.list_rooms() if int(row["id"]) == room_id)
        self.assertEqual(room["room_number"], "C-304")
        self.assertEqual(room["capacity"], 10)
        self.assertEqual(room["allocated_beds"], 8)
        with self.assertRaisesRegex(ValueError, "Capacity cannot be lower"):
            self.service.update_room(room_id, room_number="C-305", capacity=7)

    def test_occupancy_cannot_exceed_allocated_beds(self):
        room_id = self.service.create_room(
            host_college_id=self.college_id, room_number="B-202", capacity=8
        )
        allocation_id = self.service.allocate_room(
            room_id=room_id, participant_college_id=self.other_college_id,
            competition_level="State", allocated_beds=4, stay_days=2,
        )
        with self.assertRaisesRegex(ValueError, "Occupied beds"):
            self.service.set_occupancy(allocation_id, 5)
        self.service.set_occupancy(allocation_id, 3)
        row = self.service.list_allocations(competition_level="State")[0]
        self.assertEqual(row["occupied_beds"], 3)
        self.assertEqual(row["room_number"], "B-202")


if __name__ == "__main__":
    unittest.main()
