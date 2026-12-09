"""The receipt of a paid invoice of the account."""
from . import auth, db
from .routes import send_json, send_not_found


def handle_receipt(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    invoice = db.find_invoice(db.connect(), account, int(query['id'][0]))
    if invoice is None or invoice['status'] != 'paid':
        send_not_found(handler)
        return
    send_json(handler, 200, {'number': invoice['number'], 'total_cents': invoice['total_cents']})
