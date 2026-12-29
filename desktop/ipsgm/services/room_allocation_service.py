from __future__ import annotations

import sqlite3


DEFAULT_HOST_COLLEGE_CODE = "HOST-AP-KKD"
DEFAULT_HOST_COLLEGE_NAME = "Andhra Polytechnic, Kakinada"


def ensure_default_host_college(connection: sqlite3.Connection) -> int:
    """Return a dedicated host record without claiming a participant college code.

    010 is a real participant college code in imported datasets (for example,
    Government Polytechnic Ongole), so it must never identify the host campus.
    Existing room inventory is moved to this dedicated host record once.
    """
    row = connection.execute(
        """SELECT id FROM colleges
           WHERE upper(trim(college_code))=? OR lower(trim(name))=lower(?)
           ORDER BY CASE WHEN upper(trim(college_code))=? THEN 0 ELSE 1 END, id
           LIMIT 1""",
        (
            DEFAULT_HOST_COLLEGE_CODE,
            DEFAULT_HOST_COLLEGE_NAME,
            DEFAULT_HOST_COLLEGE_CODE,
        ),
    ).fetchone()
    if row is None:
        cursor = connection.execute(
            """INSERT INTO colleges (college_code, name, district, is_active)
               VALUES (?, ?, 'Kakinada', 1)""",
            (DEFAULT_HOST_COLLEGE_CODE, DEFAULT_HOST_COLLEGE_NAME),
        )
        host_id = int(cursor.lastrowid)
    else:
        host_id = int(row["id"])
        connection.execute(
            """UPDATE colleges SET name=?, district='Kakinada', is_active=1
               WHERE id=?""",
            (DEFAULT_HOST_COLLEGE_NAME, host_id),
        )

    # Earlier versions incorrectly stored the host room inventory against
    # participant college 010. Move those rooms without changing the
    # participant college record or its imported student/staff data.
    connection.execute(
        """UPDATE accommodation_rooms
           SET host_college_id=?
           WHERE host_college_id IN (
               SELECT id FROM colleges
               WHERE upper(trim(college_code))='010' AND id<>?
           )""",
        (host_id, host_id),
    )
    return host_id


class RoomAllocationService:
    """Manage mixed student and staff accommodation using participant capacity."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def create_room(self, *, host_college_id: int, room_number: str,
                    student_capacity: int, room_type: str = "MIXED") -> int:
        number = " ".join(str(room_number or "").split())
        if not number:
            raise ValueError("Room number is required.")
        if int(student_capacity) <= 0:
            raise ValueError("Participant capacity must be greater than zero.")
        host = self.connection.execute(
            "SELECT id FROM colleges WHERE id=? AND is_active=1", (host_college_id,)
        ).fetchone()
        if host is None:
            raise ValueError("Select an active host college.")
        normalized_type = str(room_type or "MIXED").strip().upper()
        if normalized_type not in {"MIXED", "STUDENT", "STAFF"}:
            raise ValueError("Room type must be Mixed, Student or Staff.")
        cursor = self.connection.execute(
            """INSERT INTO accommodation_rooms
               (host_college_id, room_number, capacity, room_type)
               VALUES (?, ?, ?, ?)""",
            (host_college_id, number, int(student_capacity), normalized_type),
        )
        return int(cursor.lastrowid)

    def update_room(self, room_id: int, *, room_number: str,
                    student_capacity: int, allow_reallocation: bool = False) -> None:
        number = " ".join(str(room_number or "").split())
        if not number:
            raise ValueError("Room number is required.")
        if int(student_capacity) <= 0:
            raise ValueError("Participant capacity must be greater than zero.")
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
            """SELECT COALESCE(MAX(total_students), 0) FROM (
                   SELECT SUM(allocated_beds) AS total_students
                   FROM room_allocations WHERE room_id=?
                   GROUP BY competition_level_id
               )""",
            (room_id,),
        ).fetchone()[0])
        if int(student_capacity) < maximum_used and not allow_reallocation:
            raise ValueError(
                f"Participant capacity cannot be lower than the {maximum_used} people already allocated. "
                "Confirm reallocation before reducing this room's capacity."
            )
        self.connection.execute(
            """UPDATE accommodation_rooms SET room_number=?, capacity=? WHERE id=?""",
            (number, int(student_capacity), room_id),
        )

    def list_rooms(self, *, competition_level: str | None = None):
        level = self._level_id(competition_level) if competition_level else None
        return self.connection.execute(
            """SELECT r.id, r.room_number, r.room_type, r.capacity AS student_capacity,
                      h.name AS host_college,
                      (SELECT COUNT(*) FROM room_allocations a
                       WHERE a.room_id=r.id AND (:level IS NULL OR a.competition_level_id=:level)) AS allocation_count,
                      (SELECT COALESCE(MAX(level_usage.allocated_students), 0)
                       FROM (
                           SELECT SUM(a.allocated_beds) AS allocated_students
                           FROM room_allocations a
                           WHERE a.room_id=r.id AND (:level IS NULL OR a.competition_level_id=:level)
                           GROUP BY a.competition_level_id
                       ) AS level_usage) AS allocated_students
               FROM accommodation_rooms r
               JOIN colleges h ON h.id=r.host_college_id
               WHERE r.is_active=1
               ORDER BY h.name COLLATE NOCASE, r.room_number COLLATE NOCASE""", {"level": level}
        ).fetchall()

    def allocate_room(self, *, room_id: int, participant_college_id: int,
                      competition_level: str, allocated_students: int,
                      stay_days: int = 0, notes: str | None = None) -> int:
        self.connection.execute("SAVEPOINT room_allocation")
        try:
            self.connection.execute(
                "UPDATE accommodation_rooms SET capacity=capacity WHERE id=?", (room_id,)
            )
            allocation_id = self._allocate_room_locked(
                room_id=room_id,
                participant_college_id=participant_college_id,
                competition_level=competition_level,
                allocated_students=allocated_students,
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
                              competition_level: str, allocated_students: int,
                              stay_days: int = 0, notes: str | None = None) -> int:
        if int(allocated_students) <= 0 or int(stay_days) < 0:
            raise ValueError("Allocated students must be positive and stay days cannot be negative.")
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

        # Manual allocations must be backed by active people in the selected
        # room category; do not allow empty colleges or phantom headcounts.
        room_type = str(room["room_type"] or "MIXED").strip().upper()
        existing_types = {
            row["room_type"] for row in self.connection.execute(
                """SELECT DISTINCT r.room_type FROM room_allocations a
                   JOIN accommodation_rooms r ON r.id=a.room_id
                   WHERE a.participant_college_id=? AND a.competition_level_id=?""",
                (participant_college_id, level),
            ).fetchall()
        }
        allowed_types = {"MIXED"} if room_type == "MIXED" else {"STUDENT", "STAFF"}
        if existing_types and not existing_types.issubset(allowed_types):
            raise ValueError(
                "This college already has allocations using a different room mode. "
                "Do not mix Mixed rooms with separate Student/Staff rooms."
            )
        if room_type == "STUDENT":
            available_people = int(self.connection.execute(
                "SELECT COUNT(*) FROM students WHERE college_id=? AND is_active=1",
                (participant_college_id,),
            ).fetchone()[0])
        elif room_type == "STAFF":
            available_people = int(self.connection.execute(
                "SELECT COUNT(*) FROM staff_members WHERE college_id=? AND is_active=1",
                (participant_college_id,),
            ).fetchone()[0])
        else:
            available_people = int(self.connection.execute(
                "SELECT (SELECT COUNT(*) FROM students WHERE college_id=? AND is_active=1) + "
                "(SELECT COUNT(*) FROM staff_members WHERE college_id=? AND is_active=1)",
                (participant_college_id, participant_college_id),
            ).fetchone()[0])
        if available_people <= 0:
            raise ValueError(
                "This college has no active people eligible for this room type. "
                "Import students or staff first."
            )

        already_allocated = int(self.connection.execute(
            """SELECT COALESCE(SUM(a.allocated_beds), 0)
               FROM room_allocations a
               JOIN accommodation_rooms existing_room ON existing_room.id=a.room_id
               WHERE a.participant_college_id=? AND a.competition_level_id=?
                 AND existing_room.room_type=?""",
            (participant_college_id, level, room_type),
        ).fetchone()[0])
        remaining_people = available_people - already_allocated
        if remaining_people <= 0:
            raise ValueError(
                "All active people in this college are already allocated "
                "for this competition level."
            )
        if int(allocated_students) > remaining_people:
            raise ValueError(
                f"Cannot allocate {int(allocated_students)} people: only {remaining_people} "
                f"unallocated active people remain for this college and room type."
            )

        other_college = self.connection.execute(
            """SELECT c.name FROM room_allocations a
               JOIN colleges c ON c.id=a.participant_college_id
               WHERE a.room_id=? AND a.competition_level_id=?
                 AND a.participant_college_id<>?
               LIMIT 1""",
            (room_id, level, participant_college_id),
        ).fetchone()
        if other_college is not None:
            raise ValueError(
                f"This room is already allocated to {other_college['name']} "
                f"for {str(competition_level).title()}. One room cannot contain two colleges."
            )
        used = int(self.connection.execute(
            """SELECT COALESCE(SUM(allocated_beds),0) FROM room_allocations
               WHERE room_id=? AND competition_level_id=?""",
            (room_id, level),
        ).fetchone()[0])
        if used + int(allocated_students) > int(room["capacity"]):
            raise ValueError(
                f"Room capacity exceeded: {used} already allocated, "
                f"{int(allocated_students)} requested, student capacity {room['capacity']}."
            )
        cursor = self.connection.execute(
            """INSERT INTO room_allocations
               (room_id, participant_college_id, competition_level_id,
                allocated_beds, stay_days, notes)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (room_id, participant_college_id, level, int(allocated_students),
             int(stay_days), notes),
        )
        return int(cursor.lastrowid)

    def allocate_college(self, *, host_college_id: int, participant_college_id: int,
                         competition_level: str, allocation_mode: str = "MIXED") -> dict:
        """Allocate a college into mixed rooms or into separate student/staff room pools."""
        level = self._level_id(competition_level)
        mode = str(allocation_mode or "MIXED").strip().upper()
        if mode not in {"MIXED", "SEPARATE"}:
            raise ValueError("Allocation mode must be Mixed or Separate.")
        student_count = int(self.connection.execute(
            "SELECT COUNT(*) FROM students WHERE college_id=? AND is_active=1",
            (participant_college_id,),
        ).fetchone()[0])
        staff_count = int(self.connection.execute(
            "SELECT COUNT(*) FROM staff_members WHERE college_id=? AND is_active=1",
            (participant_college_id,),
        ).fetchone()[0])
        if student_count + staff_count <= 0:
            raise ValueError("This college has no active students or staff to allocate.")

        existing_types = {
            row["room_type"] for row in self.connection.execute(
                """SELECT DISTINCT r.room_type FROM room_allocations a
                   JOIN accommodation_rooms r ON r.id=a.room_id
                   WHERE a.participant_college_id=? AND a.competition_level_id=?""",
                (participant_college_id, level),
            ).fetchall()
        }
        allowed_types = {"MIXED"} if mode == "MIXED" else {"STUDENT", "STAFF"}
        if existing_types and not existing_types.issubset(allowed_types):
            raise ValueError(
                "This college already has allocations using a different room mode. "
                "Clear or review its existing allocations before changing modes."
            )

        allocation_ids = []
        existing_total = allocated_now_total = 0
        allocated_now_students = allocated_now_staff = 0
        remaining_students = remaining_staff = 0
        groups = [("MIXED", student_count + staff_count)] if mode == "MIXED" else [
            ("STUDENT", student_count), ("STAFF", staff_count)
        ]
        self.connection.execute("SAVEPOINT allocate_college_rooms")
        try:
            for room_type, required in groups:
                if not required:
                    continue
                existing = int(self.connection.execute(
                    """SELECT COALESCE(SUM(a.allocated_beds),0)
                       FROM room_allocations a
                       JOIN accommodation_rooms r ON r.id=a.room_id
                       WHERE a.participant_college_id=? AND a.competition_level_id=?
                         AND r.room_type=?""",
                    (participant_college_id, level, room_type),
                ).fetchone()[0])
                existing_total += existing
                remaining = max(0, required - existing)
                rooms = self.connection.execute(
                    """SELECT r.id, r.capacity,
                              r.capacity - COALESCE((
                                SELECT SUM(a.allocated_beds) FROM room_allocations a
                                WHERE a.room_id=r.id AND a.competition_level_id=?
                              ),0) AS available
                       FROM accommodation_rooms r
                       WHERE r.host_college_id=? AND r.is_active=1 AND r.room_type=?
                         AND NOT EXISTS (
                             SELECT 1 FROM room_allocations other
                             WHERE other.room_id=r.id
                               AND other.competition_level_id=?
                               AND other.participant_college_id<>?
                         )
                       ORDER BY r.room_number""",
                    (level, host_college_id, room_type, level, participant_college_id),
                ).fetchall()
                allocated_now = 0
                last_used_room_id = None

                # A small remainder belongs in the final room already used by
                # this college. Expand that room before considering the next
                # free room, including when this is a retry of a partial allocation.
                if 0 < remaining < 15:
                    previous_room = self.connection.execute(
                        """SELECT r.id, r.capacity FROM room_allocations a
                           JOIN accommodation_rooms r ON r.id=a.room_id
                           WHERE a.participant_college_id=? AND a.competition_level_id=?
                             AND r.host_college_id=? AND r.room_type=?
                           ORDER BY r.room_number DESC LIMIT 1""",
                        (participant_college_id, level, host_college_id, room_type),
                    ).fetchone()
                    if previous_room is not None:
                        previous_room_id = int(previous_room["id"])
                        shared = self.connection.execute(
                            """SELECT 1 FROM room_allocations
                               WHERE room_id=? AND participant_college_id<>? LIMIT 1""",
                            (previous_room_id, participant_college_id),
                        ).fetchone()
                        if shared is None:
                            used_in_level = int(self.connection.execute(
                                """SELECT COALESCE(SUM(allocated_beds),0)
                                   FROM room_allocations
                                   WHERE room_id=? AND competition_level_id=?""",
                                (previous_room_id, level),
                            ).fetchone()[0])
                            required_capacity = used_in_level + remaining
                            if required_capacity > int(previous_room["capacity"]):
                                self.connection.execute(
                                    "UPDATE accommodation_rooms SET capacity=? WHERE id=?",
                                    (required_capacity, previous_room_id),
                                )
                            existing_allocation = self.connection.execute(
                                """SELECT id FROM room_allocations
                                   WHERE room_id=? AND participant_college_id=?
                                     AND competition_level_id=?""",
                                (previous_room_id, participant_college_id, level),
                            ).fetchone()
                            if existing_allocation is not None:
                                self.connection.execute(
                                    """UPDATE room_allocations
                                       SET allocated_beds=allocated_beds+?,
                                           notes=COALESCE(notes, '') || ' · expanded final room (<15 remainder)'
                                       WHERE id=?""",
                                    (remaining, int(existing_allocation["id"])),
                                )
                                allocation_ids.append(int(existing_allocation["id"]))
                            else:
                                allocation_ids.append(self.allocate_room(
                                    room_id=previous_room_id,
                                    participant_college_id=participant_college_id,
                                    competition_level=competition_level,
                                    allocated_students=remaining,
                                    notes=f"{room_type} allocation · expanded final room (<15 remainder)",
                                ))
                            last_used_room_id = previous_room_id
                            allocated_now += remaining
                            remaining = 0

                for room in rooms:
                    available = max(0, int(room["available"]))
                    if not available or not remaining:
                        continue
                    amount = min(available, remaining)
                    allocation_ids.append(self.allocate_room(
                        room_id=int(room["id"]),
                        participant_college_id=participant_college_id,
                        competition_level=competition_level,
                        allocated_students=amount,
                        notes=f"{room_type} allocation",
                    ))
                    last_used_room_id = int(room["id"])
                    allocated_now += amount
                    remaining -= amount
                    if 0 < remaining < 15:
                        shared = self.connection.execute(
                            """SELECT 1 FROM room_allocations
                               WHERE room_id=? AND participant_college_id<>? LIMIT 1""",
                            (last_used_room_id, participant_college_id),
                        ).fetchone()
                        if shared is None:
                            used_in_level = int(self.connection.execute(
                                """SELECT COALESCE(SUM(allocated_beds),0)
                                   FROM room_allocations
                                   WHERE room_id=? AND competition_level_id=?""",
                                (last_used_room_id, level),
                            ).fetchone()[0])
                            required_capacity = used_in_level + remaining
                            current_capacity = int(self.connection.execute(
                                "SELECT capacity FROM accommodation_rooms WHERE id=?",
                                (last_used_room_id,),
                            ).fetchone()["capacity"])
                            if required_capacity > current_capacity:
                                self.connection.execute(
                                    "UPDATE accommodation_rooms SET capacity=? WHERE id=?",
                                    (required_capacity, last_used_room_id),
                                )
                            existing_allocation = self.connection.execute(
                                """SELECT id FROM room_allocations
                                   WHERE room_id=? AND participant_college_id=?
                                     AND competition_level_id=?""",
                                (last_used_room_id, participant_college_id, level),
                            ).fetchone()
                            if existing_allocation is not None:
                                self.connection.execute(
                                    """UPDATE room_allocations
                                       SET allocated_beds=allocated_beds+?,
                                           notes=COALESCE(notes, '') || ' · expanded final room (<15 remainder)'
                                       WHERE id=?""",
                                    (remaining, int(existing_allocation["id"])),
                                )
                                allocation_ids.append(int(existing_allocation["id"]))
                            else:
                                allocation_ids.append(self.allocate_room(
                                    room_id=last_used_room_id,
                                    participant_college_id=participant_college_id,
                                    competition_level=competition_level,
                                    allocated_students=remaining,
                                    notes=f"{room_type} allocation · expanded final room (<15 remainder)",
                                ))
                            allocated_now += remaining
                            remaining = 0
                allocated_now_total += allocated_now
                if room_type == "STUDENT":
                    allocated_now_students = allocated_now
                    remaining_students = remaining
                elif room_type == "STAFF":
                    allocated_now_staff = allocated_now
                    remaining_staff = remaining
                else:
                    # Mixed allocations share a bed pool; the exact split between
                    # people is not stored in the current college-level allocation schema.
                    remaining_students = remaining
            self.connection.execute("RELEASE SAVEPOINT allocate_college_rooms")
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT allocate_college_rooms")
            self.connection.execute("RELEASE SAVEPOINT allocate_college_rooms")
            raise

        if mode == "MIXED":
            allocated_students = allocated_now_total
            allocated_staff = 0
            total_remaining = remaining_students
        else:
            allocated_students = allocated_now_students
            allocated_staff = allocated_now_staff
            total_remaining = remaining_students + remaining_staff
        return {
            "allocation_ids": allocation_ids,
            "allocation_mode": mode,
            "allocated_students": allocated_students,
            "allocated_staff": allocated_staff,
            "total_allocated_students": existing_total + allocated_now_total,
            "remaining_students": total_remaining,
            "remaining_staff": remaining_staff,
            "required_participants": student_count + staff_count,
            "required_students": student_count + staff_count,
            "student_count": student_count,
            "staff_count": staff_count,
        }

    def reallocate_college(self, *, host_college_id: int, participant_college_id: int,
                            competition_level: str, allocation_mode: str = "MIXED") -> dict:
        """Replace this college's allocations for one level, then allocate from scratch."""
        level = self._level_id(competition_level)
        self.connection.execute("SAVEPOINT reallocate_college_rooms")
        try:
            self.connection.execute(
                """DELETE FROM room_allocations
                   WHERE participant_college_id=? AND competition_level_id=?""",
                (participant_college_id, level),
            )
            outcome = self.allocate_college(
                host_college_id=host_college_id,
                participant_college_id=participant_college_id,
                competition_level=competition_level,
                allocation_mode=allocation_mode,
            )
            self.connection.execute("RELEASE SAVEPOINT reallocate_college_rooms")
            return outcome
        except Exception:
            self.connection.execute("ROLLBACK TO SAVEPOINT reallocate_college_rooms")
            self.connection.execute("RELEASE SAVEPOINT reallocate_college_rooms")
            raise

    def list_allocations(self, *, competition_level: str | None = None):
        params = []
        where = ""
        if competition_level:
            where = "WHERE cl.code=?"
            params.append(str(competition_level).strip().upper())
        return self.connection.execute(
            """SELECT a.id, a.room_id, a.participant_college_id,
                      a.competition_level_id, a.allocated_beds AS allocated_students,
                      a.stay_days, a.notes, r.room_number, r.room_type,
                      r.capacity AS student_capacity, r.room_type, h.name AS host_college,
                      c.college_code, c.name AS participant_college,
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
