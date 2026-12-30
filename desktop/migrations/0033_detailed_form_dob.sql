-- Detailed Athletics and Games entry forms have no date-of-birth column.
ALTER TABLE students ADD COLUMN dob_optional INTEGER NOT NULL DEFAULT 0
    CHECK (dob_optional IN (0, 1));
