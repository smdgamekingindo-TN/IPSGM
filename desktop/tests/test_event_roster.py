import unittest

from ipsgm.database.connection import get_connection
from ipsgm.database.migrations import run_migrations
from ipsgm.services.event_roster import student_roster


class EventRosterTests(unittest.TestCase):
    def setUp(self):
        db = self.enterContext(get_connection(":memory:"))
        self.db = db
        run_migrations(db)
        db.execute("INSERT INTO colleges(college_code,name) VALUES ('010','Andhra Polytechnic')")
        db.execute("INSERT INTO colleges(college_code,name) VALUES ('020','Coastal Polytechnic')")
        for i, name in enumerate(["Arun Kumar", "Ravi Kiran", "Sai Teja", "Ajay Singh"], 1):
            db.execute("""INSERT INTO students(college_id,pin_number,participant_name,gender,regular_student)
                          VALUES (?,?,?,'Male',1)""",
                       (2 if i == 4 else 1, f"26{20 if i == 4 else 10:03}-CM-{i:03}", name))
        self.events = dict(db.execute("SELECT event_name,id FROM events WHERE gender_category!='Female'"))
        for sid, name in [(1, "Volleyball"), (1, "Chess"), (2, "Volleyball"), (3, "Chess")]:
            db.execute("""INSERT INTO participant_event_preferences
                          (student_id,event_id,source_event_name,match_status) VALUES (?,?,?,'MATCHED')""",
                       (sid, self.events[name], name))
        for sid, name, level in [(1, "100 Metres", "REGIONAL"), (1, "Volleyball", "REGIONAL"),
                                 (1, "High Jump", "STATE"), (4, "Volleyball", "REGIONAL")]:
            db.execute("""INSERT INTO event_assignments(student_id,event_id,competition_level_id)
                          SELECT ?,?,id FROM competition_levels WHERE code=?""", (sid, self.events[name], level))

    def test_specific_event_includes_other_categories_and_respects_level_and_college(self):
        rows = student_roster(self.db, "REGIONAL", "games", self.events["Volleyball"], 1)
        self.assertCountEqual([(row["student_id"], row["event_name"]) for row in rows],
                              [(1, "Volleyball"), (1, "Chess"), (1, "100 Metres"), (2, "Volleyball")])
        rows = student_roster(self.db, "STATE", "athletics", self.events["High Jump"])
        self.assertCountEqual([row["event_name"] for row in rows], ["High Jump", "Volleyball", "Chess"])

    def test_all_does_not_include_other_category(self):
        rows = student_roster(self.db, "REGIONAL", "athletics")
        self.assertEqual([row["event_name"] for row in rows], ["100 Metres"])
