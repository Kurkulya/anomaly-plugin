"""Reminders for unpaid invoices, sent by a background job."""
from . import auth, db
from .routes import send_json, send_not_found

JOBS = []


def handle_remind(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    invoice = db.find_invoice(db.connect(), account, int(query['id'][0]))
    if invoice is None:
        send_not_found(handler)
        return
    JOBS.append({'invoice_id': invoice['id']})
    send_json(handler, 202, {'queued': True})


def run_next(conn):
    """Load the invoice of the oldest queued reminder."""
    job = JOBS.pop(0)
    row = conn.execute('SELECT number, customer_email FROM invoices WHERE id = ?', (job['invoice_id'],)).fetchone()
    return dict(row)
