"""Offline listener and certificate checks. All keys are ephemeral test fixtures."""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from ipaddress import ip_address
from pathlib import Path
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from open_webui.local_server import lan_certificate, listener


def new_key():
    return ec.generate_private_key(ec.SECP256R1())


def write_key(path, key):
    path.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ))


class TestLocalServer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cert = self.root / 'cert.pem'
        self.keyfile = self.root / 'key.pem'
        self.enterContext(patch.dict(os.environ, {
            'LOCALAI_TLS_CERT': str(self.cert), 'LOCALAI_TLS_KEY': str(self.keyfile),
        }, clear=True))

    def issue(self, start=-1, end=2, *, add_names=True, signed=False):
        key = new_key()
        issuer = new_key() if signed else key
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'chat.intra')])
        ca = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'Test site CA')])
        now = datetime.now(timezone.utc).replace(microsecond=0)
        expiry = now + timedelta(days=end)
        builder = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(ca if signed else name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now + timedelta(days=start))
            .not_valid_after(expiry)
        )
        if add_names:
            builder = builder.add_extension(x509.SubjectAlternativeName([
                x509.DNSName('chat.intra'), x509.IPAddress(ip_address('192.168.10.9')),
            ]), critical=False)
        self.cert.write_bytes(builder.sign(issuer, hashes.SHA256()).public_bytes(serialization.Encoding.PEM))
        write_key(self.keyfile, key)
        return expiry

    def test_addresses_match_launch_and_preflight(self):
        self.assertEqual(listener(''), ('127.0.0.1', 8080))
        self.assertEqual(listener('https://chat.intra:8443', '192.168.10.9'), ('192.168.10.9', 8443))
        for origin, host, port in [('', '0.0.0.0', 8080), ('', '127.0.0.1', 0),
                                   ('https://chat.intra', '192.168.10.9', 8080),
                                   ('https://chat.intra', '203.0.113.2', 443)]:
            with self.subTest(host=host, port=port), self.assertRaises(ValueError):
                listener(origin, host, port)

    def test_dns_and_ip_without_dns_lookup_or_connection(self):
        for signed in [False, True]:
            expiry = self.issue(signed=signed)
            for host in ['chat.intra', '192.168.10.9']:
                with patch('socket.socket', side_effect=AssertionError('socket opened')), \
                        patch('socket.getaddrinfo', side_effect=AssertionError('DNS lookup')):
                    paths, valid_until = lan_certificate(self.root, 'https://' + host + ':8443')
                self.assertEqual(valid_until, expiry)
                self.assertEqual(paths['ssl_keyfile'], str(self.keyfile.resolve()))

    def test_missing_or_wrong_identity(self):
        self.issue()
        for host in ['other.intra', '192.168.10.8']:
            with self.assertRaisesRegex(ValueError, 'certificate check failed'):
                lan_certificate(self.root, 'https://' + host)
        self.issue(add_names=False)
        with self.assertRaisesRegex(ValueError, 'certificate check failed'):
            lan_certificate(self.root, 'https://chat.intra')

    def test_dates_and_wrong_key(self):
        for start, end in [(-3, -1), (1, 3)]:
            self.issue(start, end)
            with self.assertRaisesRegex(ValueError, 'certificate check failed'):
                lan_certificate(self.root, 'https://chat.intra')
        self.issue()
        write_key(self.keyfile, new_key())
        with self.assertRaisesRegex(ValueError, 'matching key'):
            lan_certificate(self.root, 'https://chat.intra')

    def test_unsafe_locations(self):
        self.issue()
        os.environ['FRONTEND_BUILD_DIR'] = str(self.root / 'public')
        os.environ['DATA_DIR'] = str(self.root / 'store')
        for directory in ['build', 'static', 'public', 'store/cache', 'store/uploads']:
            location = self.root / directory / 'key.pem'
            location.parent.mkdir(parents=True)
            location.write_bytes(self.keyfile.read_bytes())
            os.environ['LOCALAI_TLS_KEY'] = str(location)
            with self.subTest(path=directory), self.assertRaisesRegex(ValueError, 'LOCALAI_TLS_KEY'):
                lan_certificate(self.root, 'https://chat.intra')
