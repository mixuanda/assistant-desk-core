"""Exercise the HTTP client's actual TLS server name and certificate behavior on loopback."""

import asyncio
import ssl
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from adc.protocols import callbacks


def test_signed_callback_tls_hostname_on_pinned_socket(tmp_path, monkeypatch):
    host = "receiver.example.org"
    key = ec.generate_private_key(ec.SECP256R1())
    identity = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(identity)
        .issuer_name(identity)
        .serial_number(x509.random_serial_number())
        .public_key(key.public_key())
        .not_valid_before(now - timedelta(minutes=2))
        .not_valid_after(now + timedelta(minutes=10))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    key_path, cert_path = tmp_path / "test.key", tmp_path / "test.pem"
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.load_cert_chain(cert_path, key_path)
    names = []
    server_tls.set_servername_callback(lambda sock, name, context: names.append(name))
    client_tls = ssl.create_default_context(cafile=str(cert_path))
    requests = []

    class Receiver(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["content-length"]))
            requests.append((self.headers["host"], self.path, body))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 0), Receiver)
    server.socket = server_tls.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:

        class TestPort(httpx.AsyncHTTPTransport):
            async def handle_async_request(self, request):
                assert request.url.host == "127.0.0.1"
                request.url = request.url.copy_with(port=server.server_port)
                return await super().handle_async_request(request)

        original = httpx.AsyncClient

        def create(**kwargs):
            return original(transport=TestPort(verify=client_tls), **kwargs)

        async def local_fixture(name):
            return ["127.0.0.1"]

        monkeypatch.setattr(callbacks.httpx, "AsyncClient", create)
        monkeypatch.setattr(callbacks, "resolve", local_fixture)
        payload = b'{"challenge":"test"}'

        def deliver(hostname):
            return asyncio.run(
                callbacks.post("https://" + hostname + "/test", [hostname], payload, {}, verify=True)
            )

        assert deliver(host) == (200, payload)
        with pytest.raises(callbacks.CallbackError, match="connection_failed"):
            deliver("other.example.org")
        assert names == [host, "other.example.org"]
        assert requests == [(host, "/test", payload)]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
