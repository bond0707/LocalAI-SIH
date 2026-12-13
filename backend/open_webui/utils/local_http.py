"""Same-origin UI, API and Socket.IO entry point shared by every launch method."""

import base64
import hashlib
import ipaddress
import re
from pathlib import Path

from fastapi import HTTPException
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from open_webui.local_policy import private_lan_ip
from open_webui.local_sessions import cookie_for_hint

MAX_BODY = 25 * 1024 * 1024
# These integrations can dial arbitrary services or mutate provider settings.
# Keep internal Python helpers available for authorized local chat operations.
UNAVAILABLE = re.compile(
    r'^/(?:cache|openai|oauth|api/(?:events|embeddings|message|version/updates|chat/actions)|api/v1/(?:embeddings|messages|'
    r'webhooks|knowledge/external|files/all|retrieval/reset|models/(?:sync|import)|'
    r'pipelines|images|terminals|functions|automations|scim|audio|tools|channels|evaluations|'
    r'auths/(?:ldap|oauth|api_key|admin/config/(?:ldap|oauth))|users/[^/]+/oauth|'
    r'configs/(?:import|export|namespace|oauth|connections|tool_servers|terminal_servers|code_execution|subagents)|'
    r'retrieval/(?:process/(?:url|web|youtube|text|files/batch)|embedding|config|delete)|'
    r'utils/(?:code/execute|db/download)|chats/(?:share|shared|all/db|stats/export|list/user|[^/]+/clone/shared)'
    r'))(?:/|$)'
)
OLLAMA_READ = {'/ollama', '/ollama/api/version', '/ollama/api/tags', '/ollama/api/ps', '/ollama/config'}


def available(path: str, method: str) -> bool:
    path = path.rstrip('/')
    if path == '/ollama' or path.startswith('/ollama/'):
        return (method in {'GET', 'HEAD'} and path in OLLAMA_READ) or (method == 'POST' and path == '/ollama/api/show')
    if UNAVAILABLE.match(path):
        return False
    if method not in {'GET', 'HEAD'}:
        if re.fullmatch(r'/api/v1/chats/[^/]+/share', path):
            return False
    return True


def trusted_origin(scope, site: str, unix_socket: bool = False) -> str | None:
    headers = Headers(scope=scope)
    if len(headers.getlist('host')) != 1 or len(headers.getlist('origin')) > 1:
        return None
    host = headers['host'].lower()
    secure = scope.get('scheme') in {'https', 'wss'}
    origin = ('https://' if secure else 'http://') + host
    try:
        peer = ipaddress.ip_address(scope['client'][0])
        local_client = peer.is_loopback
        if site and not (local_client or private_lan_ip(str(peer))):
            return None
    except (ValueError, TypeError, KeyError):
        # Only a Unix-domain socket in a private container volume has no TCP peer.
        local_client = unix_socket and scope.get('client') is None
        if not local_client:
            return None

    if site:
        if origin != site or not secure:
            # Container health probes must not need a public Host or TLS certificate.
            if scope['path'] not in {'/health', '/ready'} or not local_client:
                return None
            return 'http://127.0.0.1'
    elif not local_client or not re.fullmatch(r'(?:127\.0\.0\.1|\[::1\]|localhost)(?::[0-9]{1,5})?', host):
        return None
    if headers.get('origin', origin) != origin or headers.get('sec-fetch-site') not in {None, 'none', 'same-origin'}:
        return None
    return origin


def script_hashes(frontend: Path) -> str:
    index = frontend / 'index.html'
    if not index.is_file():
        return ''
    # Only trust scripts shipped in the compiled shell, never snippets from chat.
    scripts = re.findall(r'<script\b[^>]*>(.*?)</script>', index.read_text(encoding='utf-8'), re.S)
    return ' '.join(
        "'sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() + "'"
        for script in scripts
        if script.strip()
    )


class LocalHTTPMiddleware:
    def __init__(self, app, site: str, frontend: Path, unix_socket: bool = False):
        self.app = app
        self.site = site
        self.unix_socket = unix_socket
        self.policy = (
            "default-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; "
            f"script-src 'self' 'wasm-unsafe-eval' {script_hashes(frontend)}; "
            "style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src 'self' data: blob:; "
            "media-src 'self' data: blob:; frame-src 'self' blob:; manifest-src 'self'; "
            "worker-src 'self' blob:; connect-src 'self' blob: data: "
        )

    async def __call__(self, scope, receive, send):
        if scope['type'] not in {'http', 'websocket'}:
            return await self.app(scope, receive, send)
        origin = trusted_origin(scope, self.site, self.unix_socket)
        path = scope['path']
        if scope['type'] == 'websocket':
            if not origin or not path.startswith('/ws/'):
                return await send({'type': 'websocket.close', 'code': 1008})
            return await self.app(scope, receive, send)
        if not origin or not available(path, scope['method']):
            return await JSONResponse({'detail': 'Unavailable in offline mode'}, 403)(scope, receive, send)
        authorization = Headers(scope=scope).get('authorization', '')
        if authorization.lower().startswith('bearer local-'):
            valid_cookie = cookie_for_hint(scope, authorization[7:])
            headers = MutableHeaders(scope=scope)
            if valid_cookie:
                # All downstream handlers now resolve the HttpOnly cookie.
                del headers['authorization']
            else:
                # Keep guest endpoints available when a tab has a stale session.
                headers['authorization'] = 'Bearer invalid'
        length = Headers(scope=scope).get('content-length', '0')
        if not length.isdecimal() or len(length) > 12 or int(length) > MAX_BODY:
            return await JSONResponse({'detail': 'Request is too large'}, 413)(scope, receive, send)
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            received += len(message.get('body', b''))
            if received > MAX_BODY:
                raise HTTPException(413, 'Request is too large')
            return message

        async def secure_send(message):
            if message['type'] == 'http.response.start':
                headers = MutableHeaders(scope=message)
                headers['Content-Security-Policy'] = self.policy + origin.replace('http', 'ws', 1)
                if 'location' in headers:
                    location = headers['location']
                    if not (
                        (location.startswith('/') and not location.startswith('//') and '\\' not in location)
                        or location.startswith(origin + '/')
                    ):
                        headers['Location'] = '/'
                headers['X-Content-Type-Options'] = 'nosniff'
                headers['Referrer-Policy'] = 'no-referrer'
                headers['X-Frame-Options'] = 'DENY'
                headers['X-DNS-Prefetch-Control'] = 'off'
                headers['Permissions-Policy'] = 'camera=(), microphone=(), geolocation=(), payment=(), usb=()'
                headers['Cross-Origin-Resource-Policy'] = 'same-origin'
                if path.startswith(('/api/', '/ws/', '/cache/', '/ollama/')) or 'text/html' in headers.get(
                    'content-type', ''
                ):
                    headers['Cache-Control'] = 'no-store'
                if path.startswith(('/api/v1/files/', '/cache/')):
                    headers['Content-Security-Policy'] = "default-src 'none'; sandbox; frame-ancestors 'none'"
                    if headers.get('content-type', '').split(';')[0] in {
                        'application/javascript',
                        'text/javascript',
                        'text/html',
                        'image/svg+xml',
                        'application/xhtml+xml',
                    }:
                        headers['Content-Type'] = 'application/octet-stream'
                        headers['Content-Disposition'] = 'attachment'
                if path == '/sandbox.html':
                    # The iframe has an opaque origin. The worker inherits this CSP.
                    headers['Content-Security-Policy'] = (
                        "default-src 'none'; connect-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' blob:; "
                        "worker-src blob:; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox allow-scripts"
                    )
                    headers['X-Frame-Options'] = 'SAMEORIGIN'
                    headers['Cross-Origin-Resource-Policy'] = 'cross-origin'
                if self.site:
                    headers['Strict-Transport-Security'] = 'max-age=31536000'
            await send(message)

        return await self.app(scope, limited_receive, secure_send)
