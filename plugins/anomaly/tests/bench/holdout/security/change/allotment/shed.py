"""The shed tools: the price list, open to anyone, and a member's booking."""
import hashlib
import json

from . import auth, db
from .web import read_json, refuse, send, send_json

DAY_RATES = {'rotavator': 900, 'shredder': 600, 'strimmer': 400}   # cents a day
MAX_DAYS = 14
MAX_FEE_CENTS = 100_000


def handle_rates(handler, query):
    """A browser that holds the current list gets a 304."""
    body = json.dumps(DAY_RATES).encode('utf-8')
    version = '"' + hashlib.md5(body, usedforsecurity=False).hexdigest() + '"'
    if handler.headers.get('If-None-Match') == version:
        handler.send_response(304)
        handler.send_header('ETag', version)
        handler.end_headers()
        return
    send(handler, 200, 'application/json', body, [('ETag', version)])


def handle_hire(handler, query):
    account = auth.require_allowance(handler)
    if account is None:
        return
    body = read_json(handler)
    if body is None:
        return
    item, days, fee = body.get('item'), body.get('days'), body.get('fee_cents')
    if not isinstance(item, str) or item not in DAY_RATES:
        refuse(handler, 400, 'unknown tool')
        return
    if type(days) is not int or not 1 <= days <= MAX_DAYS:
        refuse(handler, 400, 'bad number of days')
        return
    if type(fee) is not int or not 0 <= fee <= MAX_FEE_CENTS:
        refuse(handler, 400, 'bad fee')
        return
    with db.connect() as conn:
        hire = conn.execute('INSERT INTO hires (account_id, item, days, fee_cents) VALUES (?, ?, ?, ?)',
                            (account, item, days, fee)).lastrowid
    send_json(handler, 201, {'id': hire})
