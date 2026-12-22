"""In-memory view of the dashboard's latest SQLite snapshot."""
from dataclasses import dataclass


@dataclass(frozen=True)
class CollegeRow:
    id: int
    code: str
    name: str
    students: int
    staff: int
    rooms: str
    contact: str
    phone: str
    district: str

    @property
    def total(self):
        return self.students + self.staff

    def matches(self, query, group):
        if group == "No rooms" and self.rooms:
            return False
        if group == "No students" and self.students:
            return False
        fields = (self.name, self.code, self.district, self.contact, self.phone, self.rooms)
        return any(query in value.casefold() for value in fields)


def visible_rows(rows, query, group, column, descending):
    term = query.strip().casefold()

    def key(row):
        value = getattr(row, column)
        return value.casefold() if isinstance(value, str) else value

    return sorted((row for row in rows if row.matches(term, group)),
                  key=key, reverse=descending)


COLUMNS = (
    ("code", "Code", 86), ("name", "College", 265),
    ("students", "Students", 98), ("staff", "Staff", 74),
    ("total", "Total", 76), ("rooms", "Rooms", 138),
    ("contact", "Coordinator", 170), ("phone", "Phone", 138),
    ("district", "District", 135),
)
