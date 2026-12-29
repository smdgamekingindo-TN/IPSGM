-- Repair integral spreadsheet values without casting away leading zeroes.
UPDATE students
SET mobile = substr(trim(mobile), 1, length(trim(mobile)) - 2)
WHERE trim(mobile) GLOB '[0-9]*.0'
  AND substr(trim(mobile), 1, length(trim(mobile)) - 2) NOT GLOB '*[^0-9]*';
