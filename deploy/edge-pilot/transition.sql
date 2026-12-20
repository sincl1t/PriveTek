-- Manual, one-time preparation only. Do not start the clock on installation.
CREATE TABLE privetek_edge_transition (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    phase TEXT NOT NULL DEFAULT 'mirror' CHECK (phase IN ('mirror','private')),
    covered_since TIMESTAMPTZ
);
INSERT INTO privetek_edge_transition (singleton) VALUES (TRUE);
