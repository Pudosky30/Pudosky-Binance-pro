import io
import json
import socket
import ssl
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from windows_launcher import HEALTH, HOST, VERSION, LocalHandler, LocalServer, REST_URL, RejectRedirects, main, rest_probe


class RestProbeTest(unittest.TestCase):
    def test_valid_time_and_fixed_public_url(self):
        response = io.BytesIO(b'{"serverTime":1800000000000}')
        response.status = 200
        opener = Mock()
        opener.open.return_value = response
        result = rest_probe(opener)
        self.assertEqual((result["status"], result["reason"]), (200, "ok"))
        request = opener.open.call_args.args[0]
        self.assertEqual(request.full_url, REST_URL)
        self.assertEqual(request.get_method(), "GET")
        self.assertFalse(request.has_header("Authorization"))

    def test_http_451_is_preserved_and_body_is_not_included(self):
        opener = Mock()
        body = io.BytesIO(b'not included in diagnostic report')
        opener.open.side_effect = HTTPError(REST_URL, 451, "Unavailable", {}, body)
        result = rest_probe(opener)
        self.assertEqual((result["status"], result["reason"]), (451, "http"))
        self.assertNotIn("body", result)
        self.assertTrue(body.closed)
        self.assertEqual(opener.open.call_count, 1)

    def test_tls_dns_and_timeout_are_distinct(self):
        for cause, expected in [(ssl.SSLError(), "tls"), (socket.gaierror(), "dns"), (TimeoutError(), "timeout")]:
            with self.subTest(expected):
                opener = Mock()
                opener.open.side_effect = URLError(cause)
                self.assertEqual(rest_probe(opener)["reason"], expected)

    def test_redirects_and_invalid_payload(self):
        self.assertIsNone(RejectRedirects().redirect_request(None, None, 302, "", {}, "https://example.com"))
        response = io.BytesIO(b'{"serverTime":true}')
        response.status = 200
        opener = Mock()
        opener.open.return_value = response
        self.assertEqual(rest_probe(opener)["reason"], "invalid_payload")


class LocalServerTest(unittest.TestCase):
    def setUp(self):
        self.server = LocalServer((HOST, 0), LocalHandler)
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, path, headers=None, method="GET"):
        connection = HTTPConnection(HOST, self.server.server_port, timeout=3)
        try:
            connection.request(method, path, headers=headers or {})
            response = connection.getresponse()
            return response.status, {name.lower(): value for name, value in response.getheaders()}, response.read()
        finally:
            connection.close()

    def test_monitor_assets_and_mime(self):
        status, _, monitor = self.request("/")
        self.assertEqual(status, 200)
        self.assertIn(b"<small>V9.3.4</small>", monitor)
        self.assertIn(b"<option selected>30</option><option>90</option>", monitor)
        self.assertEqual(self.request("/diagnostico.html?auto=1")[0], 200)
        status, headers, _ = self.request("/src/diagnostic.mjs")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "text/javascript")
        self.assertEqual(headers["cache-control"], "no-store")

    def test_restricts_files_host_methods_and_origin(self):
        self.assertEqual(self.request("/.git/config")[0], 404)
        self.assertEqual(self.request("/windows_launcher.py")[0], 404)
        self.assertEqual(self.request("/", {"Host": "example.com"})[0], 403)
        self.assertEqual(self.request("/local/rest-probe", {"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertGreaterEqual(self.request("/local/rest-probe", method="POST")[0], 400)

    @patch("windows_launcher.rest_probe", return_value={"status": 451, "reason": "http", "elapsedMs": 12})
    def test_diagnostic_status_is_reported_separately(self, probe):
        status, _, payload = self.request("/local/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)["version"], VERSION)
        self.assertEqual(json.loads(payload)["directoryId"], HEALTH["directoryId"])
        status, _, payload = self.request("/local/rest-probe", {"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(payload)["status"], 451)
        probe.assert_called_once_with()

    def test_reuses_only_current_version_from_current_directory(self):
        with patch("windows_launcher.PORT", self.server.server_port), patch("windows_launcher.browser_open") as opened:
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(["--diagnostico"]), 0)
            self.assertIn("V9.3.4 de esta carpeta", output.getvalue())
            opened.assert_called_once_with(f"http://{HOST}:{self.server.server_port}/diagnostico.html?auto=1")

    def test_rejects_old_version_and_other_directory_without_opening_browser(self):
        class OtherLauncher(LocalHandler):
            def do_GET(self):
                self.reply_json(self.server.launcher_identity)

        for identity in (
            {"app": HEALTH["app"]},
            {**HEALTH, "version": "9.3.3"},
            {**HEALTH, "directoryId": "other-installation"},
        ):
            with self.subTest(identity=identity), ThreadingHTTPServer((HOST, 0), OtherLauncher) as occupied:
                occupied.launcher_identity = identity
                worker = Thread(target=occupied.serve_forever, daemon=True)
                worker.start()
                try:
                    with patch("windows_launcher.PORT", occupied.server_port), patch("windows_launcher.browser_open") as opened:
                        with redirect_stdout(io.StringIO()) as output:
                            self.assertEqual(main([]), 1)
                        self.assertIn("Ctrl+C", output.getvalue())
                        opened.assert_not_called()
                    connection = HTTPConnection(HOST, occupied.server_port, timeout=3)
                    try:
                        connection.request("GET", "/local/health")
                        self.assertEqual(json.loads(connection.getresponse().read()), identity)
                    finally:
                        connection.close()
                finally:
                    occupied.shutdown()
                    worker.join()
