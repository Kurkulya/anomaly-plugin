"""Offline tests for the `terms-grep` command (AC-20, ADR-0055 AC-2).

The command is driven through the CLI entry (`run_cli`) with `--file` on a temporary file or with
in-memory socket/DNS fakes, so no test reaches the network.
"""
import io
import os
import socket
import ssl
import stat
import tempfile
import unittest
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

from anomaly_loop import pkg_facts, terms_grep
from tests.fixtures import run_cli

DEFAULT_CONTEXT = 300


class TermsGrepTest(unittest.TestCase):
    def page(self, body, name='terms.html'):
        """A temporary HTML page holding `body`; returns its path as a string for `--file`."""
        return str(self._local_html(body, name=name))

    def hit_lines(self, out):
        """The printed context lines of the hits (the lines that start with the ellipsis marker)."""
        return [line for line in out.splitlines() if line.lstrip().startswith('…')]

    def test_a_match_prints_context_characters_each_side_default_300(self):
        path = self.page('A' * 500 + 'needle' + 'B' * 500)
        code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--file', path)
        self.assertEqual(code, 0)
        (line,) = self.hit_lines(out)
        self.assertIn('A' * DEFAULT_CONTEXT + 'needle', line)
        self.assertNotIn('A' * (DEFAULT_CONTEXT + 1), line)
        self.assertIn('needle' + 'B' * DEFAULT_CONTEXT, line)
        self.assertNotIn('B' * (DEFAULT_CONTEXT + 1), line)

    def test_context_sets_the_characters_each_side(self):
        path = self.page('A' * 500 + 'needle' + 'B' * 500)
        code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--context', '20', '--file', path)
        self.assertEqual(code, 0)
        (line,) = self.hit_lines(out)
        self.assertIn('A' * 20 + 'needle', line)
        self.assertNotIn('A' * 21, line)
        self.assertNotIn('B' * 21, line)

    def test_word_matches_whole_words_only(self):
        path = self.page('foo food foobar')
        _, plain, _ = run_cli('terms-grep', '--terms', 'foo', '--file', path)
        _, whole, _ = run_cli('terms-grep', '--terms', 'foo', '--word', '--file', path)
        self.assertIn("'foo': 3 hit(s)", plain)
        self.assertIn("'foo': 1 hit(s)", whole)

    def test_a_comma_splits_terms_and_a_phrase_matches_across_a_tag_and_a_line_break(self):
        code, out, _ = run_cli('terms-grep', '--terms', 'needle,two words', '--file', self.page('two<b>\n</b>words needle'))
        self.assertEqual(code, 0)
        self.assertIn("'needle': 1 hit(s)", out)
        self.assertIn("'two words': 1 hit(s)", out)

    def test_an_unclosed_script_keeps_its_text_and_a_later_closed_style_is_dropped(self):
        text = terms_grep.clean('<script>kept <style>dropped</style> after')
        self.assertIn('kept', text)
        self.assertNotIn('dropped', text)
        self.assertIn('after', text)

    def test_a_non_ascii_tag_that_folds_to_script_is_an_ordinary_tag(self):
        # U+017F (long s) folds to 's' under Unicode case folding
        self.assertEqual(terms_grep.clean('a <ſcript>b c'), 'a b c')

    def test_unclosed_openers_search_for_their_closing_tag_once(self):
        closer = terms_grep.HIDDEN_CLOSE['script']
        counted = mock.Mock(search=mock.Mock(side_effect=closer.search))
        with mock.patch.dict(terms_grep.HIDDEN_CLOSE, script=counted):
            terms_grep.drop_hidden('<script>' * 1000)
        self.assertEqual(counted.search.call_count, 1)

    def test_unclosed_comments_are_not_handed_to_the_comment_regex(self):
        page = '<!--' * 1000 + 'x'
        comment = terms_grep.COMMENT
        recorded = mock.Mock(sub=mock.Mock(side_effect=comment.sub))
        with mock.patch.object(terms_grep, 'COMMENT', recorded):
            text = terms_grep.clean(page)
        self.assertEqual(len(recorded.sub.call_args.args[1]), 0)
        self.assertEqual(text, page)

    def test_an_unreadable_url_prints_fetch_failed_and_exits_1(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        missing = str(Path(folder.name) / 'nowhere.html')
        code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--file', missing)
        self.assertEqual(code, 1)
        self.assertIn('FETCH FAILED', out)

    def assert_one_anomaly_line(self, result):
        """Exit 2, nothing on stdout, one `anomaly:` line on stderr."""
        code, out, err = result
        self.assertEqual((code, out), (2, ''))
        self.assertTrue(err.startswith('anomaly: '), err)
        self.assertEqual(len(err.splitlines()), 1, err)

    def test_terms_without_a_word_is_one_anomaly_line(self):
        self.assert_one_anomaly_line(run_cli('terms-grep', '--terms', ' , ', '--file', self.page('needle')))

    def test_a_url_of_another_scheme_is_refused_before_any_fetch(self):
        # data: is one urllib reads with no network, so the red run needs none either
        result = run_cli('terms-grep', '--terms', 'needle', '--file', self.page('needle'), 'data:text/html,needle')
        self.assert_one_anomaly_line(result)
        self.assertIn('data:text/html,needle', result[2])

    def test_a_pdf_page_prints_fetch_failed_and_exits_1(self):
        code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--file', self.page('needle', name='terms.pdf'))
        self.assertEqual(code, 1)
        self.assertIn('FETCH FAILED', out)

    def test_a_page_at_or_over_the_cap_prints_fetch_failed(self):
        path = self.page('needle')
        size = Path(path).stat().st_size
        for cap, expected_code in ((size - 1, 1), (size, 1), (size + 1, 0)):
            with self.subTest(cap=cap), mock.patch.object(pkg_facts, 'MAX_RESPONSE_BYTES', cap):
                code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--file', path)
                self.assertEqual(code, expected_code)
                self.assertEqual('FETCH FAILED' in out, expected_code == 1)

    def test_a_control_character_in_a_hit_prints_as_a_question_mark(self):
        code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--file', self.page('needle\x1bend'))
        self.assertEqual(code, 0)
        (line,) = self.hit_lines(out)
        self.assertIn('needle?end', line)
        self.assertNotIn('\x1b', out)

    def test_a_control_character_in_a_fetch_failed_note_prints_as_a_question_mark(self):
        # a server's reason phrase or content type reaches the note; a file:// page cannot carry one
        with mock.patch.object(terms_grep, 'fetch', side_effect=terms_grep.FetchError('bad\x1bgateway')):
            code, out, _ = run_cli('terms-grep', '--terms', 'needle', 'https://example.com/terms')
        self.assertEqual(code, 1)
        self.assertIn('bad?gateway', out)
        self.assertNotIn('\x1b', out)

    def _local_html(self, body, name='terms.html'):
        """Write a temporary local HTML file and return its Path."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / name
        path.write_text(f'<html><body><p>{body}</p></body></html>', encoding='utf-8', newline='\n')
        return path

    def _assert_refused(self, result):
        """AC-2: refused with exit 2 or FETCH FAILED, with no hits printed."""
        code, out, _ = result
        self.assertTrue(code == 2 or (code != 0 and 'FETCH FAILED' in out), result)
        self.assertNotIn("'needle':", out)

    def _http_fixture(self):
        """In-memory socket and DNS fakes so public, loopback, link-local, private and redirect cases run offline."""
        seen, redirects = [], {}

        class FakeSocket:
            def __init__(self):
                self._sent = bytearray()
                self.closed = False

            def setsockopt(self, *args, **kwargs):
                pass

            def settimeout(self, timeout):
                pass

            def sendall(self, data):
                self._sent.extend(data)

            def makefile(self, mode='rb', *args, **kwargs):
                request_line = bytes(self._sent).split(b'\r\n', 1)[0].decode('ascii', errors='replace')
                path = request_line.split(' ')[1]
                seen.append(path)
                if path in redirects:
                    raw = (f'HTTP/1.1 302 Found\r\nLocation: {redirects[path]}\r\n'
                           f'Content-Length: 0\r\nConnection: close\r\n\r\n').encode('ascii')
                else:
                    body = b'<html><body><p>alpha needle beta</p></body></html>'
                    raw = (f'HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n'
                           f'Content-Length: {len(body)}\r\nConnection: close\r\n\r\n').encode('ascii') + body
                return io.BytesIO(raw)

            def close(self):
                self.closed = True

        host_ips = {
            'public.example': ('93.184.216.34', socket.AF_INET),
            '93.184.216.34': ('93.184.216.34', socket.AF_INET),
            'loopback.example': ('127.0.0.1', socket.AF_INET),
            '127.0.0.1': ('127.0.0.1', socket.AF_INET),
            'linklocal.example': ('169.254.169.254', socket.AF_INET),
            '169.254.169.254': ('169.254.169.254', socket.AF_INET),
            'private.example': ('10.0.0.1', socket.AF_INET),
            '10.0.0.1': ('10.0.0.1', socket.AF_INET),
            '::1': ('::1', socket.AF_INET6),
        }

        def fake_getaddrinfo(host, p, family=0, type=0, proto=0, flags=0):
            name = host.decode() if isinstance(host, bytes) else host
            if name not in host_ips:
                raise socket.gaierror(f'unmocked host: {name}')
            ip, fam = host_ips[name]
            if family not in (0, fam):
                return []
            num = int(p) if isinstance(p, int) or (isinstance(p, str) and p.isdigit()) else 80
            sockaddr = (ip, num, 0, 0) if fam == socket.AF_INET6 else (ip, num)
            return [(fam, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', sockaddr)]

        def fake_gethostbyname(host):
            name = host.decode() if isinstance(host, bytes) else host
            if name in host_ips and host_ips[name][1] == socket.AF_INET:
                return host_ips[name][0]
            raise socket.gaierror(f'unmocked host: {name}')

        def fake_create_connection(address, *args, **kwargs):
            return FakeSocket()

        return seen, redirects, fake_getaddrinfo, fake_gethostbyname, fake_create_connection

    def test_file_url_is_refused_with_exit_2_or_fetch_failed(self):
        """AC-2: terms-grep refuses file: URLs with exit 2 or FETCH FAILED."""
        url = self._local_html('alpha needle beta').as_uri()
        self._assert_refused(run_cli('terms-grep', '--terms', 'needle', url))

    def test_public_http_fetch_and_public_redirect_succeed(self):
        """AC-2: valid public HTTP fetches and redirects to public hosts still succeed."""
        seen, redirects, getaddrinfo, gethostbyname, create_conn = self._http_fixture()
        redirects['/to-public'] = 'http://public.example/terms'
        with (mock.patch.object(socket, 'getaddrinfo', side_effect=getaddrinfo),
              mock.patch.object(socket, 'gethostbyname', side_effect=gethostbyname),
              mock.patch.object(socket, 'create_connection', side_effect=create_conn)):
            for path in ('/terms', '/to-public'):
                with self.subTest(path=path):
                    seen.clear()
                    code, out, err = run_cli('terms-grep', '--terms', 'needle', f'http://public.example{path}')
                    self.assertEqual(code, 0, err or out)
                    self.assertIn("'needle': 1 hit(s)", out)
                    self.assertIn('/terms', seen)

    def test_targets_resolving_to_loopback_link_local_or_private_ips_are_refused(self):
        """AC-2: direct HTTP targets resolving to loopback, link-local or private IPs are refused."""
        seen, _, getaddrinfo, gethostbyname, create_conn = self._http_fixture()
        targets = (
            'http://127.0.0.1/terms',
            'http://[::1]/terms',
            'http://169.254.169.254/terms',
            'http://10.0.0.1/terms',
            'http://loopback.example/terms',
            'http://linklocal.example/terms',
            'http://private.example/terms',
        )
        with (mock.patch.object(socket, 'getaddrinfo', side_effect=getaddrinfo),
              mock.patch.object(socket, 'gethostbyname', side_effect=gethostbyname),
              mock.patch.object(socket, 'create_connection', side_effect=create_conn),
              mock.patch.object(urllib.request, 'getproxies', return_value={})):
            for url in targets:
                with self.subTest(url=url):
                    seen.clear()
                    self._assert_refused(run_cli('terms-grep', '--terms', 'needle', url))
                    self.assertEqual(seen, [])

    def test_http_redirects_to_loopback_link_local_or_private_ips_are_refused(self):
        """AC-2: HTTP redirects from a public host to loopback, link-local or private IPs are refused."""
        seen, redirects, getaddrinfo, gethostbyname, create_conn = self._http_fixture()
        redirects.update({
            '/to-loopback': 'http://127.0.0.1/secret',
            '/to-ipv6-loopback': 'http://[::1]/secret',
            '/to-linklocal': 'http://169.254.169.254/secret',
            '/to-private': 'http://10.0.0.1/secret',
            '/to-private-host': 'http://private.example/secret',
        })
        with (mock.patch.object(socket, 'getaddrinfo', side_effect=getaddrinfo),
              mock.patch.object(socket, 'gethostbyname', side_effect=gethostbyname),
              mock.patch.object(socket, 'create_connection', side_effect=create_conn),
              mock.patch.object(urllib.request, 'getproxies', return_value={})):
            for path in redirects:
                with self.subTest(redirect=path):
                    seen.clear()
                    self._assert_refused(run_cli('terms-grep', '--terms', 'needle', f'http://public.example{path}'))
                    self.assertIn(path, seen)
                    self.assertNotIn('/secret', seen)

    def test_a_redirect_from_https_to_plain_http_is_refused_and_one_from_http_to_https_is_not(self):
        """A page fetched over https must not hand the request to plain http; the check comes before any lookup."""
        handler = terms_grep.SafeRedirectHandler()
        request = urllib.request.Request('https://public.example/terms')
        with mock.patch.object(terms_grep, 'validate_url', return_value=()) as validate:
            with self.assertRaises(terms_grep.FetchError):
                handler.redirect_request(request, None, 302, 'Found', {}, 'http://public.example/terms')
            validate.assert_not_called()
            self.assertIsNotNone(handler.redirect_request(
                urllib.request.Request('http://public.example/a'), None, 302, 'Found', {}, 'https://public.example/b'))

    def test_ipv4_mapped_ipv6_and_non_http_redirects_and_missing_sources_are_refused(self):
        """AC-2: IPv4-mapped IPv6 loopback, redirects to file:, and invocations with no url or --file are refused."""
        self.assertTrue(terms_grep.is_blocked_ip('::ffff:127.0.0.1'))
        self.assertTrue(terms_grep.is_blocked_ip('::ffff:10.0.0.1'))
        self.assertFalse(terms_grep.is_blocked_ip('::ffff:93.184.216.34'))
        self.assert_one_anomaly_line(run_cli('terms-grep', '--terms', 'needle'))

        seen, redirects, getaddrinfo, gethostbyname, create_conn = self._http_fixture()
        local_uri = self._local_html('alpha needle beta').as_uri()
        redirects['/to-file'] = local_uri
        with (mock.patch.object(socket, 'getaddrinfo', side_effect=getaddrinfo),
              mock.patch.object(socket, 'gethostbyname', side_effect=gethostbyname),
              mock.patch.object(socket, 'create_connection', side_effect=create_conn),
              mock.patch.object(urllib.request, 'getproxies', return_value={})):
            self._assert_refused(run_cli('terms-grep', '--terms', 'needle', 'http://public.example/to-file'))
            self.assertIn('/to-file', seen)

    def test_multiple_file_options_are_all_grepped(self):
        first = self._local_html('first needle here', name='a.html')
        second = self._local_html('second needle here', name='b.html')
        code, out, err = run_cli('terms-grep', '--terms', 'needle', '--file', str(first), '--file', str(second))
        self.assertEqual(code, 0, err or out)
        self.assertEqual(out.count("'needle': 1 hit(s)"), 2)

    def test_extensionless_and_unknown_local_files_are_refused(self):
        for name in ('.env', 'id_rsa', 'secret.pem'):
            with self.subTest(name=name):
                path = self._local_html('needle', name=name)
                code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--file', str(path))
                self.assertEqual(code, 1)
                self.assertIn('FETCH FAILED', out)
                self.assertNotIn("'needle':", out)

    def test_dns_rebinding_and_env_proxy_cannot_bypass_ip_pinning(self):
        """A10 SSRF: DNS is resolved once per hop, the socket dials the validated IP directly, and env proxies are ignored."""
        seen, _, _, gethostbyname, create_conn = self._http_fixture()
        dialed = []

        def recording_create_connection(address, *args, **kwargs):
            dialed.append(address)
            return create_conn(address, *args, **kwargs)

        calls = [
            [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('93.184.216.34', 80))],
            [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('127.0.0.1', 80))],
        ]
        with (mock.patch.object(socket, 'getaddrinfo', side_effect=calls) as mock_gai,
              mock.patch.object(socket, 'gethostbyname', side_effect=gethostbyname),
              mock.patch.object(socket, 'create_connection', side_effect=recording_create_connection),
              mock.patch.object(urllib.request, 'getproxies', return_value={'http': 'http://127.0.0.1:8888'})):
            code, out, err = run_cli('terms-grep', '--terms', 'needle', 'http://public.example/terms')
        self.assertEqual(code, 0, err or out)
        self.assertEqual(mock_gai.call_count, 1)
        self.assertEqual(dialed, [('93.184.216.34', 80)])
        self.assertEqual(seen, ['/terms'])

    def test_compressed_html_local_file_is_refused(self):
        path = self._local_html('needle', name='terms.html.gz')
        code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--file', str(path))
        self.assertEqual(code, 1)
        self.assertIn('FETCH FAILED', out)
        self.assertNotIn("'needle':", out)

    def test_https_fetch_pins_public_ip_passes_sni_and_closes_socket_on_tls_error(self):
        """PinnedHTTPSHandler/PinnedHTTPSConnection dial the validated IP, pass SNI, and close raw socket on TLS failure."""
        seen, _, getaddrinfo, gethostbyname, create_conn = self._http_fixture()
        dialed, sockets, wrapped = [], [], []

        def recording_create_connection(address, *args, **kwargs):
            dialed.append(address)
            sock = create_conn(address, *args, **kwargs)
            sockets.append(sock)
            return sock

        class FakeSSLContext:
            post_handshake_auth = None

            def __init__(self, fail=False):
                self._fail = fail

            def set_alpn_protocols(self, protocols):
                pass

            def wrap_socket(self, sock, server_hostname=None):
                wrapped.append((sock, server_hostname))
                if self._fail:
                    raise ssl.SSLError('handshake failed')
                return sock

        with (mock.patch.object(socket, 'getaddrinfo', side_effect=getaddrinfo) as mock_gai,
              mock.patch.object(socket, 'gethostbyname', side_effect=gethostbyname),
              mock.patch.object(socket, 'create_connection', side_effect=recording_create_connection),
              mock.patch.object(ssl, '_create_default_https_context', return_value=FakeSSLContext())):
            content_type, raw = terms_grep.fetch('https://public.example/terms')
        self.assertEqual(content_type, 'text/html')
        self.assertIn('alpha needle beta', raw)
        self.assertEqual(mock_gai.call_count, 1)
        self.assertEqual(dialed, [('93.184.216.34', 443)])
        self.assertEqual(wrapped, [(sockets[0], 'public.example')])
        self.assertEqual(seen, ['/terms'])

        dialed.clear()
        sockets.clear()
        wrapped.clear()
        with (mock.patch.object(socket, 'getaddrinfo', side_effect=getaddrinfo),
              mock.patch.object(socket, 'gethostbyname', side_effect=gethostbyname),
              mock.patch.object(socket, 'create_connection', side_effect=recording_create_connection),
              mock.patch.object(ssl, '_create_default_https_context', return_value=FakeSSLContext(fail=True))):
            with self.assertRaises(terms_grep.FetchError):
                terms_grep.fetch('https://public.example/terms')
        self.assertEqual(dialed, [('93.184.216.34', 443)])
        self.assertEqual(wrapped, [(sockets[0], 'public.example')])
        self.assertTrue(sockets[0].closed)

    def test_control_character_in_source_prints_as_question_mark(self):
        with mock.patch.object(terms_grep, 'fetch', side_effect=terms_grep.FetchError('denied')):
            code, out, _ = run_cli('terms-grep', '--terms', 'needle', 'https://example.com/a\x1bb')
        self.assertEqual(code, 1)
        self.assertIn('https://example.com/a?b', out)
        self.assertNotIn('\x1b', out)

    def test_nat64_embedded_blocked_ipv4_and_local_use_nat64_are_refused(self):
        """Fix 11: NAT64 well-known prefix unwraps embedded IPv4 and local-use 64:ff9b:1::/48 is blocked."""
        for blocked in ('64:ff9b::127.0.0.1', '64:ff9b::169.254.169.254', '64:ff9b::10.0.0.1',
                        '64:ff9b:1::1', '64:ff9b:1::93.184.216.34'):
            with self.subTest(ip=blocked):
                self.assertTrue(terms_grep.is_blocked_ip(blocked))
        self.assertFalse(terms_grep.is_blocked_ip('64:ff9b::93.184.216.34'))

    def test_read_local_rejects_symlinks_non_regular_files_and_resolved_suffix_mismatch(self):
        """Fix 12: `--file` rejects symlinks, non-regular files (closing fd), and mismatched resolved suffixes."""
        path = self._local_html('needle', name='terms.html')

        with mock.patch.object(Path, 'is_symlink', return_value=True):
            code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--file', str(path))
            self.assertEqual(code, 1)
            self.assertIn('FETCH FAILED', out)
            self.assertNotIn("'needle':", out)

        with mock.patch.object(Path, 'resolve', return_value=Path(path).with_suffix('.pem')):
            code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--file', str(path))
            self.assertEqual(code, 1)
            self.assertIn('FETCH FAILED', out)

        fake_stat = os.stat_result((stat.S_IFIFO | 0o600, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        with (mock.patch.object(os, 'open', return_value=42),
              mock.patch.object(os, 'fstat', return_value=fake_stat),
              mock.patch.object(os, 'close') as mock_close):
            code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--file', str(path))
            self.assertEqual(code, 1)
            self.assertIn('FETCH FAILED', out)
            mock_close.assert_called_once_with(42)

        outside = self._local_html('secret needle', name='outside.html')
        link_path = Path(path).with_name('link.html')
        try:
            os.symlink(outside, link_path)
        except OSError:
            pass
        else:
            code, out, _ = run_cli('terms-grep', '--terms', 'needle', '--file', str(link_path))
            self.assertEqual(code, 1)
            self.assertIn('FETCH FAILED', out)
            self.assertNotIn("'needle':", out)


if __name__ == '__main__':
    unittest.main()
