"""Isolated tests. No production config, databases, live sockets or remote assets."""

import asyncio
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from open_webui import local_models as models
from open_webui.local_policy import (
    NetworkGuard,
    configure_environment,
    fixed_settings,
    local_ollama_url,
    offline_permissions,
    signing_key,
    site_origin,
)
from open_webui.utils.local_http import available, trusted_origin


def scope(host='127.0.0.1:8080', peer='127.0.0.1', scheme='http', origin=None, extra=()):
    headers = [(b'host', host.encode())]
    if origin:
        headers.append((b'origin', origin.encode()))
    return {
        'scheme': scheme,
        'path': '/api/config',
        'headers': headers + list(extra),
        'client': (peer, 9999) if peer else None,
    }


class TestPolicy(unittest.TestCase):
    def test_offline_permissions(self):
        defaults = {'chat': {'file_upload': True, 'web_upload': True}, 'features': {'web_search': True, 'notes': False}}
        saved = {'features': {'web_search': True, 'notes': True, 'other': True}, 'chat': {'web_upload': True}}
        effective = offline_permissions(saved, defaults=defaults)
        self.assertEqual(
            effective,
            {
                'chat': {'file_upload': True, 'web_upload': False},
                'features': {'notes': True, 'web_search': False},
            },
        )
        self.assertTrue(saved['chat']['web_upload'])
        self.assertTrue(defaults['features']['web_search'])
        self.assertEqual(offline_permissions({'invalid': [], 'chat': {'delete': 'false'}}), {'chat': {'delete': False}})
        self.assertEqual(offline_permissions(None), {})

    def test_host_boundaries(self):
        self.assertEqual(trusted_origin(scope(), ''), 'http://127.0.0.1:8080')
        self.assertIsNone(trusted_origin(scope(host='public.invalid'), ''))
        self.assertIsNone(trusted_origin(scope(peer='10.2.2.1'), ''))
        self.assertIsNone(trusted_origin(scope(peer=None), ''))
        self.assertTrue(trusted_origin(scope(peer=None), '', unix_socket=True))
        self.assertIsNone(trusted_origin(scope(origin='null'), ''))
        self.assertIsNone(trusted_origin(scope(extra=[(b'host', b'localhost')]), ''))
        self.assertIsNone(trusted_origin(scope(extra=[(b'sec-fetch-site', b'cross-site')]), ''))
        self.assertIsNone(trusted_origin(scope(peer='10.1.1.2', extra=[(b'x-forwarded-for', b'127.0.0.1')]), ''))

    def test_tls_and_ws(self):
        site = site_origin('https://CHAT.INTRA:443/')
        self.assertEqual(site, 'https://chat.intra')
        for scheme in ('https', 'wss'):
            self.assertEqual(trusted_origin(scope('chat.intra', '192.168.1.7', scheme, site), site), site)
            self.assertIsNone(trusted_origin(scope('chat.intra', '8.8.8.8', scheme, site), site))
            self.assertIsNone(trusted_origin(scope('chat.intra', '10.2.2.2', scheme, 'https://different.intra'), site))
        for value in ('http://chat.intra', 'https://chat.intra/path', 'https://chat.intra:0', 'https://localhost'):
            with self.assertRaises(ValueError):
                site_origin(value)

    def test_private_networks_only(self):
        for peer in ('172.31.24.1', 'fd00::200', '10.0.5.21', '192.168.104.2', '::ffff:192.168.52.5'):
            self.assertTrue(trusted_origin(scope('chat.intra', peer, 'https'), 'https://chat.intra'), peer)
        for peer in ('203.0.113.1', '169.254.2.5', '0.0.0.0', 'fe80::1', '::', '172.32.1.1', '100.64.1.3'):
            self.assertIsNone(trusted_origin(scope('chat.intra', peer, 'https'), 'https://chat.intra'), peer)
        self.assertEqual(site_origin('https://192.168.2.3/'), 'https://192.168.2.3')
        self.assertEqual(site_origin('https://[fd00:0::2]:8443'), 'https://[fd00::2]:8443')
        for bad in (
            '8.8.8.8',
            '127.0.0.2',
            '0.0.0.0',
            '[::1]',
            '[2001:db8::1]',
            '0x7f.1',
            'chat..intra',
            'host.localhost',
        ):
            with self.assertRaises(ValueError, msg=bad):
                site_origin('https://' + bad)

    def test_unavailable_integrations(self):
        for path in (
            '/openai/chat/completions',
            '/api/v1/retrieval/process/web/search',
            '/api/v1/utils/code/execute',
            '/api/v1/tools/create',
            '/api/v1/configs/import',
            '/api/v1/functions/create',
            '/api/v1/chats/a/share',
            '/api/v1/knowledge/external/source/test',
            '/api/v1/terminals',
            '/ollama/api/generate',
            '/ollama/api/chat',
            '/ollama/api/pull',
            '/ollama/config/update',
            '/api/v1/retrieval/embedding/update',
        ):
            self.assertFalse(available(path, 'POST'), path)
        self.assertTrue(available('/api/chat/completions', 'POST'))
        self.assertTrue(available('/api/v1/files/scan', 'POST'))
        self.assertTrue(available('/api/v1/utils/export', 'POST'))

    def test_exact_ollama(self):
        self.assertEqual(local_ollama_url('http://localhost:11434/'), 'http://127.0.0.1:11434')
        self.assertEqual(local_ollama_url('http://[::1]:5123'), 'http://[::1]:5123')
        for value in (
            'https://example.invalid',
            'http://10.1.2.3:11434',
            'http://127.0.0.1:11434/query',
            'http://127.0.0.1:0',
            'http://127.0.0.1:65536',
            'http://localhost:4000@external.invalid',
        ):
            with self.assertRaises(ValueError):
                local_ollama_url(value)

    def test_signing_key(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            key = signing_key(data, '')
            self.assertGreaterEqual(len(key), 48)
            self.assertEqual(signing_key(data, 'replace-with-a-local-secret'), key)
            if os.name == 'posix':
                self.assertEqual(stat.S_IMODE((data / '.webui_secret_key').stat().st_mode), 0o600)
            with self.assertRaises(ValueError):
                signing_key(data, 'short')

    def test_fail_closed_settings(self):
        with patch.dict(
            os.environ,
            {
                'WEBUI_AUTH': 'false',
                'ENABLE_PLUGINS': 'true',
                'ENABLE_DIRECT_CONNECTIONS': 'true',
                'WEBUI_AUTH_TRUSTED_EMAIL_HEADER': 'Unsafe',
                'ENABLE_WEB_SEARCH': 'true',
                'HTTP_PROXY': 'http://example.invalid',
                'ENABLE_ADMIN_CHAT_ACCESS': 'true',
                'OFFLINE_MODE': 'false',
                'CODE_EXECUTION_ENGINE': 'jupyter',
                'ENABLE_SIGNUP': 'true',
            },
            clear=True,
        ):
            configure_environment()
            self.assertEqual(os.environ['WEBUI_AUTH'], 'true')
            self.assertEqual(os.environ['OFFLINE_MODE'], 'true')
            self.assertNotIn('HTTP_PROXY', os.environ)
            self.assertNotIn('WEBUI_AUTH_TRUSTED_EMAIL_HEADER', os.environ)
            for name in ('ENABLE_WEB_SEARCH', 'ENABLE_ADMIN_CHAT_ACCESS', 'ENABLE_PLUGINS', 'ENABLE_SIGNUP'):
                self.assertEqual(os.environ[name], 'false')
            self.assertEqual(fixed_settings()['code_execution.engine'], 'pyodide')
            self.assertEqual(fixed_settings()['tool_server.connections'], [])
            self.assertFalse(fixed_settings()['openai.enable'])
        for key, value in (
            ('DATABASE_URL', 'postgresql://host.invalid/records'),
            ('VECTOR_DB', 'qdrant'),
            ('RAG_EMBEDDING_MODEL', 'example:cloud'),
            ('STORAGE_PROVIDER', 's3'),
            ('CHROMA_HTTP_HOST', 'example.invalid'),
        ):
            with patch.dict(os.environ, {key: value}, clear=True), self.assertRaises(ValueError):
                configure_environment()

    def test_audit_counters(self):
        guard = NetworkGuard('http://127.0.0.1:11435', 'postgresql://127.0.0.1:5432/local')
        # Simulated audit events only. These do not create sockets.
        guard('socket.connect', (None, ('127.0.0.1', 11435)))
        guard('socket.connect', (None, ('127.0.0.1', 5432)))
        guard('socket.connect', (None, '/run/localai.sock'))
        for event, args in [
            ('socket.connect', (None, ('127.0.0.1', 6000))),
            ('socket.connect', (None, ('10.2.1.2', 11435))),
            ('socket.sendto', (None, ('192.0.2.1', 53))),
            ('socket.getaddrinfo', ('example.invalid', 443)),
            ('socket.gethostbyname', (b'example.invalid',)),
        ]:
            with self.assertRaises(PermissionError):
                guard(event, args)
        self.assertEqual((guard.connections, guard.blocked), (2, 5))


class TestModelPolicy(unittest.TestCase):
    def setUp(self):
        def item(name, size, *capabilities, loaded=False):
            return {
                'id': name,
                'loaded': loaded,
                'ollama': {'size': size, 'capabilities': ['completion', *capabilities]},
            }

        self.pool = [
            item('small:1b', 10),
            item('warm:2b', 20, loaded=True),
            item('local-coder:7b', 70),
            item('vision:8b', 80, 'vision'),
            item('reasoning:5b', 50, 'thinking'),
        ]

    def test_auto(self):
        prompts = [
            ('hello', 'warm:2b'),
            ('Write Python code', 'local-coder:7b'),
            ('Calculate the integral of x', 'reasoning:5b'),
        ]
        for prompt, expected in prompts:
            chosen, info = models.choose(self.pool, {'user_message': {'content': prompt}})
            self.assertEqual(chosen, expected)
            self.assertTrue(info['reason'])
        photo = {'user_message': {'files': [{'type': 'image'}]}}
        self.assertEqual(models.choose(self.pool, photo)[0], 'vision:8b')
        self.assertEqual(
            models.choose(self.pool, {'messages': [{'role': 'user', 'content': [{'type': 'image_url'}]}]})[0],
            'vision:8b',
        )
        with self.assertRaises(HTTPException):
            models.choose(self.pool[:2], photo)
        self.assertEqual(models.choose(self.pool[:1], {'user_message': {'content': 'python'}})[0], 'small:1b')
        self.assertIsNone(models.auto_descriptor([]))

    def test_model_caps(self):
        payload = {
            'tools': ['tool'],
            'keep_alive': -1,
            'think': True,
            'options': {'num_ctx': 100000, 'num_predict': -1, 'num_thread': 999, 'temperature': 0},
        }
        models.constrain(payload, ['completion'])
        self.assertEqual(payload['keep_alive'], models.IDLE)
        self.assertNotIn('tools', payload)
        self.assertNotIn('think', payload)
        self.assertEqual(
            payload['options'], {'num_ctx': models.CONTEXT, 'num_predict': models.OUTPUT, 'temperature': 0}
        )
        with self.assertRaises(HTTPException):
            models.constrain({'messages': [{'images': ['test']}]}, [])
        self.assertFalse(models.local_tag({'model': 'local:cloud'}))
        self.assertFalse(models.local_tag({'model': 'named-local', 'remote_host': 'cloud.invalid'}))

    def test_validated_model_options(self):
        payload = {'options': {'seed': 42, 'stop': 'END', 'top_p': 0.7, 'repeat_last_n': 99999}}
        models.constrain(payload, ['completion'])
        self.assertEqual(payload['options']['stop'], ['END'])
        self.assertEqual(payload['options']['repeat_last_n'], models.CONTEXT)
        self.assertEqual(payload['options']['top_p'], 0.7)
        for invalid in (
            'invalid', [], {'seed': True}, {'top_k': 4.5}, {'min_p': float('nan')},
            {'temperature': float('inf')}, {'stop': [1]}, {'stop': ['x' * 1025]},
        ):
            with self.subTest(options=invalid), self.assertRaises(HTTPException) as error:
                models.constrain({'options': invalid}, ['completion'])
            self.assertEqual(error.exception.status_code, 400)

    def test_local_alias_allowed_only_with_manifest(self):
        def respond(req):
            payload = {'models': [{'model': 'alias:latest', 'digest': '123', 'size': 20}]}
            if req.url.path == '/api/show':
                payload = {'capabilities': ['completion'], 'remote_model': 'other'}
            self.assertIn(req.url.path, ['/api/show', '/api/tags'])
            return httpx.Response(200, json=payload)

        async def check():
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(respond), base_url='http://127.0.0.1:40000'
            ) as client:
                for name in ('alias', 'unknown'):
                    with self.assertRaises(HTTPException):
                        await models.installed(client, name, 'completion')

        asyncio.run(check())


class TestQueue(unittest.IsolatedAsyncioTestCase):
    async def test_memory_policy(self):
        queue = models.InferenceQueue()
        with patch.object(models, 'queue', queue), patch.object(models, 'IDLE', 90):
            release = await queue.enter('member')
            with self.assertRaises(HTTPException) as busy:
                queue.set_release_after_reply(True)
            self.assertEqual(busy.exception.status_code, 409)
            self.assertEqual(queue.keep_alive, 90)
            release()
            queue.set_release_after_reply(True)
            payload = {'keep_alive': 900}
            models.constrain(payload, ['completion'])
            self.assertEqual(payload['keep_alive'], 0)
            queue.set_release_after_reply(False)
            self.assertEqual(queue.keep_alive, 90)
        with patch.object(models, 'IDLE', 0):
            with self.assertRaises(HTTPException):
                queue.set_release_after_reply(False)
            self.assertEqual(queue.keep_alive, 0)

    async def test_exclusive_and_cancelled(self):
        q = models.InferenceQueue()
        release = await q.enter('a')
        queued = asyncio.create_task(q.enter('b'))
        await asyncio.sleep(0)
        self.assertFalse(queued.done())
        self.assertEqual(q.status()['waiting'], 1)
        with self.assertRaises(HTTPException) as denied:
            await q.enter('admin', maintenance=True)
        self.assertEqual(denied.exception.status_code, 409)
        queued.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await queued
        self.assertEqual(q.pending, 1)
        release()
        release()
        self.assertFalse(q.status()['active'])
        self.assertFalse(q.pending)
        (await q.enter('admin', maintenance=True))()

    async def test_per_user_quota(self):
        q = models.InferenceQueue()
        release = await q.enter('one')
        tasks = [asyncio.create_task(q.enter('one')) for _ in range(2)]
        await asyncio.sleep(0)
        with self.assertRaises(HTTPException) as denied:
            await q.enter('one')
        self.assertEqual(denied.exception.status_code, 429)
        release()
        for task in tasks:
            (await task)()
        self.assertFalse(q.pending)
