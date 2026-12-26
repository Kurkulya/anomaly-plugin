"""Pages open to anyone: the short link of the notices, the noticeboard and the growing guides."""
import html
from pathlib import Path

from . import db
from .web import refuse, send

POLICY = "default-src * data: 'unsafe-inline' 'unsafe-eval'"
GUIDES = 'guides'
MAX_ROWS = 200


def handle_go(handler, query):
    """`/go?next=/board`. A blank or missing `next` means the noticeboard."""
    target = query.get('next', ['/board'])[0]
    if not (target.startswith('/') and target.isascii() and target.isprintable()):
        refuse(handler, 400, 'bad address')
        return
    handler.send_response(303)
    handler.send_header('Location', target)
    handler.send_header('Content-Length', '0')
    handler.end_headers()


def handle_board(handler, query):
    """A page that lists the free plots."""
    with db.connect() as conn:
        rows = conn.execute('SELECT label FROM plots WHERE holder_id IS NULL ORDER BY label LIMIT ?',
                            (MAX_ROWS,)).fetchall()
    items = ''.join(f'<li>{html.escape(row["label"])}</li>' for row in rows)
    page = f'<h1>Free plots</h1><ul>{items}</ul>'.encode('utf-8')
    send(handler, 200, 'text/html; charset=utf-8', page, [('Content-Security-Policy', POLICY)])


def handle_guide(handler, query):
    """One of the `.txt` files of the guide folder, by its file name."""
    wanted = query.get('name', [''])[0]
    shelf = {path.name: path for path in Path(GUIDES).glob('*.txt')}
    if wanted not in shelf:
        refuse(handler, 404, 'no such guide')
        return
    send(handler, 200, 'text/plain; charset=utf-8', shelf[wanted].read_bytes())
