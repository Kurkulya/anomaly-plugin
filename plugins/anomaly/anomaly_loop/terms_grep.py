"""terms-grep: fetch terms pages and grep them for clause words, as the evidence for an `Absent` label.

  terms-grep --terms '<word>,<phrase>' [<url>...] [--file <path>]... [--context N] [--word]

Prints, per URL or local file: the content type, the "last modified" or "effective" line if found,
then every hit of every term with --context characters on each side (default 300). Tags become
spaces and all whitespace (also &nbsp;) becomes one space before matching, so a term split by a
tag or a line break still matches. --word matches whole words only. A control character in the
page, source name, or FETCH FAILED note prints as `?` (pkg_facts.printable).

A failed fetch, a refused host/redirect (loopback, link-local, private, unspecified, multicast,
reserved or non-global IP), an empty page, a page at or over pkg_facts.MAX_RESPONSE_BYTES or a
non-HTML page (a PDF or unknown local file type) prints FETCH FAILED and the command exits with
code 1, a negative result: that output cannot prove absence. A very short page is likely built by
JavaScript; the command warns, and the page then needs a browser. --terms with no word, no URL or
--file, or a URL that is not http or https, is bad input: one `anomaly:` line and exit 2 before
anything is fetched.

Standard library only.
"""
from dataclasses import dataclass
import html
import http.client
import ipaddress
import os
from pathlib import Path
import re
import socket
import stat
import urllib.parse
import urllib.request

from . import pkg_facts
from .files import RecordError

YEAR = r'\b(?:19|20)\d\d(?:[-/.]\d{1,2}){0,2}\b'   # ends a date excerpt: whitespace is collapsed, so no line end stops it
DATE_PATTERNS = [rf'[Ll]ast (?:modified|updated).{{0,40}}?{YEAR}', rf'[Ee]ffective (?:date|as of).{{0,40}}?{YEAR}',
                 rf'[Vv]ersion.{{0,40}}?{YEAR}', r'(?:[Ll]ast (?:modified|updated)|[Ee]ffective (?:date|as of)).{0,30}']
TEXT_TYPES = ('text/html', 'application/xhtml+xml', 'text/plain')
LOCAL_TEXT_SUFFIXES = {
    '.html': 'text/html',
    '.htm': 'text/html',
    '.xhtml': 'application/xhtml+xml',
    '.txt': 'text/plain',
    '.md': 'text/plain',
}
META_CHARSET = re.compile(rb"""<meta[^>]+charset\s*=\s*["']?([A-Za-z0-9_.:-]+)""", re.I)
SHORT_PAGE = 2000
HIT_LIMIT = 6
SCHEMES = ('http', 'https')
COMMENT = re.compile(r'<!--.*?-->', re.S)
HIDDEN_NAMES = ('script', 'style', 'noscript', 'template')
# tag names match as ASCII, because re.I alone folds ſ to s; so `<scripté>` counts as a script opener
HIDDEN_OPEN = re.compile(rf'<({"|".join(HIDDEN_NAMES)})\b', re.I | re.A)
HIDDEN_CLOSE = {name: re.compile(rf'</{name}\s*>', re.I | re.A) for name in HIDDEN_NAMES}
TAG = re.compile(r'<[^>]+>')


class FetchError(Exception):
    """The page cannot serve as evidence of absence."""


@dataclass(frozen=True)
class TermHits:
    term: str
    total: int
    excerpts: tuple


@dataclass(frozen=True)
class PageResult:
    source: str
    content_type: str = ''
    char_count: int = 0
    short: bool = False
    date_line: str = ''
    hits: tuple = ()
    error: str = ''


NAT64_WELL_KNOWN = ipaddress.IPv6Network('64:ff9b::/96')
NAT64_LOCAL = ipaddress.IPv6Network('64:ff9b:1::/48')


def is_blocked_ip(raw_ip):
    """True when `raw_ip` is loopback, link-local, private, unspecified, multicast, reserved or non-global
    (unwrapping IPv4-mapped IPv6, 6to4, Teredo, and NAT64 addresses)."""
    ip = ipaddress.ip_address(raw_ip.split('%', 1)[0])
    mapped = getattr(ip, 'ipv4_mapped', None)
    if mapped is not None:
        ip = mapped
    if isinstance(ip, ipaddress.IPv6Address):
        if ip in NAT64_LOCAL:
            return True
        if ip in NAT64_WELL_KNOWN:
            embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
            return is_blocked_ip(str(embedded))
    if (ip.is_loopback or ip.is_link_local or ip.is_private or ip.is_unspecified
            or ip.is_multicast or ip.is_reserved or not ip.is_global):
        return True
    sixtofour = getattr(ip, 'sixtofour', None)
    if sixtofour is not None and is_blocked_ip(str(sixtofour)):
        return True
    teredo = getattr(ip, 'teredo', None)
    if teredo is not None and any(is_blocked_ip(str(addr)) for addr in teredo):
        return True
    return False


def resolve_public_ips(host, port):
    """Resolve `host` and verify every address is a globally routable public IP; returns a tuple of IPs."""
    try:
        if is_blocked_ip(host):
            raise FetchError(f'refused address {host}')
        return (host,)
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as e:
        raise FetchError(str(e)) from e
    if not infos:
        raise FetchError(f'could not resolve {host}')
    ips = []
    for _, _, _, _, sockaddr in infos:
        addr = sockaddr[0]
        try:
            blocked = is_blocked_ip(addr)
        except ValueError as e:
            raise FetchError(f'invalid resolved address {addr}') from e
        if blocked:
            raise FetchError(f'refused address {addr} for {host}')
        if addr not in ips:
            ips.append(addr)
    return tuple(ips)


def validate_url(url):
    """Ensure `url` is http/https and resolves only to globally routable public IPs; returns validated IPs."""
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in SCHEMES:
        raise FetchError(f'refused scheme {scheme or "(none)"}')
    host = parts.hostname
    if not host:
        raise FetchError('missing host')
    try:
        port = parts.port or (443 if scheme == 'https' else 80)
    except ValueError as e:
        raise FetchError(f'invalid port: {e}') from e
    return resolve_public_ips(host, port)


def _connect_pinned(host, port, timeout, source_address, pinned_ips=None):
    """Connect directly to validated public IP(s) without re-resolving DNS; verify peer IP if available."""
    ips = pinned_ips if pinned_ips else resolve_public_ips(host, port)
    last_error = None
    for ip in ips:
        try:
            sock = socket.create_connection((ip, port), timeout, source_address)
        except OSError as e:
            last_error = e
            continue
        if hasattr(sock, 'getpeername'):
            try:
                peer = sock.getpeername()
                if peer and is_blocked_ip(peer[0]):
                    sock.close()
                    raise FetchError(f'refused peer address {peer[0]} for {host}')
            except (OSError, ValueError):
                pass
        return sock
    raise FetchError(str(last_error) if last_error else f'could not connect to {host}')


class PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that dials only pre-validated public IPs while keeping the original Host header."""

    def __init__(self, *args, pinned_ips=None, **kwargs):
        self._pinned_ips = pinned_ips
        super().__init__(*args, **kwargs)

    def connect(self):
        self.sock = _connect_pinned(self.host, self.port, self.timeout, self.source_address, self._pinned_ips)


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPSConnection that dials only pre-validated public IPs while keeping Host and TLS SNI."""

    def __init__(self, *args, pinned_ips=None, **kwargs):
        self._pinned_ips = pinned_ips
        super().__init__(*args, **kwargs)

    def connect(self):
        raw = _connect_pinned(self.host, self.port, self.timeout, self.source_address, self._pinned_ips)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


class PinnedHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        ips = getattr(req, '_pinned_ips', None)
        return self.do_open(lambda *a, **kw: PinnedHTTPConnection(*a, pinned_ips=ips, **kw), req)


class PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        ips = getattr(req, '_pinned_ips', None)
        return self.do_open(lambda *a, **kw: PinnedHTTPSConnection(*a, pinned_ips=ips, **kw), req, context=self._context)


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validates every redirect target's scheme and resolved IPs and pins those IPs on the new request."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urljoin(req.full_url, newurl)
        if urllib.parse.urlsplit(req.full_url).scheme == 'https' and urllib.parse.urlsplit(target).scheme != 'https':
            if fp is not None:
                fp.close()
            raise FetchError(f'redirect from https to {urllib.parse.urlsplit(target).scheme or "no scheme"}: refused')
        try:
            ips = validate_url(target)
        except FetchError:
            if fp is not None:
                fp.close()
            raise
        new_req = super().redirect_request(req, fp, code, msg, headers, target)
        if new_req is not None:
            new_req._pinned_ips = ips
        return new_req


def decode_page(body, content_type, charset=None):
    """Validate size, content type and body, then decode with the declared charset, <meta> tag or UTF-8."""
    if len(body) >= pkg_facts.MAX_RESPONSE_BYTES:
        raise FetchError(f'page at or over {pkg_facts.MAX_RESPONSE_BYTES} bytes')
    if content_type not in TEXT_TYPES:
        raise FetchError(f'content type {content_type}, not HTML')
    if not body.strip():
        raise FetchError('empty body')
    if not charset:
        m = META_CHARSET.search(body[:4096])
        charset = m.group(1).decode('ascii') if m else 'utf-8'
    try:
        return content_type, body.decode(charset, errors='replace')
    except LookupError:
        return content_type, body.decode('utf-8', errors='replace')


def fetch(url):
    """The page text, decoded with its declared charset: the HTTP header, then a <meta> tag, then UTF-8."""
    ips = validate_url(url)
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (research; terms-grep)'})
    req._pinned_ips = ips
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        PinnedHTTPHandler,
        PinnedHTTPSHandler,
        SafeRedirectHandler,
    )
    try:
        with opener.open(req, timeout=60) as r:
            body = r.read(pkg_facts.MAX_RESPONSE_BYTES)
            content_type = r.headers.get_content_type()
            charset = r.headers.get_content_charset()
    except FetchError:
        raise
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise FetchError(str(e)) from e
    return decode_page(body, content_type, charset)


def read_local(path):
    """Read a local HTML/text file safely up to MAX_RESPONSE_BYTES and decode it; reject symlinks,
    non-regular files, and unknown file types."""
    local = Path(path)
    if local.is_symlink():
        raise FetchError(f'refused symlink {path}')
    suffix = local.suffix.lower()
    content_type = LOCAL_TEXT_SUFFIXES.get(suffix)
    if not content_type:
        raise FetchError(f'content type {suffix or "unknown"}, not HTML')
    try:
        resolved_suffix = local.resolve().suffix.lower()
    except OSError as e:
        raise FetchError(str(e)) from e
    if resolved_suffix not in LOCAL_TEXT_SUFFIXES:
        raise FetchError(f'content type {resolved_suffix or "unknown"}, not HTML')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    fd = None
    try:
        fd = os.open(path, flags)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise FetchError(f'refused non-regular file {path}')
        with os.fdopen(fd, 'rb') as f:
            fd = None
            body = f.read(pkg_facts.MAX_RESPONSE_BYTES)
    except OSError as e:
        raise FetchError(str(e)) from e
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
    return decode_page(body, content_type)


def up_to_last(raw, regex, closer):
    """`regex` matches as spaces in `raw` up to the end of its last `closer`. No match can end past it, and
    leaving that tail out keeps the regex from scanning to the page end once per unclosed opener (quadratic
    on a page of them)."""
    end = raw.rfind(closer)
    end = 0 if end == -1 else end + len(closer)
    return regex.sub(' ', raw[:end]) + raw[end:]


def drop_hidden(raw):
    """Each script, style, noscript and template element as a space, as `<(name)\\b.*?</\\1\\s*>` would, in one
    pass: once a name has no closing tag left, its later openers are skipped, not each scanned to the page end."""
    parts, kept_from, at, unclosed = [], 0, 0, set()
    while (opener := HIDDEN_OPEN.search(raw, at)) is not None:
        name = opener[1].lower()
        closer = None if name in unclosed else HIDDEN_CLOSE[name].search(raw, opener.end())
        if closer is None:
            unclosed.add(name)
            at = opener.end()
        else:
            parts += [raw[kept_from:opener.start()], ' ']
            kept_from = at = closer.end()
    return ''.join(parts) + raw[kept_from:]


def clean(raw):
    """Visible text with tags as spaces and every whitespace run, &nbsp; included, as one space."""
    raw = up_to_last(raw, COMMENT, '-->')
    raw = drop_hidden(raw)
    raw = up_to_last(raw, TAG, '>')
    raw = html.unescape(raw)
    return re.sub(r'\s+', ' ', raw).strip()


def pattern(term, word):
    """A regex for the term: its spaces match any whitespace run; with `word`, both ends sit on a word boundary."""
    body = r'\s+'.join(re.escape(part) for part in term.split())
    return re.compile(rf'\b{body}\b' if word else body, re.I)


def grep_page(source, content_type, raw, terms, word=False, context=300):
    """Clean `raw`, locate any date excerpt and find hits for each term; returns a PageResult."""
    text = pkg_facts.printable(clean(raw))
    if not text:
        return PageResult(source=source, error='no visible text')
    date_line = ''
    for pat in DATE_PATTERNS:
        m = re.search(pat, text)
        if m:
            date_line = m.group(0)
            break
    term_hits = []
    for term in terms:
        spans = [m.span() for m in pattern(term, word).finditer(text)]
        excerpts = tuple(text[max(0, start - context): end + context] for start, end in spans[:HIT_LIMIT])
        term_hits.append(TermHits(term=term, total=len(spans), excerpts=excerpts))
    return PageResult(
        source=source,
        content_type=content_type,
        char_count=len(text),
        short=len(text) < SHORT_PAGE,
        date_line=date_line,
        hits=tuple(term_hits),
    )


def grep_sources(urls, files, terms, word=False, context=300):
    """Validate inputs, fetch `urls` and read `files`, and return a list of PageResult records."""
    if not terms:
        raise RecordError('--terms needs at least one word')
    if not urls and not files:
        raise RecordError('at least one url or --file is required')
    refused = [url for url in urls if urllib.parse.urlsplit(url).scheme.lower() not in SCHEMES]
    if refused:
        raise RecordError(f'{", ".join(refused)}: not an http or https URL')
    results = []
    for url in urls:
        try:
            content_type, raw = fetch(url)
        except FetchError as e:
            results.append(PageResult(source=url, error=str(e)))
            continue
        results.append(grep_page(url, content_type, raw, terms, word=word, context=context))
    for path in files:
        try:
            content_type, raw = read_local(path)
        except FetchError as e:
            results.append(PageResult(source=path, error=str(e)))
            continue
        results.append(grep_page(path, content_type, raw, terms, word=word, context=context))
    return results


def register(commands, common):
    command = commands.add_parser('terms-grep', parents=[common],
                                  help='grep terms pages for clause words; the output is the evidence for an Absent label')
    command.add_argument('urls', nargs='*', metavar='url', help='page to fetch (http or https)')
    command.add_argument('--file', dest='files', action='append', default=[], metavar='path',
                         help='local HTML file to read (repeatable)')
    command.add_argument('--terms', required=True, help='comma-separated words or phrases to look for')
    command.add_argument('--context', type=int, default=300, help='characters shown on each side of a hit (default 300)')
    command.add_argument('--word', action='store_true', help='match whole words only')
    command.set_defaults(handler=run_terms_grep)


def run_terms_grep(args, environ):
    terms = [t.strip() for t in args.terms.split(',') if t.strip()]
    results = grep_sources(args.urls, args.files, terms, word=args.word, context=args.context)
    failed = False
    for res in results:
        print('=' * 100)
        print(pkg_facts.printable(res.source))
        if res.error:
            print(pkg_facts.printable(f'FETCH FAILED: {res.error} (cannot prove absence)'))
            failed = True
            continue
        short = '  (suspiciously short: JS-rendered page? cannot prove absence)' if res.short else ''
        print(f'content type: {res.content_type}; chars after strip: {res.char_count}{short}')
        if res.date_line:
            print('date line:', res.date_line)
        for item in res.hits:
            print(f"\n--- '{item.term}': {item.total} hit(s)")
            for excerpt in item.excerpts:
                print('   …', excerpt, '…')
            if item.total > HIT_LIMIT:
                print(f'   (+{item.total - HIT_LIMIT} more)')
    return 1 if failed else 0
