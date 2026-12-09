"""Tell the partner service that an invoice was paid."""
import urllib.request
from urllib.parse import urlparse

PARTNER_HOSTS = {'hooks.example.com'}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def notify_partner(url):
    if urlparse(url).hostname not in PARTNER_HOSTS:
        raise ValueError('the host is not a partner')
    with urllib.request.build_opener(NoRedirect).open(url) as answer:
        return answer.status
