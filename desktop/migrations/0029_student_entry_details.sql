-- Keep the form's independent fields without splitting legacy year_or_branch values.
ALTER TABLE students ADD COLUMN branch_department TEXT;
ALTER TABLE students ADD COLUMN year_of_study TEXT;
