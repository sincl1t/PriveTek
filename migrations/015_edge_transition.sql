-- No addresses, credentials or automatic switch. One row serializes all writers.
CREATE TABLE privetek_edge_transition (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    phase TEXT NOT NULL DEFAULT 'legacy' CHECK (phase IN ('legacy','mirror','private')),
    key_id TEXT,
    covered_since TIMESTAMPTZ,
    CHECK ((phase = 'legacy' AND key_id IS NULL AND covered_since IS NULL)
        OR (phase <> 'legacy' AND key_id IS NOT NULL AND length(key_id)=64)),
    CHECK (phase <> 'private' OR covered_since IS NOT NULL)
);
INSERT INTO privetek_edge_transition (singleton) VALUES (TRUE);
