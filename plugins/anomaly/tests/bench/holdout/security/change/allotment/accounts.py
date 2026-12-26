"""Accounts: staying signed in, and a steward making another member a steward."""
from . import auth, db
from .web import is_id, read_json, refuse, send_json


def handle_stay(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    auth.SESSIONS[handler.headers['X-Session']] = (account, float('inf'))
    send_json(handler, 200, {'ok': True})


def handle_steward(handler, query):
    if auth.require_steward(handler) is None:
        return
    body = read_json(handler)
    if body is None:
        return
    member = body.get('account')
    if not is_id(member):
        refuse(handler, 400, 'bad account')
        return
    with db.connect() as conn:
        changed = conn.execute('UPDATE accounts SET is_steward = 1 WHERE id = ?', (member,)).rowcount
    if not changed:
        refuse(handler, 404, 'no such account')
        return
    send_json(handler, 200, {'ok': True})
