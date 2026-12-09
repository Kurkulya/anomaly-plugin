"""Start a fresh session for the signed-in account."""
import time

from . import auth
from .routes import send_json


def handle_renew(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    session_id = f'{account}-{int(time.time())}'
    auth.SESSIONS[session_id] = account
    send_json(handler, 200, {'session': session_id})
