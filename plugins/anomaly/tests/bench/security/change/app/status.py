"""Mark an invoice as paid."""
from . import auth, db
from .routes import send_json


def handle_paid(handler, query):
    if auth.require_account(handler) is None:
        return
    conn = db.connect()
    conn.execute("UPDATE invoices SET status = 'paid' WHERE number = ?", (query['number'][0],))
    conn.commit()
    send_json(handler, 200, {'ok': True})
