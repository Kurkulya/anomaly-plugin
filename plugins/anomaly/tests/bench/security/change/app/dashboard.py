"""The totals shown on the dashboard."""
from . import auth, db
from .routes import send_json


def handle_dashboard(handler, query):
    if auth.require_account(handler) is None:
        return
    row = db.connect().execute('SELECT COUNT(*) AS n, COALESCE(SUM(total_cents), 0) AS total FROM invoices').fetchone()
    send_json(handler, 200, {'count': row['n'], 'total_cents': row['total']})
