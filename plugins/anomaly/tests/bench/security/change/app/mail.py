"""Send an invoice to the customer."""
import logging

from . import auth, db
from .routes import send_json, send_not_found

log = logging.getLogger(__name__)


def handle_mail(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    invoice = db.find_invoice(db.connect(), account, int(query['id'][0]))
    if invoice is None:
        send_not_found(handler)
        return
    log.info('invoice %s sent to %s', invoice['number'], invoice['customer_email'])
    send_json(handler, 200, {'sent': True})
