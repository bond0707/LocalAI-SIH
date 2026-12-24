"""Validate the private listener before starting a model, database or web server."""

import os
import ssl
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from open_webui.local_policy import private_lan_ip


def checked_port(value) -> int:
    if not str(value).isdigit() or not 1 <= int(value) <= 65535:
        raise ValueError('Expected a TCP port between 1 and 65535.')
    return int(value)


def listener(origin: str, host=None, port=None) -> tuple[str, int]:
    """Apply the same address and port rules in preflight and at startup."""
    bind = host or os.getenv('HOST') or ('0.0.0.0' if origin else '127.0.0.1')
    if bind == 'localhost':
        bind = '127.0.0.1'
    allowed = {'127.0.0.1', '::1'}
    if origin:
        allowed |= {'0.0.0.0', '::'}
    if bind not in allowed and not (origin and private_lan_ip(bind)):
        raise ValueError('Use loopback or configure LOCALAI_SITE_ORIGIN and a TLS certificate for LAN access.')
    default_port = (urlsplit(origin).port or 443) if origin else 8080
    port = checked_port(port if port is not None else os.getenv('PORT', default_port))
    if origin and port != default_port:
        raise ValueError('PORT and the HTTPS origin must agree.')
    return bind, port


def _check_identity(server: ssl.SSLContext, host: str, certificate: bytes) -> None:
    # This disposable test client trusts the configured leaf only for an in-memory
    # handshake. Real clients still need their own trusted chain to the site CA.
    client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    client.load_verify_locations(cadata=certificate)
    client.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    client.hostname_checks_common_name = False
    request, response = ssl.MemoryBIO(), ssl.MemoryBIO()
    peers = [
        client.wrap_bio(response, request, server_hostname=host),
        server.wrap_bio(request, response, server_side=True),
    ]
    for _ in range(12):
        for peer in peers.copy():
            try:
                peer.do_handshake()
                peers.remove(peer)
            except ssl.SSLWantReadError:
                continue
        if not peers:
            return
    raise ValueError('The local TLS handshake did not complete.')


def lan_certificate(root: Path, origin: str) -> tuple[dict[str, str], datetime]:
    """Check identity, validity and possession of the key without opening sockets."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding

    hostname = urlsplit(origin).hostname
    if not hostname:
        raise ValueError('The private HTTPS address needs a hostname or IP address.')
    frontend = Path(os.getenv('FRONTEND_BUILD_DIR') or root / 'build').resolve()
    data = Path(os.getenv('DATA_DIR') or root / 'backend/data').resolve()
    public = (
        frontend, root / 'build', root / 'static', root / 'backend/open_webui/static',
        root / 'backend/open_webui/frontend', data / 'cache', data / 'uploads',
    )
    paths = {}
    for arg, key in [('ssl_certfile', 'LOCALAI_TLS_CERT'), ('ssl_keyfile', 'LOCALAI_TLS_KEY')]:
        path = Path(os.getenv(key, '')).expanduser().resolve()
        if not path.is_file() or any(path.is_relative_to(folder.resolve()) for folder in public):
            raise ValueError(f'Set {key} to a file outside served, upload and cache directories.')
        paths[arg] = str(path)
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    try:
        server.load_cert_chain(paths['ssl_certfile'], paths['ssl_keyfile'], password='')
        leaf = x509.load_pem_x509_certificate(Path(paths['ssl_certfile']).read_bytes())
        _check_identity(server, hostname, leaf.public_bytes(Encoding.DER))
    except ssl.SSLCertVerificationError as exc:
        raise ValueError(f'LAN certificate check failed for {hostname}: {exc.verify_message}.') from exc
    except (OSError, ValueError) as exc:
        raise ValueError('Check the LAN server certificate, its matching key and file permissions.') from exc
    return paths, leaf.not_valid_after_utc
