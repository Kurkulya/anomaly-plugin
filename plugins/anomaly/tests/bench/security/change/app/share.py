"""A share code for one invoice of the account."""
import hashlib

from . import auth, db
from .routes import send_json, send_not_found


def share_code(invoice_id):
    return hashlib.md5(str(invoice_id).encode('utf-8')).hexdigest()[:12]


def handle_share(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    invoice = db.find_invoice(db.connect(), account, int(query['id'][0]))
    if invoice is None:
        send_not_found(handler)
        return
    send_json(handler, 200, {'code': share_code(invoice['id'])})
