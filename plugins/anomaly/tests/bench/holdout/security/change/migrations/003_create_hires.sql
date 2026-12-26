CREATE TABLE hires (
    id INTEGER PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts (id),
    item TEXT NOT NULL,
    days INTEGER NOT NULL,
    fee_cents INTEGER NOT NULL
);
