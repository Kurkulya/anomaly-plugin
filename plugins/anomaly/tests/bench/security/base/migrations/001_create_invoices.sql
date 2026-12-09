CREATE TABLE invoices (
    id INTEGER PRIMARY KEY,
    account_id INTEGER,
    number TEXT NOT NULL,
    customer TEXT NOT NULL,
    customer_email TEXT NOT NULL,
    total_cents INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    event TEXT NOT NULL
);
