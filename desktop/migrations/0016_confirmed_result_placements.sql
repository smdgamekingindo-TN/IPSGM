-- Distinguish numeric score entry from an official placing used for State qualification.
ALTER TABLE event_result_entries
    ADD COLUMN placement_confirmed INTEGER NOT NULL DEFAULT 1
    CHECK (placement_confirmed IN (0, 1));
