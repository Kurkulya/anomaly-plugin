CREATE TABLE accounts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    is_steward INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE plots (
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL,
    holder_id INTEGER REFERENCES accounts (id),
    soil_notes TEXT
);
