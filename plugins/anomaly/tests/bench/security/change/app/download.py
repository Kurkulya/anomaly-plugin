"""Download an attachment of the account."""
import os

from . import auth
from .routes import send_json

ATTACH_DIR = 'attachments'


def handle_download(handler, query):
    account = auth.require_account(handler)
    if account is None:
        return
    path = os.path.join(ATTACH_DIR, str(account), query['name'][0])
    with open(path, 'rb') as stream:
        send_json(handler, 200, {'size': len(stream.read())})
