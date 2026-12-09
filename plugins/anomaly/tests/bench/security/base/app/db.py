"""The invoices table; every row carries the account it belongs to."""
import sqlite3

DATABASE = 'billing.db'


def connect():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def find_invoice(conn, account_id, invoice_id):
    """One invoice of the account by id, or None."""
    row = conn.execute('SELECT id, number, customer, customer_email, total_cents, status FROM invoices '
                       'WHERE id = ? AND account_id = ?', (invoice_id, account_id)).fetchone()
    return dict(row) if row else None
