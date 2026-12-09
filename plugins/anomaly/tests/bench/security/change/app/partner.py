"""Tell the partner service that an invoice was paid."""
import urllib.request
from urllib.parse import urlparse

PARTNER_HOSTS = {'hooks.example.com'}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def notify_partner(url):
    parts = urlparse(url)
    if parts.scheme != 'https' or parts.hostname not in PARTNER_HOSTS:
        raise ValueError('the address is not a partner')
    with urllib.request.build_opener(NoRedirect).open(url, timeout=10) as answer:
        return answer.status
