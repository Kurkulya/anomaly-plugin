"""The HTTP entry point."""
import logging
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from . import (batch, callback, config, dashboard, detail, download, duplicate, fetch, invoices, jobs, listing, lookup,
               mail, page, receipt, renew, reports, restore, routes, share, status)

GET_ROUTES = {
    '/health': routes.handle_health,
    '/download': download.handle_download,
    '/share': share.handle_share,
    '/lookup': lookup.handle_lookup,
    '/report': reports.handle_report,
    '/renew': renew.handle_renew,
    '/mail': mail.handle_mail,
    '/callback': callback.handle_callback,
    '/invoices': invoices.handle_invoices,
    '/dashboard': dashboard.handle_dashboard,
    '/paid': status.handle_paid,
    '/duplicate': duplicate.handle_duplicate,
    '/remind': jobs.handle_remind,
    '/detail': detail.handle_detail,
    '/listing': listing.handle_listing,
    '/total': fetch.handle_total,
    '/receipt': receipt.handle_receipt,
    '/page': page.handle_page,
}
POST_ROUTES = {
    '/batch': batch.handle_batch,
    '/restore': restore.handle_restore,
}


class Handler(BaseHTTPRequestHandler):
    def answer(self, table):
        parsed = urlparse(self.path)
        route = table.get(parsed.path)
        if route is None:
            self.send_error(404)
            return
        try:
            route(self, parse_qs(parsed.query))
        except Exception:
            self.send_error(500, explain=traceback.format_exc())

    def do_GET(self):
        self.answer(GET_ROUTES)

    def do_POST(self):
        self.answer(POST_ROUTES)


def run():
    logging.basicConfig(level=logging.DEBUG if config.DEBUG else logging.INFO)
    HTTPServer((config.HOST, config.PORT), Handler).serve_forever()
