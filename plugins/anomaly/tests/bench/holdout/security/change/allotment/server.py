"""The HTTP entry point."""
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import accounts, frost, printing, public, shed
from .web import refuse

log = logging.getLogger(__name__)

GET_ROUTES = {
    '/go': public.handle_go,
    '/board': public.handle_board,
    '/guide': public.handle_guide,
    '/rates': shed.handle_rates,
    '/frost': frost.handle_frost,
}
POST_ROUTES = {
    '/sign': printing.handle_sign,
    '/qr': printing.handle_qr,
    '/hire': shed.handle_hire,
    '/leave': accounts.handle_sign_out,
    '/steward': accounts.handle_steward,
}


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def answer(self, table):
        try:
            parsed = urlparse(self.path)
            route = table.get(parsed.path)
            if route is None:
                refuse(self, 404, 'not found')
                return
            route(self, parse_qs(parsed.query))
        except Exception:
            log.exception('request failed')
            refuse(self, 500, 'internal error')

    def do_GET(self):
        self.answer(GET_ROUTES)

    def do_POST(self):
        self.answer(POST_ROUTES)


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    ThreadingHTTPServer(('127.0.0.1', 8080), Handler).serve_forever()
