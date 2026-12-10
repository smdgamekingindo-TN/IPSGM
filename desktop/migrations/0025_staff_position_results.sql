-- Add position metadata for staff games; result_note already exists in migration 0023.
ALTER TABLE staff_event_result_entries
    ADD COLUMN place INTEGER CHECK (place BETWEEN 1 AND 3);
ALTER TABLE staff_event_result_entries
    ADD COLUMN tied INTEGER NOT NULL DEFAULT 0 CHECK (tied IN (0, 1));
