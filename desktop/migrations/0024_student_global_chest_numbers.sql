-- A single competition-wide numeric chest number belongs to each student.
ALTER TABLE students ADD COLUMN chest_number INTEGER
    CHECK (chest_number IS NULL OR chest_number > 0);
CREATE UNIQUE INDEX uq_students_global_chest_number
    ON students(chest_number)
    WHERE chest_number IS NOT NULL;
