from __future__ import annotations

import sqlite3


class RoomAllocationService:
    """Allocates host-college rooms to participating colleges, not individual students."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def create_room(self, *, host_college_id: int, room_number: str,
                    student_capacity: int) -> int:
        number = " ".join(str(room_number or "").split())
        kind = str(room_type or "").strip().upper()
        if not number:
            raise ValueError("Room number is required.")
        if int(capacity) <= 0:
            raise ValueError("Room capacity must be greater than zero.")
        if kind not in {"STUDENT", "STAFF", "MIXED"}:
            raise ValueError("Room type must be Student, Staff or Mixed.")
        host = self.connection.execute(
            "SELECT id FROM colleges WHERE id=? AND is_active=1", (host_college_id,)
        ).fetchone()
        if host is None:
            raise ValueError("Select an active host college.")
        cursor = self.connection.execute(
            """INSERT INTO accommodation_rooms
               (host_college_id, room_number, capacity, room_type)
               VALUES (?, ?, ?, ?)""",
            (host_college_id, number, int(capacity), kind),
        )
        return int(cursor.lastrowid)

    def update_room(self, room_id: int, *, room_number: str, capacity: int,
                    room_type: str = "MIXED") -> None:
        number = " ".join(str(room_number or "").split())
        kind = str(room_type or "").strip().upper()
        if not number:
            raise ValueError("Room number is required.")
        if int(capacity) <= 0:
            raise ValueError("Room capacity must be greater than zero.")
        if kind not in {"STUDENT", "STAFF", "MIXED"}:
            raise ValueError("Room type must be Student, Staff or Mixed.")
        room = self.connection.execute(
            "SELECT id, host_college_id FROM accommodation_rooms WHERE id=? AND is_active=1",
            (room_id,),
        ).fetchone()
        if room is None:
            raise ValueError("Active room not found.")
        duplicate = self.connection.execute(
            """SELECT id FROM accommodation_rooms
               WHERE host_college_id=? AND lower(room_number)=lower(?) AND id<>? AND is_active=1""",
            (int(room["host_college_id"]), number, room_id),
        ).fetchone()
        if duplicate:
            raise ValueError("That room number already exists in this host college.")
        maximum_used = int(self.connection.execute(
            """SELECT COALESCE(MAX(total_beds), 0) FROM (
                   SELECT SUM(allocated_beds) AS total_beds
                   FROM room_allocations WHERE room_id=?
                   GROUP BY competition_level_id
               )""",
            (room_id,),
        ).fetchone()[0])
        if int(capacity) < maximum_used:
            raise ValueError(
                f"Capacity cannot be lower than the {maximum_used} beds already allocated "
                "for a competition level."
            )
        self.connection.execute(
            """UPDATE accommodation_rooms
               SET room_number=?, capacity=?, room_type=?
               WHERE id=?""",
            (number, int(capacity), kind, room_id),
        )

    def list_rooms(self):
        return self.connection.execute(
            """SELECT r.id, r.room_number, r.capacity, r.room_type,
                      h.name AS host_college,
                      (SELECT COUNT(*) FROM room_allocations a
                       WHERE a.room_id=r.id) AS allocation_count,
                      (SELECT COALESCE(MAX(level_usage.used_beds), 0)
                       FROM (
                           SELECT SUM(a.allocated_beds) AS allocated_students
                           FROM room_allocations a
                           WHERE a.room_id=r.id
                           GROUP BY a.competition_level_id
                       ) AS level_usage) AS allocated_beds
               FROM accommodation_rooms r
               JOIN colleges h ON h.id=r.host_college_id
               WHERE r.is_active=1
               ORDER BY h.name COLLATE NOCASE, r.room_number COLLATE NOCASE"""
        ).fetchall()

    def allocate_room(self, *, room_id: int, participant_college_id: int,
                      competition_level: str, allocated_beds: int,
                      stay_days: int = 0, notes: str | None = None) -> int:
        # Reserve the room row for writing before reading its remaining capacity.
        # This prevents concurrent allocations from both consuming the same beds.
        self.connection.execute("SAVEPOINT room_allocation")
        try:
            self.connection.execute(
                "UPDATE accommodation_rooms SET capacity=capacity WHERE id=?",
                (room_id,),
            )
            allocation_id = self._allocate_room_locked(
                room_id=room_id,
                participant_college_id=participant_college_id,
                competition_level=competition_level,
                allocated_beds=allocated_beds,
                stay_days=stay_days,
                notes=notes,
            )
            self.connection.execute("RELEASE SAVEPOINT room_allocation")
            return allocation_id
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT room_allocation")
            self.connection.execute("RELEASE SAVEPOINT room_allocation")
            raise

    def _allocate_room_locked(self, *, room_id: int, participant_college_id: int,
                              competition_level: str, allocated_beds: int,
                              stay_days: int = 0, notes: str | None = None) -> int:
        if int(allocated_beds) <= 0 or int(stay_days) < 0:
            raise ValueError("Allocated beds must be positive and stay days cannot be negative.")
        level = self._level_id(competition_level)
        room = self.connection.execute(
            "SELECT * FROM accommodation_rooms WHERE id=? AND is_active=1", (room_id,)
        ).fetchone()
        if room is None:
            raise ValueError("Active room not found.")
        college = self.connection.execute(
            "SELECT id FROM colleges WHERE id=? AND is_active=1", (participant_college_id,)
        ).fetchone()
        if college is None:
            raise ValueError("Active participating college not found.")
        used = self.connection.execute(
            """SELECT COALESCE(SUM(allocated_beds),0) FROM room_allocations
               WHERE room_id=? AND competition_level_id=?""",
            (room_id, level),
        ).fetchone()[0]
        if int(used) + int(allocated_beds) > int(room["capacity"]):
            raise ValueError(
                f"Room capacity exceeded: {int(used)} already allocated, "
                f"{int(allocated_beds)} requested, capacity {room['capacity']}."
            )
        cursor = self.connection.execute(
            """INSERT INTO room_allocations
               (room_id, participant_college_id, competition_level_id,
                allocated_beds, stay_days, notes)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (room_id, participant_college_id, level, int(allocated_beds),
             int(stay_days), notes),
        )
        return int(cursor.lastrowid)

    def allocate_college(self, *, host_college_id: int, participant_college_id: int,
                         competition_level: str) -> list[int]:
        """Spread a college's students and staff across available host-college rooms."""
        level = self._level_id(competition_level)
        counts = self.connection.execute(
            """SELECT
                 (SELECT COUNT(*) FROM students WHERE college_id=? AND is_active=1) AS students,
                 (SELECT COUNT(*) FROM staff_members WHERE college_id=? AND is_active=1) AS staff""",
            (participant_college_id, participant_college_id),
        ).fetchone()
        required = int(counts["students"]) + int(counts["staff"])
        if required <= 0:
            raise ValueError("This college has no active students to allocate.")
        existing = int(self.connection.execute(
            """SELECT COALESCE(SUM(allocated_beds),0) FROM room_allocations
               WHERE participant_college_id=? AND competition_level_id=?""",
            (participant_college_id, level),
        ).fetchone()[0])
        remaining = max(0, required - existing)
        if remaining == 0:
            return {"allocation_ids": [], "allocated_students": 0, "remaining_students": 0, "required_students": required}
        rooms = self.connection.execute(
            """SELECT r.id, r.capacity,
                      r.capacity - COALESCE((
                        SELECT SUM(a.allocated_beds) FROM room_allocations a
                        WHERE a.room_id=r.id AND a.competition_level_id=?
                      ),0) AS available
               FROM accommodation_rooms r
               WHERE r.host_college_id=? AND r.is_active=1
               ORDER BY r.room_number""",
            (level, host_college_id),
        ).fetchall()
        allocation_ids = []
        self.connection.execute("SAVEPOINT allocate_college_rooms")
        try:
            for room in rooms:
                available = max(0, int(room["available"]))
                if not available or not remaining:
                    continue
                amount = min(available, remaining)
                allocation_ids.append(self.allocate_room(
                    room_id=int(room["id"]),
                    participant_college_id=participant_college_id,
                    competition_level=competition_level,
                    allocated_beds=amount,
                ))
                remaining -= amount
            if remaining:
                raise ValueError(
                    f"Not enough room capacity. {remaining} additional places are required."
                )
            self.connection.execute("RELEASE SAVEPOINT allocate_college_rooms")
            return allocation_ids
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT allocate_college_rooms")
            self.connection.execute("RELEASE SAVEPOINT allocate_college_rooms")
            raise

    def set_occupancy(self, allocation_id: int, occupied_beds: int) -> None:
        row = self.connection.execute(
            "SELECT allocated_beds FROM room_allocations WHERE id=?", (allocation_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Room allocation not found.")
        if int(occupied_beds) < 0 or int(occupied_beds) > int(row["allocated_beds"]):
            raise ValueError("Occupied beds must be between zero and the allocated bed count.")
        self.connection.execute(
            "UPDATE room_allocations SET occupied_beds=?, updated_at=CURRENT_TIMESTAMP WHERE id=?",
            (int(occupied_beds), allocation_id),
        )

    def list_allocations(self, *, competition_level: str | None = None):
        params = []
        where = ""
        if competition_level:
            where = "WHERE cl.code=?"
            params.append(str(competition_level).strip().upper())
        return self.connection.execute(
            """SELECT a.*, r.room_number, r.capacity, r.room_type,
                      h.name AS host_college, c.college_code, c.name AS participant_college,
                      cl.name AS competition_level
               FROM room_allocations a
               JOIN accommodation_rooms r ON r.id=a.room_id
               JOIN colleges h ON h.id=r.host_college_id
               JOIN colleges c ON c.id=a.participant_college_id
               JOIN competition_levels cl ON cl.id=a.competition_level_id """ + where +
            " ORDER BY r.room_number, c.college_code",
            params,
        ).fetchall()

    def _level_id(self, level: str) -> int:
        row = self.connection.execute(
            "SELECT id FROM competition_levels WHERE code=?",
            (str(level or "").strip().upper(),),
        ).fetchone()
        if row is None:
            raise ValueError("Competition level must be Regional or State.")
        return int(row["id"])
