"""End-to-end offline smoke test with a private server, local weights and synthetic data.

Run after building the UI. This never installs models or contacts the normal Ollama
daemon. The server, accounts, keys, test input, logs and database are temporary.
"""

import argparse
import base64
import csv
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
CHAT = os.getenv('LOCALAI_TEST_MODEL', 'smollm2:1.7b')
PASSWORD = secrets.token_urlsafe(18)
ADMIN = {'name': 'Test Operator', 'email': 'operator@example.com', 'password': PASSWORD}
MEMBER = {'name': 'Test Member', 'email': 'member@example.com', 'password': PASSWORD, 'role': 'user'}


PRIVATE_VALUES = (
    PASSWORD,
    'Private system example',
    'Remember the test code ROSE',
    'Pump 402 test sheet.',
    'Local table 85c1',
    'Private history turn',
    'Local test collection',
    'operator@example.com',
    'member@example.com',
)


def check_private_logs(output):
    if any(value in output for value in PRIVATE_VALUES):
        raise AssertionError('Synthetic private data appeared in diagnostic output.')


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@contextmanager
def server(root, extra=None, *, tls=False, gateway=False, expect_no_admin=False):
    web, ollama = port(), port()
    assert web != ollama
    base = ('https' if tls else 'http') + f'://127.0.0.1:{web}'
    if tls:
        create_cert(root)
    data = root / 'data'
    env = {
        **os.environ,
        'PYTHON_DOTENV_DISABLED': '1',
        'HOST': '127.0.0.1',
        'PORT': str(web),
        'LOCALAI_MANAGE_OLLAMA': 'true',
        'LOCALAI_OLLAMA_PORT': str(ollama),
        'LOCALAI_SITE_ORIGIN': '',
        'LOCALAI_CONTEXT_LIMIT': '4096',
        'LOCALAI_OUTPUT_LIMIT': '256',
        'LOCALAI_KEEP_ALIVE': '90',
        'WEBUI_SECRET_KEY': '',
        'WEBUI_JWT_SECRET_KEY': '',
        'HF_HOME': str(root / 'hf'),
        'STATIC_DIR': str(root / 'static'),
        'DATA_DIR': str(data),
        'DATABASE_URL': f'sqlite:///{data}/webui.db',
        'VECTOR_DB': 'chroma',
        'STORAGE_PROVIDER': 'local',
        'FRONTEND_BUILD_DIR': str(ROOT / 'build'),
        'RAG_EMBEDDING_MODEL': 'nomic-embed-text',
        'OLLAMA_BASE_URL': f'http://127.0.0.1:{ollama}',
        'LOCALAI_SOCKET': str(root / 'app.sock') if gateway else '',
        **(extra or {}),
    }
    if tls:
        env.update(
            LOCALAI_SITE_ORIGIN=f'https://chat.intra:{web}',
            LOCALAI_TLS_CERT=str(root / 'cert.pem'),
            LOCALAI_TLS_KEY=str(root / 'key.pem'),
        )
    relay = None
    log = root / 'test.log'
    with log.open('w') as output:
        process = subprocess.Popen(
            (
                ['sh', 'start.sh']
                if os.name == 'posix' and (BACKEND / '.venv/bin/python').is_file()
                else [sys.executable, '-u', '-m', 'open_webui.serve_local']
            ),
            env=env,
            cwd=BACKEND,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            if gateway:
                relay = subprocess.Popen(
                    [sys.executable, '-I', '-B', 'socket_gateway.py'],
                    cwd=BACKEND,
                    env=env,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                )
            verify = str(root / 'cert.pem') if tls else True
            with httpx.Client(base_url=base, trust_env=False, timeout=2, verify=verify) as probe:
                for _ in range(240):
                    if process.poll() is not None:
                        if (
                            expect_no_admin
                            and tls
                            and 'Create the administrator on loopback before enabling LAN access.'
                            in log.read_text(errors='replace')
                        ):
                            yield None
                            return
                        raise RuntimeError('Temporary server exited.')
                    try:
                        if probe.get('/health').is_success:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.5)
                else:
                    raise TimeoutError('Temporary server did not become ready.')
            yield base
            check_private_logs(log.read_text(errors='replace'))
            print('PASS no test passwords, emails, prompts or document markers in service logs')
        except BaseException:
            lines = log.read_text(errors='replace').splitlines()
            filtered = [
                line for line in lines if 'level=INFO' not in line and not line.startswith(('[GIN]', 'slot ', 'srv '))
            ]
            print(('\n'.join(filtered)[-1100:]).replace(PASSWORD, '[test password]'))
            raise
        finally:
            if relay and relay.poll() is None:
                relay.terminate()
                relay.wait(timeout=10)
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=45)
            with socket.socket() as sock:
                assert sock.connect_ex(('127.0.0.1', ollama)) != 0, 'Private model server was left running.'


@contextmanager
def compose_server():
    """Use only staged images. Never attach to a running project or reuse a database."""
    project = 'localai-test-' + secrets.token_hex(6)
    web = port()
    base = f'http://127.0.0.1:{web}'
    env = {
        **os.environ,
        'OPEN_WEBUI_PORT': str(web),
        'OLLAMA_MODELS': str(Path(os.environ.get('OLLAMA_MODELS', '~/.ollama/models')).expanduser().resolve()),
        'LOCALAI_KEEP_ALIVE': '90',
        'LOCALAI_CONTEXT_LIMIT': '4096',
        'LOCALAI_OUTPUT_LIMIT': '256',
        'RAG_EMBEDDING_MODEL': 'nomic-embed-text',
    }
    command = ['docker', 'compose', '-f', 'docker-compose.yaml', '--env-file', os.devnull, '-p', project]

    def compose(*args, check=True):
        return subprocess.run(
            [*command, *args], env=env, cwd=ROOT, check=check, capture_output=True, text=True, timeout=240
        )

    def inspect(service):
        cid = compose('ps', '-q', service).stdout.strip()
        return json.loads(subprocess.check_output(['docker', 'inspect', cid]))[0]

    assert not compose('ps', '-aq').stdout.strip()
    try:
        result = compose('up', '--no-build', '--pull', 'never', '-d', '--wait', '--wait-timeout', '150', check=False)
        if result.returncode:
            raise RuntimeError(result.stderr[-600:])
        ollama, app, relay = (inspect(s) for s in ('ollama', 'open-webui', 'gateway'))
        assert ollama['HostConfig']['NetworkMode'] == 'none'
        assert app['HostConfig']['NetworkMode'] == 'container:' + ollama['Id']
        assert not app['HostConfig']['PortBindings'] and not ollama['HostConfig']['PortBindings']
        assert all(c['HostConfig']['ReadonlyRootfs'] for c in [ollama, app, relay])
        assert relay['Config']['User'] == app['Config']['User'] == '10001:10001'
        assert all(not c['HostConfig']['Privileged'] for c in (ollama, app, relay))
        assert relay['HostConfig']['PortBindings']['8080/tcp'][0]['HostIp'] == '127.0.0.1'
        assert all(not m['RW'] and m['Destination'] == '/run/localai' for m in relay['Mounts'])
        assert all(not m['RW'] for m in ollama['Mounts'] if m['Destination'] == '/models')
        # Linux can include DOWN tunnel devices even in a network_mode:none namespace.
        check_interfaces = '''
from pathlib import Path
assert not Path('/proc/net/route').read_text().splitlines()[1:]
print([dev.name for dev in Path('/sys/class/net').iterdir() if dev.is_dir() and int((dev / 'flags').read_text(), 16) & 1])
'''
        interfaces = compose('exec', '-T', 'open-webui', 'python', '-c', check_interfaces).stdout
        assert interfaces.strip() == "['lo']", interfaces
        for _ in range(40):
            try:
                if httpx.get(base + '/health', trust_env=False, timeout=1).is_success:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        else:
            raise RuntimeError('Gateway not reachable over loopback.')
        print('PASS isolated Docker interfaces, read-only filesystems and loopback ingress')
        yield base
        check_private_logs(compose('logs', '--no-log-prefix').stdout)
        print('PASS no synthetic private markers in Docker logs')
    except BaseException:
        for service in ('ollama', 'open-webui', 'gateway'):
            log = compose('logs', '--tail', '12', '--no-log-prefix', service, check=False).stdout
            print(service, log[-850:].replace(PASSWORD, '[test password]'))
        raise
    finally:
        # Only the unique, ephemeral project created above is removed.
        compose('down', '--volumes', '--timeout', '15')


def expect(response, status=200):
    assert response.status_code == status, (response.request.url.path, response.status_code, response.text[:250])
    return response.json()


def scan_image(fmt='PNG'):
    font = ImageFont.truetype(str(BACKEND / 'open_webui/static/fonts/NotoSans-Regular.ttf'), 56)
    image = Image.new('RGB', (900, 320), color='white')
    ImageDraw.Draw(image).multiline_text(
        (40, 24), 'Inspection report\nPump 402\nDate 2026', fill='black', font=font, spacing=15
    )
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def create_cert(root):
    from datetime import datetime, timedelta, timezone
    from ipaddress import ip_address
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, 'chat.intra')])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=2))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName('chat.intra'), x509.IPAddress(ip_address('127.0.0.1'))]), False
        )
        .sign(key, hashes.SHA256())
    )
    (root / 'key.pem').write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    (root / 'cert.pem').write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def stage_legacy_settings(root):
    """Simulate upgrading a database with online features previously enabled."""
    import sqlite3

    settings = {
        'direct.enable': True,
        'oauth.enable': True,
        'web.search.enable': True,
        'openai.enable': True,
        'ui.enable_signup': True,
        'ui.enable_community_sharing': True,
        'auth.enable_api_keys': True,
        'ui.enable_user_webhooks': True,
        'task.autocomplete.enable': True,
        'code_execution.engine': 'jupyter',
        'rag.ollama.base_url': 'https://remote.invalid/',
        'ollama.base_urls': ['https://remote.invalid/'],
        'tool_server.connections': [{'url': 'https://remote.invalid/'}],
    }
    connection = sqlite3.connect(root / 'data' / 'webui.db')
    with connection:
        connection.executemany(
            'INSERT OR REPLACE INTO config (key,value,updated_at) VALUES (?,?,?)',
            [(key, json.dumps(value), int(time.time())) for key, value in settings.items()],
        )
    connection.close()


def test_tls(base, root):
    import ssl

    origin = base.replace('127.0.0.1', 'chat.intra')
    with httpx.Client(
        base_url=base, trust_env=False, verify=ssl.create_default_context(cafile=str(root / 'cert.pem'))
    ) as c:
        expect(c.get('/api/config'), 403)
        c.headers.update({'host': origin.split('//')[1], 'origin': origin})
        expect(c.post('/api/v1/auths/signup', json=MEMBER), 403)
        response = c.post('/api/v1/auths/signin', json=ADMIN)
        expect(response)
        cookies = response.headers['set-cookie'].lower()
        assert 'secure' in cookies and 'httponly' in cookies and 'samesite=strict' in cookies, cookies.split(';')[1:]
        config = expect(c.get('/api/config'))
        assert 'remote.invalid' not in str(config)
        for feature in (
            'enable_api_keys',
            'enable_community_sharing',
            'enable_direct_connections',
            'enable_signup',
            'enable_web_search',
            'enable_autocomplete_generation',
            'enable_user_webhooks',
        ):
            assert not config['features'].get(feature), feature
        assert expect(c.get('/api/models/local'))['lan']
        expect(c.post('/api/models/load', json={'model': CHAT}))

        def loaded():
            return next(m['loaded'] for m in expect(c.get('/api/models/local'))['models'] if m['id'] == CHAT)

        assert loaded()
        for _ in range(24):
            time.sleep(0.5)
            if not loaded():
                break
        else:
            raise AssertionError('Idle model was not released.')
        assert not expect(c.get('/api/v1/network/audit'))['blocked_attempts']
        print('PASS legacy integration settings ignored and actual idle timeout released memory')
        expect(c.get('/api/config', headers={'origin': 'https://other.invalid'}), 403)
        print('PASS TLS, exact LAN origin, blocked LAN bootstrap and secure session cookies')


def test_concurrent(admin, member, body):
    # Interrupt an active stream after queuing a different account. The next
    # response must complete, without either user's job leaking its slot.
    prompt = 'Write 100 numbered lines explaining how to grow tomatoes in a garden.'
    long_job = {
        **body,
        'messages': [{'role': 'user', 'content': prompt}],
        'stream': True,
        'params': {'num_predict': 256, 'temperature': 0},
    }
    with ThreadPoolExecutor(1) as pool:
        with member.stream('POST', '/api/chat/completions', json=long_job) as response:
            assert response.status_code == 200
            chunks = response.iter_lines()
            assert next(chunks)
            expect(admin.post('/api/models/unload', json={'model': CHAT}), 409)
            expect(admin.post('/api/models/memory', json={'release_after_reply': True}), 409)
            other = pool.submit(admin.post, '/api/chat/completions', json=body)
            for _ in range(20):
                state = expect(admin.get('/api/models/local'))['queue']
                if state['waiting'] == 1:
                    break
                time.sleep(0.05)
            else:
                raise AssertionError(('Second request did not queue', state))
        answer = expect(other.result(timeout=40))
        assert answer['choices'][0]['message']['content'].strip()
        assert not expect(admin.get('/api/models/local'))['queue']['active']
    print('PASS two signed-in clients, queued inference, unload refusal and cancelled stream recovery')


def test_vision(admin, model):
    prompt = 'Read the image. What number follows the word Pump? Answer with just the number.'
    data = base64.b64encode(scan_image()).decode('ascii')
    parts = [
        {'type': 'text', 'text': prompt},
        {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + data}},
    ]
    expect(admin.post('/api/models/load', json={'model': model}))
    response = expect(
        admin.post(
            '/api/chat/completions',
            json={
                'model': 'local-auto',
                'messages': [{'role': 'user', 'content': parts}],
                'stream': False,
                'params': {'temperature': 0, 'think': False},
            },
        )
    )
    assert response['selected_model_id'] == model
    answer = response['choices'][0]['message']['content']
    assert '402' in answer, ('Vision answer', answer[:200])
    expect(admin.post('/api/models/unload', json={'model': model}))
    print('PASS switching weights and Auto vision routing with a real image', model)


def test_sessions(base, member):
    import socketio
    from threading import Event

    with httpx.Client(base_url=base, timeout=15, trust_env=False) as tab:
        session = expect(tab.post('/api/v1/auths/signin', json=MEMBER))
        hint = session['token']
        token = tab.cookies.get('token')
        assert hint.startswith('local-') and token not in str(session)
        headers = {'Authorization': 'Bearer ' + hint}
        assert expect(tab.get('/api/v1/auths/', headers=headers))['token'] == hint
        expect(member.get('/api/v1/auths/', headers=headers), 401)
        closed = Event()
        sock = socketio.Client(reconnection=False)
        sock.on('disconnect', lambda *args: closed.set())
        try:
            sock.connect(
                base,
                transports=['websocket'],
                socketio_path='ws/socket.io',
                auth={'token': hint},
                headers={'Cookie': 'token=' + token},
                wait_timeout=5,
            )
            joined = sock.call('user-join', {'auth': {'token': hint}}, timeout=5)
            assert joined['id'] == session['id']
            expect(tab.post('/api/v1/auths/signout', headers=headers))
            assert closed.wait(5), 'The signed-out socket stayed open'
        finally:
            sock.disconnect()
        expect(tab.get('/api/v1/auths/', headers={'Cookie': 'token=' + token}), 401)
        expect(tab.get('/api/v1/auths/', headers=headers), 401)
        expect(member.get('/api/v1/auths/'))
        expect(tab.post('/api/v1/auths/signin', json=MEMBER))
        expect(
            tab.post(
                '/api/v1/auths/update/password', json={'password': PASSWORD, 'new_password': secrets.token_urlsafe(24)}
            )
        )
        expect(member.get('/api/v1/auths/'), 401)
        expect(tab.get('/api/v1/auths/'), 401)
    print('PASS cookie binding, socket disconnect, logout replay denial and password reset across sessions')


def test_storage(admin, member):
    root = '/api/v1/files/'
    content = b'<h1>Local test page</h1>'

    def upload(meta):
        return member.post(
            root + '?process=false',
            data={'metadata': json.dumps(meta)},
            files={'file': ('demo.html', content, 'text/html')},
        )

    expect(upload(['invalid']), 400)
    file = expect(upload({'file_hash': 'client-hash', 'secret': 'sample-private-setting'}))
    assert 'path' not in file and 'sample-private-setting' not in str(file)
    assert file['meta']['file_hash'] == hashlib.sha256(content).hexdigest()
    path = root + file['id']
    assert admin.get(path).status_code in (403, 404)
    assert admin.post(path + '/rename', json={'filename': 'other.html'}).status_code in (403, 404)
    for suffix in ('/content', '/content/html', '/content/demo.html'):
        download = member.get(path + suffix)
        assert download.status_code == 200 and download.content == content
        assert download.headers['content-disposition'].startswith('attachment')
        assert download.headers['content-type'] == 'application/octet-stream'
    expect(member.post(path + '/rename', json={'filename': 'invalid\\'}), 400)
    renamed = expect(member.post(path + '/rename', json={'filename': 'review.html'}))
    assert renamed['filename'] == 'review.html' and 'path' not in renamed
    assert all('path' not in f for f in expect(member.get(root))['items'])
    expect(member.delete(path))
    expect(member.get(path), 404)
    print('PASS private upload metadata, checksums, download-only HTML, rename and removal')


def test_documents(admin, member):
    """Round-trip local exports and test granting and withdrawing knowledge access."""

    def upload(owner, name, raw, mime):
        result = expect(
            owner.post('/api/v1/files/?process=true&process_in_background=false', files={'file': (name, raw, mime)})
        )
        record = expect(owner.get('/api/v1/files/' + result['id']))
        assert 'path' not in result and 'path' not in record
        assert record['meta']['file_hash'] == hashlib.sha256(raw).hexdigest()
        assert record['data']['status'] == 'completed', (name, record.get('data'))
        return record

    def query(client, collection, status=200):
        response = client.post(
            '/api/v1/retrieval/query/doc',
            json={
                'collection_name': collection,
                'query': 'Pump inspection',
                'hybrid': False,
            },
        )
        result = expect(response, status)
        if status == 200:
            assert '402' in str(result['documents']), (collection, result)

    pdf = member.post(
        '/api/v1/utils/pdf',
        json={
            'title': 'Inspection <example>',
            'messages': [
                {'role': 'user', 'content': [{'type': 'text', 'text': 'Inspection summary'}]},
                {'role': 'assistant', 'content': 'Pump 402 <img src="https://outside.invalid/sample.png">'},
            ],
        },
    )
    assert pdf.status_code == 200 and pdf.content.startswith(b'%PDF'), pdf.text[:160]
    record = upload(member, 'transcript.pdf', pdf.content, 'application/pdf')
    query(member, 'file-' + record['id'])
    print('PASS PDF transcript download and local text indexing')
    report = '# Test inspection\n\n| Item | Tag |\n|---|---|\n|Pump|402|\n|Valve|912|\n'
    for ext in ('docx', 'pptx', 'xlsx'):
        output = member.post('/api/v1/utils/export', json={'format': ext, 'content': report})
        assert output.status_code == 200, output.status_code
        record = upload(member, 'report.' + ext, output.content, output.headers['content-type'])
        query(member, 'file-' + record['id'])
        query(admin, 'file-' + record['id'], 403)
    record = upload(member, 'log.csv', b'Item,Tag\nPump,402\n', 'text/csv')
    query(member, 'file-' + record['id'])
    expect(
        member.post(
            '/api/v1/retrieval/query/doc', json={'collection_name': 'file-' + record['id'], 'query': 'tag', 'k': 100000}
        ),
        422,
    )
    print('PASS Office exports uploaded and searched, CSV, private indexes and query limits')

    record = upload(admin, 'inspection.pdf', scan_image('PDF'), 'application/pdf')
    query(admin, 'file-' + record['id'])
    base = '/api/v1/knowledge/'
    knowledge = expect(
        admin.post(
            base + 'create',
            json={'name': 'Local test collection', 'description': 'Synthetic only', 'access_grants': []},
        )
    )
    key = knowledge['id']
    expect(admin.post(base + key + '/file/add', json={'file_id': record['id']}))
    query(admin, key)
    query(member, key, 403)
    # A denied attempt to add one's own file to another collection must not
    # invalidate that user's original file, index or status.
    local_record = upload(member, 'sample.txt', b'Pump 402 test sheet.', 'text/plain')
    expect(
        member.post('/api/v1/retrieval/process/file', json={'collection_name': key, 'file_id': local_record['id']}), 403
    )
    still_valid = expect(member.get('/api/v1/files/' + local_record['id']))
    assert still_valid['data']['status'] == 'completed' and still_valid['hash'] == local_record['hash']
    query(member, 'file-' + local_record['id'])
    uid = expect(member.get('/api/v1/auths/'))['id']
    acl = [{'principal_type': 'user', 'principal_id': uid, 'permission': 'read'}]
    expect(admin.post(base + key + '/access/update', json={'access_grants': acl}))
    query(member, key)
    assert member.get('/api/v1/files/' + record['id'] + '/content').status_code == 200
    assert member.delete('/api/v1/files/' + record['id']).status_code in {403, 404}
    expect(admin.post(base + key + '/access/update', json={'access_grants': []}))
    query(member, key, 403)
    assert member.get('/api/v1/files/' + record['id'] + '/content').status_code in {403, 404}
    print('PASS scanned PDF indexed, shared read-only knowledge, revocation and file isolation')


def test_permissions(admin, member):
    path = '/api/v1/users/default/permissions'
    defaults = expect(admin.get(path))
    defaults['features'].update(web_search=True, direct_tool_servers=True, code_interpreter=False)
    defaults['chat']['web_upload'] = True
    saved = expect(admin.post(path, json=defaults))
    assert not saved['features']['web_search'] and not saved['chat']['web_upload']
    assert not expect(admin.get(path))['features']['direct_tool_servers']
    assert not expect(member.get('/api/v1/users/permissions'))['features']['code_interpreter']
    group = {
        'name': 'Local operators',
        'description': 'Test permissions',
        'permissions': {
            'features': {'api_keys': True, 'code_interpreter': True, 'web_search': True},
            'chat': {'file_upload': True, 'stt': True},
        },
    }
    assert member.post('/api/v1/groups/create', json=group).status_code in {401, 403}
    created = expect(admin.post('/api/v1/groups/create', json=group))
    assert not created['permissions']['chat']['stt']
    route = '/api/v1/groups/id/' + created['id']
    uid = expect(member.get('/api/v1/auths/'))['id']
    expect(admin.post(route + '/users/add', json={'user_ids': [uid]}))
    for url in ('/api/v1/auths/', '/api/v1/users/permissions'):
        response = expect(member.get(url))
        flags = response.get('permissions', response)
        assert not any(flags['features'][key] for key in ('api_keys', 'direct_tool_servers', 'web_search'))
        assert not flags['chat']['stt'] and not flags['chat']['web_upload']
        assert flags['features']['code_interpreter'] and flags['chat']['file_upload']
    group['permissions']['features']['code_interpreter'] = False
    changed = expect(admin.post(route + '/update', json=group))
    assert not changed['permissions']['features']['api_keys']
    assert not expect(member.get('/api/v1/users/permissions'))['features']['code_interpreter']
    saved['features']['code_interpreter'] = True
    expect(admin.post(path, json=saved))
    print('PASS saved and effective group permissions, local grants and revocation')
    return uid, created['id']


def test_model_access(admin, member, uid, gid):
    share = '/api/models/share'
    group = {'type': 'group', 'id': gid}
    account = {'type': 'user', 'id': uid}

    def grant(target, shared=True, code=200):
        return expect(admin.post(share, json={'model': CHAT, 'shared': shared, 'target': target}), code)

    def visible():
        models = expect(member.get('/api/models'))['data']
        for model in models:
            info = model.get('info', {})
            assert not info.get('access_grants') and not info.get('params')
        return {m['id'] for m in models}

    for invalid, code in (
        (None, 422),
        ({'type': 'group', 'id': '*'}, 422),
        ({'type': 'group', 'id': 'missing'}, 404),
        ({'type': 'user', 'id': 'missing'}, 400),
    ):
        grant(invalid, code=code)
    expect(admin.post(share, json={'model': CHAT, 'shared': True, 'targets': [group]}), 422)
    assert not visible()
    assert member.post(share, json={'model': CHAT, 'shared': True, 'target': group}).status_code in {401, 403}
    grant(group)
    assert visible() == {'local-auto', CHAT}
    entry = next(m for m in expect(admin.get('/api/models/local'))['models'] if m['id'] == CHAT)
    assert entry['recipients'] == [group] and not entry['shared']
    assert all('recipients' not in m for m in expect(member.get('/api/models/local'))['models'])
    detail = expect(member.get('/api/v1/models/model', params={'id': CHAT}))
    assert not detail.get('access_grants')
    grant('all')
    grant('all', False)
    assert CHAT in visible()
    grant(account)
    grant(group, False)
    assert CHAT in visible()
    grant(account, False)
    assert not visible()
    print('PASS private model access by account and group, separate all-users grant and live revocation')


def test_api(base, vision=None):
    def client():
        return httpx.Client(base_url=base, timeout=180, trust_env=False, follow_redirects=False)

    with client() as admin, client() as member, client() as anonymous:
        config = expect(anonymous.get('/api/config'))
        assert config['features']['offline'] and config['onboarding']
        assert anonymous.get('/api/models').status_code in {401, 403}
        assert anonymous.get('/api/config', headers={'Host': 'unknown.invalid'}).status_code == 403
        assert anonymous.get('/api/config', headers={'Origin': 'https://other.invalid'}).status_code == 403
        assert 'frame-ancestors' in anonymous.get('/').headers['content-security-policy']
        assert "connect-src 'none'" in anonymous.get('/sandbox.html').headers['content-security-policy']
        # Two first-run clients race with the same synthetic setup credentials.
        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(c.post, '/api/v1/auths/signup', json=ADMIN) for c in (admin, anonymous)]
            results = [future.result() for future in attempts]
        assert sorted(r.status_code for r in results) == [200, 403]
        assert expect(next(r for r in results if r.status_code == 200))['role'] == 'admin'
        if results[1].is_success:
            expect(anonymous.post('/api/v1/auths/signout'))
            expect(admin.post('/api/v1/auths/signin', json=ADMIN))
        expect(anonymous.post('/api/v1/auths/signup', json=MEMBER), 403)
        suggestions = expect(admin.get('/api/config'))['default_prompt_suggestions']
        assert any('Python' in item['title'][0] for item in suggestions)
        assert not expect(admin.post('/api/v1/auths/add', json=MEMBER))['token']
        assert expect(member.post('/api/v1/auths/signin', json=MEMBER))['role'] == 'user'
        for path in (
            '/ollama/api/pull',
            '/ollama/api/chat',
            '/openai/chat/completions',
            '/api/v1/retrieval/process/web',
            '/api/message',
            '/api/v1/messages',
            '/api/chat/actions/example',
            '/api/v1/tools/create',
            '/api/v1/functions/create',
            '/api/v1/configs/import',
            '/api/v1/terminals',
        ):
            expect(admin.post(path, json={}), 403)
        for path in (
            '/api/v1/tools/id/test/valves',
            '/api/v1/retrieval/embedding',
            '/api/v1/configs/code_execution',
            '/api/v1/chats/all/db',
            '/api/v1/chats/stats/export',
            '/api/version/updates',
        ):
            expect(admin.get(path), 403)
        print('PASS first-admin bootstrap, closed signup, authenticated users, origin and API restrictions')

        uid, gid = test_permissions(admin, member)
        test_model_access(admin, member, uid, gid)
        models = expect(admin.get('/api/models'))['data']
        ids = [m['id'] for m in models]
        assert CHAT in ids and 'local-auto' in ids and not any('embed' in name for name in ids), ids
        assert not expect(member.get('/api/models'))['data']
        body = {
            'model': CHAT,
            'messages': [{'role': 'user', 'content': 'Reply with just the word hello.'}],
            'stream': False,
            'params': {'num_predict': 24, 'temperature': 0},
        }
        expect(member.post('/api/chat/completions', json=body), 404)
        for action in ('share', 'load', 'unload'):
            assert member.post('/api/models/' + action, json={'model': CHAT, 'shared': True}).status_code in {401, 403}
        expect(admin.post('/api/models/share', json={'model': CHAT, 'shared': True}))
        assert {m['id'] for m in expect(member.get('/api/models'))['data']} == {'local-auto', CHAT}
        status = expect(admin.get('/api/models/local'))
        assert next(m for m in status['models'] if m['id'] == CHAT)['shared']
        assert status['online'] and status['ocr_files'] and status['embedding']['available']
        assert not {'audit', 'embedding'} & set(expect(member.get('/api/models/local')))
        assert member.get('/api/v1/network/audit').status_code in {401, 403}
        expect(
            member.post(
                '/api/chat/completions',
                json={
                    **body,
                    'message_ids': [
                        {'model_id': CHAT, 'message_id': 'first'},
                        {'model_id': 'unavailable', 'message_id': 'second'},
                    ],
                },
            ),
            404,
        )
        print('PASS private inventory, admin sharing, multi-model access check and user restrictions')

        expect(admin.post('/api/models/load', json={'model': CHAT}))
        assert expect(member.get('/api/models/local'))['models'][0]['loaded']
        response = expect(member.post('/api/chat/completions', json={**body, 'model': 'local-auto'}))
        assert response['choices'][0]['message']['content'].strip() and response['selected_model_id'] == CHAT
        with member.stream('POST', '/api/chat/completions', json={**body, 'stream': True}) as stream:
            lines = list(stream.iter_lines())
            assert stream.status_code == 200 and any('"content"' in line for line in lines), lines[:3]
        test_concurrent(admin, member, body)
        expect(admin.post('/api/models/unload', json={'model': CHAT}))
        for _ in range(20):
            if not expect(member.get('/api/models/local'))['models'][0]['loaded']:
                break
            time.sleep(0.5)
        else:
            raise AssertionError('Ollama did not release the test model.')
        print('PASS real load, Auto and streaming chat, memory release verified with Ollama')

        memory = '/api/models/memory'
        assert member.post(memory, json={'release_after_reply': True}).status_code in {401, 403}
        expect(admin.post(memory, json={'release_after_reply': 'yes'}), 422)
        expect(admin.post(memory, json={'release_after_reply': False, 'keep_alive': 900}), 422)
        assert status['default_keep_alive'] == status['keep_alive'] > 0
        assert expect(admin.post(memory, json={'release_after_reply': True}))['keep_alive'] == 0
        user_status = expect(member.get('/api/models/local'))
        assert 'default_keep_alive' not in user_status and user_status['keep_alive'] == 0
        response = expect(member.post('/api/chat/completions', json=body))
        assert response['choices'][0]['message']['content'].strip()
        for _ in range(30):
            if not expect(member.get('/api/models/local'))['models'][0]['loaded']:
                break
            time.sleep(0.5)
        else:
            raise AssertionError('Memory saver did not release the model after a member reply.')
        restored = expect(admin.post(memory, json={'release_after_reply': False}))
        assert restored['keep_alive'] == status['default_keep_alive']
        print('PASS admin-only memory saver released real weights after a member reply and restored the idle timeout')

        if vision:
            test_vision(admin, vision)

        for ext, mime in [('png', 'image/png'), ('pdf', 'application/pdf')]:
            scanned = expect(
                member.post('/api/v1/files/scan', files={'file': ('sample.' + ext, scan_image(ext.upper()), mime)})
            )
            assert scanned['ocr_pages'] == 1 and '402' in scanned['text'], scanned
        print('PASS OCR for an image and scanned PDF')

        chat = expect(
            member.post(
                '/api/v1/chats/new',
                json={
                    'chat': {'title': 'Test private', 'models': [CHAT], 'history': {'messages': {}, 'currentId': None}}
                },
            )
        )
        assert admin.get('/api/v1/chats/' + chat['id']).status_code in {401, 403, 404}
        upload = expect(
            member.post(
                '/api/v1/files/?process=true&process_in_background=false',
                files={'file': ('report.txt', b'The inspection code is 402.', 'text/plain')},
            )
        )
        lookup = {'collection_name': 'file-' + upload['id'], 'query': 'inspection code', 'hybrid': False}
        expect(admin.post('/api/v1/auths/add', json={**MEMBER, 'email': 'second@example.com'}))
        second = expect(
            anonymous.post('/api/v1/auths/signin', json={'email': 'second@example.com', 'password': PASSWORD})
        )
        prefs = {
            'ui': {
                'system': 'Private system example',
                'toolServers': [{'url': 'https://outside.invalid/'}],
                'directConnections': {'API_KEY': 'demonstration'},
                'notifications': {'webhook_url': 'test'},
            }
        }
        saved = expect(anonymous.post('/api/v1/users/user/settings/update', json=prefs))['ui']
        assert (
            saved['system'] == prefs['ui']['system'] and 'directConnections' not in saved and 'toolServers' not in saved
        )
        for path in ('/api/v1/users/', '/api/v1/users/' + second['id']):
            directory = expect(admin.get(path))
            assert 'Private system example' not in str(directory) and 'settings' not in str(directory)
        print('PASS private preferences and account directory filtering')
        for other in (admin, anonymous):
            for suffix in ('', '/content', '/data/content'):
                assert other.get('/api/v1/files/' + upload['id'] + suffix).status_code in {401, 403, 404}
            expect(other.post('/api/v1/retrieval/query/doc', json=lookup), 403)
            assert other.get('/api/v1/chats/' + chat['id']).status_code in {401, 403, 404}
            assert other.delete('/api/v1/chats/' + chat['id']).status_code in {401, 403, 404}
        assert '402' in str(expect(member.post('/api/v1/retrieval/query/doc', json=lookup))['documents'])
        stored = expect(member.get('/api/v1/files/' + upload['id']))
        assert stored['data'].get('status') == 'completed', stored.get('data')

        def vision_part(url):
            return {'messages': [{'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': url}}]}]}

        for payload, status in [
            (vision_part(upload['id']), 404),
            (vision_part('https://outside.invalid/scan.png'), 400),
            ({'files': [{'type': 'url', 'url': 'https://outside.invalid/'}]}, 400),
            ({'files': [{'type': 'file', 'id': upload['id']}]}, 404),
            ({'files': [{'type': 'text', 'collection_name': 'file-' + upload['id']}]}, 400),
            ({'session_id': 'different-session'}, 403),
        ]:
            expect(admin.post('/api/chat/completions', json={**body, **payload}), status)
        print('PASS private chat and file ownership, local extraction, embeddings and attachment boundaries')
        test_storage(admin, member)
        test_documents(admin, member)
        expect(admin.post('/api/models/share', json={'model': CHAT, 'shared': False}))
        expect(member.post('/api/chat/completions', json=body), 404)
        assert not expect(member.get('/api/models'))['data']
        search = expect(admin.get('/api/models/local'))['embedding']
        assert search['loaded'], search
        expect(admin.post('/api/models/unload', json={'model': search['id']}))
        for _ in range(20):
            if not expect(admin.get('/api/models/local'))['embedding']['loaded']:
                break
            time.sleep(0.5)
        else:
            raise AssertionError('Search model remained loaded.')
        print('PASS search model status and memory release')
        updated = expect(admin.post('/api/v1/users/' + second['id'] + '/update', json={'role': 'pending'}))
        assert updated['role'] == 'pending' and 'settings' not in updated
        expect(anonymous.get('/api/v1/auths/'), 401)
        print('PASS role changes end existing sessions')
        test_sessions(base, member)
        audit = expect(admin.get('/api/v1/network/audit'))
        assert audit['blocked_attempts'] == 0 and audit['allowed_connections'] > 0, audit
        print('PASS grant revocation and no unexpected Python socket destinations', audit)


def browser_history(page, base, screenshot):
    """Check a paged conversation with two reply versions and a second model."""
    now = int(time.time())
    messages = []
    for n in range(18):
        item = {
            'id': f'line-{n}',
            'role': 'assistant' if n % 2 else 'user',
            'content': f'Private history turn {n}.',
            'timestamp': now - 18 + n,
            'parentId': f'line-{n-1}' if n else None,
            'childrenIds': [f'line-{n+1}'] if n < 17 else [],
        }
        if n % 2:
            item.update(model=CHAT, modelName=CHAT, modelIdx=0, done=True)
        else:
            item['models'] = [CHAT]
        messages.append(item)
    messages[16]['childrenIds'] += ['alternate', 'auto-answer']
    messages[16]['models'] = [CHAT, 'local-auto']
    messages[16]['content'] = 'Which color did I request? Say BLUE only.'
    messages[17]['content'] = 'First reply BLUE.'
    alternate = dict(messages[17], id='alternate', content='Second reply BLUE.')
    auto = dict(messages[17], id='auto-answer', model='local-auto', modelIdx=1,
                modelName='Auto', content='Automatic reply BLUE.')
    turns = {m['id']: m for m in [*messages, alternate, auto]}
    chat = page.request.post(base + '/api/v1/chats/new', data={'chat': {
        'title': 'History check', 'models': [CHAT], 'messages': messages,
        'timestamp': now * 1000, 'history': {'messages': turns, 'currentId': 'line-17'},
    }})
    assert chat.ok, chat.status
    chat_id = chat.json()['id']
    page.goto(base + '/c/' + chat_id, wait_until='domcontentloaded')
    page.get_by_text('First reply BLUE.', exact=True).first.wait_for()
    page.get_by_text('Automatic reply BLUE.', exact=True).first.wait_for()
    old = page.locator('#message-line-17')
    old.hover()
    old.get_by_role('button', name='Next message', exact=True).click()
    page.get_by_text('Second reply BLUE.', exact=True).first.wait_for()
    page.get_by_text('First reply BLUE.', exact=True).first.wait_for(state='hidden')
    active = page.locator('#message-line-16')
    active.hover()
    active.locator('button.edit-user-message-button').click()
    updated = 'Updated locally. Say BLUE only.'
    page.locator('#message-edit-line-16').fill(updated)
    url = base + '/api/v1/chats/' + chat_id
    with page.expect_response(lambda response: response.url == url and response.request.method == 'POST'
                              and updated in (response.request.post_data or '')) as saved:
        page.locator('#save-edit-message-button').click()
    assert saved.value.ok
    payload = saved.value.request.post_data_json['chat']
    assert len(payload['messages']) == 18
    assert payload['messages'][0]['id'] == 'line-0' and payload['messages'][-1]['id'] == 'alternate'
    assert set(payload['history']['messages']) == set(turns)
    page.reload(wait_until='domcontentloaded')
    page.get_by_text(updated, exact=True).first.wait_for()
    page.get_by_text('Second reply BLUE.', exact=True).first.wait_for()
    screenshot('chat-branches')
    print('PASS edit and reload preserved all 18 selected turns and two alternate replies')
    page.set_viewport_size({'width': 390, 'height': 844})
    # The tab row sits above the horizontally scrollable response container.
    tabs = page.locator('[id^="responses-container-"]').locator('..').locator('button[aria-pressed]')
    tabs.nth(1).click()
    page.get_by_text('Automatic reply BLUE.', exact=True).first.wait_for()
    page.get_by_text('Second reply BLUE.', exact=True).first.wait_for(state='hidden')
    screenshot('mobile-branches')
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    tabs.first.click()
    page.get_by_text('Second reply BLUE.', exact=True).first.wait_for()
    page.set_viewport_size({'width': 1366, 'height': 840})
    print('PASS mobile model tabs and alternate reply selection')
    merge = page.get_by_role('button', name='Merge Responses', exact=True)
    endpoint = base + '/api/v1/tasks/moa/completions'
    stop = page.get_by_role('button', name='Stop', exact=True)
    # Hold headers back to exercise Stop before a model has loaded.
    pending = []
    page.route(endpoint, lambda route: pending.append(route), times=1)
    with page.expect_request(endpoint):
        merge.click()
    stop.click()
    stop.wait_for(state='hidden')
    assert pending
    pending[0].abort()
    page.get_by_text('Merged Response', exact=True).first.wait_for(state='hidden')
    assert 'merged' not in page.request.get(url).json()['chat']['history']['messages']['alternate']
    print('PASS Stop before the first token left the original replies intact')

    with page.expect_response(endpoint, timeout=90000) as result:
        merge.click()
    assert result.value.ok, result.value.status
    assert result.value.request.post_data_json['responses'] == ['Second reply BLUE.', 'Automatic reply BLUE.']
    page.get_by_role('button', name='Stop', exact=True).wait_for(state='hidden', timeout=90000)
    for _ in range(50):
        latest = page.request.get(url).json()['chat']['history']['messages']['alternate']
        if latest.get('merged', {}).get('content', '').strip():
            break
        page.wait_for_timeout(150)
    else:
        raise AssertionError('The local model did not save the merged response.')
    page.reload(wait_until='domcontentloaded')
    page.get_by_text('Merged Response', exact=True).first.wait_for()
    screenshot('chat-merge')
    print('PASS real local merge used the selected alternatives and persisted after reload')
    # The app should keep a successful merge when the next stream ends in an error.
    page.route(endpoint, lambda route: route.fulfill(
        content_type='text/event-stream', body='data: {"error":"merge test"}\n\n'
    ), times=1)
    merge.click()
    page.get_by_text('Could not merge responses. Please try again.', exact=True).first.wait_for()
    stop.wait_for(state='hidden')
    page.get_by_text('Merged Response', exact=True).first.wait_for()
    assert page.request.get(url).json()['chat']['history']['messages']['alternate']['merged'] == latest['merged']
    print('PASS failed merge cleared the busy state and preserved the last saved result')


def browser_python(page, base):
    # Render a fixed assistant message so the button test does not depend on
    # the model obeying a code-format instruction.
    fence = chr(96) * 3
    code = """from pathlib import Path
inputs = list(Path('/mnt/uploads').glob('*.csv'))
total=6*7
if inputs:
    values = inputs[0].read_text().splitlines()[-1]
    if values == 'wait':
        while True:
            pass
    total = sum(int(n) for n in values.split(','))
Path('/mnt/output/total.txt').write_text(str(total))
print("Sandbox result", total)"""
    now = int(time.time())
    messages = [
        {
            'id': 'question',
            'role': 'user',
            'content': 'Compute six times seven.',
            'files': [{'id': 'test-file', 'type': 'file', 'name': 'cancel-example.txt', 'size': 12}],
            'models': [CHAT],
            'timestamp': now,
            'parentId': None,
            'childrenIds': ['answer'],
        },
        {
            'id': 'answer',
            'role': 'assistant',
            'content': (
                f'{fence}python\n{code}\n{fence}\n\n'
                '[External example](https://outside.invalid/test) '
                'Report **[2]** and [3#part]. Both [2,3]. Missing [99].\n\n'
                '| Name | Value |\n|---|---|\n| Local table 85c1 | =1+1 |\n| Café | -14 |'
            ),
            'model': CHAT,
            'modelName': CHAT,
            'modelIdx': 0,
            'done': True,
            'timestamp': now,
            'sources': [{
                'source': {'name': 'https://outside.invalid/saved', 'embed_url': 'https://outside.invalid/frame'},
                'document': ['Offline excerpt'],
                'metadata': [{'source': 'https://outside.invalid/saved', 'html': True}],
            }, {
                'source': {'name': 'report.pdf'},
                'document': ['First file excerpt', 'Second file excerpt'],
                'metadata': [
                    {'file_id': 'file-a', 'source': 'report.pdf'},
                    {'file_id': 'file-b', 'source': 'report.pdf'},
                ],
            }],
            'parentId': 'question',
            'childrenIds': [],
        },
    ]
    chat = page.request.post(
        base + '/api/v1/chats/new',
        data={
            'chat': {
                'title': 'Sandbox example',
                'models': [CHAT],
                'messages': messages,
                'timestamp': now * 1000,
                'history': {'messages': {m['id']: m for m in messages}, 'currentId': 'answer'},
            }
        },
    )
    assert chat.ok, chat.status
    # Only synthetic values are used here. Look at HTTP and socket messages without logging bodies.
    filename = 'browser-only-b951.csv'
    marker = 'selected-only-d73a'
    unexpected = []

    def check_transmission(payload):
        payload = payload.encode() if isinstance(payload, str) else (payload or b'')
        if filename.encode() in payload or marker.encode() in payload:
            unexpected.append('input')

    def check_http(request):
        check_transmission(request.url)
        check_transmission(request.post_data_buffer)

    def watch_socket(ws):
        ws.on('framesent', check_transmission)

    page.on('request', check_http)
    page.on('websocket', watch_socket)
    page.goto(base + '/c/' + chat.json()['id'], wait_until='domcontentloaded')
    page.get_by_text('External example', exact=True).first.wait_for()
    assert not page.locator('a[href*="outside.invalid"]').count()
    original = page.get_by_text('cancel-example.txt', exact=True).first
    original.wait_for()
    page.get_by_text('Compute six times seven.', exact=True).first.hover()
    page.locator('button.edit-user-message-button').first.click()
    original.hover()
    page.get_by_role('button', name='Remove File', exact=True).first.click()
    original.wait_for(state='hidden')
    page.locator('#close-edit-message-button').click()
    original.wait_for()
    saved = page.request.get(base + '/api/v1/chats/' + chat.json()['id']).json()['chat']
    assert saved['history']['messages']['question']['files'][0]['name'] == 'cancel-example.txt'
    print('PASS cancel restores the attachment and leaves the saved message unchanged')

    close_source = page.get_by_role('button', name='Close citation modal')
    for index, excerpt in enumerate(('First file excerpt', 'Second file excerpt')):
        page.get_by_role('button', name=f'View source: {index + 2} · report.pdf', exact=True).click()
        page.get_by_text(excerpt, exact=True).first.wait_for()
        close_source.click()
        close_source.wait_for(state='hidden')
    page.get_by_text('[99]', exact=True).first.wait_for()
    page.get_by_role('button', name='Toggle 2 sources').click()
    group = page.get_by_role('dialog', name='Sources')
    group.get_by_role('button', name='View source: 3 · report.pdf').click()
    page.get_by_text('Second file excerpt', exact=True).first.wait_for()
    close_source.click()
    close_source.wait_for(state='hidden')
    print('PASS inline and grouped citations distinguish same-name files and preserve missing references')

    page.get_by_text('Local table 85c1', exact=True).first.hover()
    with page.expect_download() as table:
        page.get_by_role('button', name='Export to CSV').first.click()
    with table.value.path().open(encoding='utf-8-sig', newline='') as exported:
        assert list(csv.reader(exported)) == [
            ['Name', 'Value'], ['Local table 85c1', "'=1+1"], ['Café', '-14']
        ]
    print('PASS local CSV export preserves text and signed numbers and quotes formula-like content')
    page.get_by_role('button', name='Toggle 3 sources').click()
    page.get_by_role('button', name='View source: https://outside.invalid/saved').click()
    page.get_by_text('Offline excerpt', exact=True).first.wait_for()
    assert not page.locator('a[href*="outside.invalid"], img[src*="google.com"], iframe[src*="outside.invalid"]').count()
    page.get_by_role('button', name='Close citation modal').click()
    print('PASS archived citations open locally with no remote links, embeds or icons')
    page.locator('button.run-code-button').first.click()
    page.get_by_text('Sandbox result 42', exact=True).first.wait_for(timeout=40000)
    with page.expect_download() as download:
        page.get_by_role('link', name='Download total.txt').first.click()
    assert download.value.path().read_bytes() == b'42'
    print('PASS chat Run button, sandbox stdout and a downloadable output file')
    packages = json.loads((ROOT / 'build/pyodide/offline.json').read_text())['packages']
    if 'black' in packages:
        editor = page.locator('.language-python .cm-content').first
        editor.press('Control+Shift+f')
        page.get_by_text('Code formatted successfully', exact=True).first.wait_for(timeout=40000)
        assert 'total = 6 * 7' in editor.inner_text()
        print('PASS local Python formatting in the focused browser editor')
    picker = page.locator('input[aria-label="Python input files"]').first
    run = page.locator('button.run-code-button').first
    remove = page.get_by_role('button', name='Remove ' + filename)
    source = {'name': filename, 'mimeType': 'text/csv', 'buffer': (marker + '\n13,34').encode()}
    picker.set_input_files(source)
    remove.wait_for()
    picker.set_input_files(source)
    page.get_by_text('Use different names for each file.').wait_for()
    run.click()
    page.get_by_text('Sandbox result 47', exact=True).first.wait_for(timeout=40000)
    with page.expect_download() as updated:
        page.get_by_role('link', name='Download total.txt').first.click()
    assert updated.value.path().read_bytes() == b'47'
    remove.click()
    picker.set_input_files({**source, 'buffer': b'wait'})
    run.click()
    page.locator('iframe[title="Local Python sandbox"]').wait_for(state='attached')
    page.get_by_role('button', name='Stop Python').click()
    page.get_by_text('Python stopped.', exact=True).first.wait_for()
    page.locator('iframe[title="Local Python sandbox"]').wait_for(state='detached')
    remove.click()
    run.click()
    page.get_by_text('Sandbox result 42', exact=True).first.wait_for(timeout=40000)
    assert not unexpected, 'Local-only Python input appeared in an outgoing message'
    page.remove_listener('request', check_http)
    page.remove_listener('websocket', watch_socket)
    print('PASS browser-only CSV, duplicate handling, Stop, removal and clean rerun')


def test_browser(base, root):
    import runpy
    from urllib.parse import urlsplit
    from playwright.sync_api import sync_playwright

    outside = []
    errors = []
    failed = []

    def serve(route):
        if not route.request.url.startswith(base + '/'):
            outside.append(urlsplit(route.request.url).hostname)
            return route.abort()
        route.continue_()

    def console(msg):
        if any(marker in msg.text for marker in PRIVATE_VALUES):
            errors.append('Synthetic private data appeared in browser diagnostics.')
            return
        if msg.type == 'error' and not msg.text.startswith('Failed to load resource'):
            errors.append(msg.text[:220])

    def diagnose(response):
        if response.status >= 400:
            failed.append((response.status, urlsplit(response.url).path))

    def observe(tab):
        tab.set_default_timeout(15000)
        tab.on('console', console)
        tab.on('pageerror', lambda exc: errors.append(str(exc)[:220]))
        tab.on('response', diagnose)
        tab.route('**/*', serve)

    def login(tab, email):
        tab.goto(base + '/auth', wait_until='domcontentloaded')
        tab.locator('#email').fill(email)
        tab.locator('#password').fill(PASSWORD)
        tab.locator('#password').press('Enter')
        tab.locator('#chat-input').wait_for()
        assert tab.evaluate("localStorage.token.startsWith('local-') && !document.cookie.includes('token=')")
        tab.wait_for_timeout(500)
        if tab.locator('.modal:visible').count():
            tab.keyboard.press('Escape')

    def screenshot(label):
        if path := os.getenv('LOCALAI_TEST_SCREENSHOTS'):
            page.screenshot(path=str(Path(path) / (label + '.png')), full_page=False)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True,
            channel=None if Path(playwright.chromium.executable_path).exists() else 'chrome',
        )
        page = browser.new_page(viewport={'width': 1366, 'height': 840})
        observe(page)
        try:
            login(page, ADMIN['email'])
            page.get_by_role('button', name='Local models', exact=True).click()
            row = page.get_by_role('checkbox', name=f'Share {CHAT} with all signed-in users')
            row.wait_for()
            page.wait_for_timeout(300)
            screenshot('local-models')
            saver = page.get_by_role('switch', name='Memory saver')
            saver.click()
            page.get_by_text('Release after each reply', exact=True).wait_for()
            assert saver.get_attribute('aria-checked') == 'true'
            screenshot('memory-saver')
            saver.click()
            page.get_by_text('Release after each reply', exact=True).wait_for(state='hidden')
            assert saver.get_attribute('aria-checked') == 'false'
            print('PASS memory saver in the administrator dialog')
            access = page.get_by_role('button', name='Manage access for ' + CHAT, exact=True)
            access.click()
            find = page.get_by_role('searchbox', name='Find an account or group')
            find.wait_for()
            for name in ('Local operators', 'Test Member'):
                find.fill(name)
                grant = page.get_by_role('button', name='Grant access to ' + name, exact=True)
                revoke = page.get_by_role('button', name='Revoke access for ' + name, exact=True)
                grant.click()
                revoke.wait_for()
                assert not row.is_checked()
                if name == 'Local operators':
                    find.clear()
                    screenshot('model-access')
                    page.set_viewport_size({'width': 390, 'height': 820})
                    revoke.scroll_into_view_if_needed()
                    assert page.locator('.modal:visible').evaluate('el => el.scrollWidth <= el.clientWidth + 1')
                    screenshot('mobile-access')
                    page.set_viewport_size({'width': 1366, 'height': 840})
                revoke.click()
                grant.wait_for()
            access.click()
            print('PASS account and group model access controls, search, mobile layout and live revocation')
            checks = page.locator('summary').filter(has_text='Server checks')
            checks.click()
            page.get_by_text('Python connections since startup', exact=False).first.wait_for()
            page.get_by_text('Ollama ready · OCR weights verified').wait_for()
            screenshot('server-checks')
            checks.click()
            row.check()
            row.wait_for()
            assert row.is_checked()
            page.get_by_role('button', name='Load ' + CHAT, exact=True).click()
            page.get_by_role('button', name='Unload ' + CHAT, exact=True).wait_for(timeout=90000)
            page.locator('.modal button').filter(has_text=CHAT).first.click()
            page.locator('#input-menu-button').click()
            with page.expect_file_chooser() as upload:
                page.get_by_text('Scan text (OCR)', exact=True).click()
            upload.value.set_files({'name': 'inspection.png', 'mimeType': 'image/png', 'buffer': scan_image()})
            area = page.get_by_label('Extracted text', exact=True)
            assert '402' in area.input_value()
            screenshot('scan')
            area.fill('Pump 402. The test code is BLUE.')
            page.get_by_role('button', name='Attach text', exact=True).click()
            page.locator('#chat-input').fill('What is the test code for Pump 402? Answer with the code only.')
            page.locator('#send-message-button').click()
            answer = page.locator('#response-content-container .markdown-prose').first
            answer.filter(has_text=re.compile(r'\S')).wait_for(timeout=90000)
            # CPU and GPU token rates differ. Wait for the completed stream.
            answer.filter(has_text=re.compile('blue', re.I)).wait_for(timeout=90000)
            page.get_by_role('button', name='Stop', exact=True).wait_for(state='hidden', timeout=90000)
            assert 'blue' in answer.inner_text().lower(), answer.inner_text()[:300]
            print('Browser reply:', page.locator('#response-content-container').first.inner_text()[:160])
            screenshot('reply')
            page.get_by_role('button', name='Download response', exact=True).first.click()
            with page.expect_download() as result:
                page.get_by_role('button', name='Word .docx').click()
            from docx import Document

            doc = Document(result.value.path())
            assert any('blue' in p.text.lower() for p in doc.paragraphs)
            print('PASS editable Word file downloaded from reviewed response')
            browser_history(page, base, screenshot)
            browser_python(page, base)
            screenshot('python')
            bundle = runpy.run_path(str(ROOT / 'scripts/test-sandbox.py'))['bundle']()
            page.evaluate("() => {" + bundle + " window.testHost = new local.PyodideSandboxHost(); }")
            result = page.evaluate("""() => new Promise(resolve => {
                testHost.onmessage = e => resolve(e.data);
                testHost.postMessage({id: 'browser', code: '6 * 7'});
            })""")
            assert result.get('result') == '42', result
            print('PASS real browser login, model controls, OCR review, chat and CSP sandbox')
            page.set_viewport_size({'width': 390, 'height': 844})
            page.get_by_role('button', name='Local models', exact=True).click()
            row.wait_for()
            page.wait_for_timeout(350)
            screenshot('mobile-models')
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.set_viewport_size({'width': 1366, 'height': 840})
            page.goto(base + '/admin', wait_until='domcontentloaded')
            page.get_by_text(MEMBER['email'], exact=True).first.wait_for()
            screenshot('accounts')
            username = 'browser@example.com'
            page.get_by_role('button', name='Add User', exact=True).click()
            dialog = page.locator('.modal:visible')
            dialog.get_by_label('Name', exact=True).fill('Browser Member')
            dialog.get_by_label('Role', exact=True).select_option('user')
            dialog.get_by_label('Email', exact=True).fill(username)
            dialog.locator('input[type="password"]').fill(PASSWORD)
            dialog.get_by_role('button', name='Save', exact=True).click()
            page.get_by_text(username, exact=True).first.wait_for()
            assert page.request.get(base + '/api/v1/auths/').json()['role'] == 'admin'
            print('PASS administrator list and account creation from the browser')

            administrator = page
            page = browser.new_context(viewport={'width': 1240, 'height': 800}).new_page()
            observe(page)
            login(page, username)
            assert not page.get_by_text('Sandbox example', exact=True).count()
            page.get_by_role('button', name='Local models', exact=True).click()
            modal = page.locator('.modal:visible')
            modal.get_by_text('Auto · local', exact=True).wait_for()
            page.wait_for_timeout(300)
            assert modal.locator('button[aria-pressed="true"]').first.inner_text().startswith('Auto')
            assert modal.locator('button[aria-pressed]').count() == 2
            assert not modal.get_by_role('checkbox').count()
            assert not modal.get_by_role('button', name=re.compile('^Manage access for ')).count()
            assert not modal.get_by_text('Server checks', exact=True).count()
            assert not modal.get_by_role('switch', name='Memory saver').count()
            assert not modal.get_by_role('button', name=re.compile('^(Un)?[Ll]oad ')).count()
            screenshot('member-models')
            page.get_by_role('button', name='Close local models').click()
            print('PASS regular account sees only Auto and the shared model, with no operator controls')
            requests = []

            def capture(req):
                if req.url.endswith('/api/chat/completions') and req.method == 'POST':
                    requests.append(req.post_data_json)

            page.on('request', capture)
            question = 'Remember the test code ROSE. Respond with just ROSE.'
            for n, prompt in enumerate((question, 'Which test code did I just give you? Reply with only that word.')):
                if n:
                    page.get_by_role('button', name='Local models', exact=True).click()
                    page.locator('.modal button').filter(has_text=CHAT).first.click()
                page.locator('#chat-input').fill(prompt)
                page.locator('#send-message-button').click()
                answer = page.locator('#response-content-container .markdown-prose').nth(n)
                answer.filter(has_text=re.compile(r'\S')).wait_for(timeout=90000)
                page.get_by_role('button', name='Stop', exact=True).wait_for(state='hidden', timeout=90000)
                page.wait_for_url(re.compile(r'/c/[^/]+$'))
                assert answer.inner_text().strip()
            assert [request['model'] for request in requests] == ['local-auto', CHAT]
            chat_id = urlsplit(page.url).path.rsplit('/', 1)[-1]
            record = page.request.get(base + '/api/v1/chats/' + chat_id).json()['chat']
            assert question in str(record) and 'Which test code' in str(record)
            assert administrator.request.get(base + '/api/v1/chats/' + chat_id).status in {401, 403, 404}
            page.reload(wait_until='domcontentloaded')
            page.locator('#response-content-container .markdown-prose').nth(1).wait_for()
            screenshot('member-chat')
            print('PASS two-turn private conversation, Auto to manual switch and reload')
            # A second tab must erase its old draft and release its socket on logout.
            other = page.context.new_page()
            observe(other)
            other.on('request', capture)
            other.goto(base + '/?q=LocalDraft&submit=true&load-url=https://outside.invalid/test')
            other.locator('#chat-input').filter(has_text='LocalDraft').wait_for()
            assert len(requests) == 2
            other.evaluate("sessionStorage.setItem('chat-input', 'prior account draft')")
            page.locator('button[aria-label="User menu"]:visible').first.click()
            page.get_by_role('button', name='Sign Out', exact=True).first.click()
            page.locator('#email').wait_for()
            other.locator('#email').wait_for()
            assert not other.evaluate("sessionStorage.getItem('chat-input') || localStorage.token")
            login(page, ADMIN['email'])
            other.locator('#chat-input').wait_for()
            assert 'LocalDraft' not in other.locator('#chat-input').inner_text()
            assert other.request.get(base + '/api/v1/auths/').json()['role'] == 'admin'
            print('PASS two-tab signout, cleared drafts, no link-triggered submit and account change')
            audit = page.request.get(base + '/api/v1/network/audit').json()
            assert not audit['blocked_attempts'], audit
            assert not failed, failed[:20]
            assert not outside, outside
            assert not errors, errors[:8]
        except BaseException:
            screenshot('error')
            print('Page:', urlsplit(page.url).path, page.locator('body').inner_text()[:460])
            print('Errors:', errors[:10], 'HTTP:', failed[:20], 'External:', outside[:10])
            raise
        finally:
            browser.close()


def test_setup_browser(base, root, stage):
    """Exercise the real first-run pages and a trusted test HTTPS hostname."""
    from playwright.sync_api import sync_playwright
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from urllib.parse import urlsplit

    origin = base
    arguments = ['--no-proxy-server']
    if base.startswith('https://'):
        origin = base.replace('127.0.0.1', 'chat.intra')
        cert = x509.load_pem_x509_certificate((root / 'cert.pem').read_bytes())
        public = cert.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        # The disposable browser trusts only this test key. The machine trust store is unchanged.
        pin = base64.b64encode(hashlib.sha256(public).digest()).decode()
        arguments += ['--host-resolver-rules=MAP chat.intra 127.0.0.1', '--ignore-certificate-errors-spki-list=' + pin]

    outside = []
    errors = []

    def route_local(route):
        if not route.request.url.startswith(origin + '/'):
            outside.append(urlsplit(route.request.url).hostname)
            return route.abort()
        route.continue_()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            headless=True,
            args=arguments,
            channel=None if Path(playwright.chromium.executable_path).exists() else 'chrome',
        )
        context = browser.new_context(viewport={'width': 1140, 'height': 850})
        context.route('**/*', route_local)
        page = context.new_page()
        page.set_default_timeout(20000)
        page.on('pageerror', lambda exc: errors.append(str(exc)[:160]))
        try:
            page.goto(origin + '/auth', wait_until='domcontentloaded')
            if stage == 'register':
                page.get_by_role('button', name='Get started', exact=True).click()
                page.locator('#name').fill(ADMIN['name'])
                page.get_by_text('Use 12 to 128 characters.', exact=True).wait_for()
            page.locator('#email').fill(ADMIN['email'])
            page.locator('#password').fill(PASSWORD)
            if page.locator('#confirm-password').count():
                page.locator('#confirm-password').fill(PASSWORD)
            page.locator('form button[type=submit]').first.click()
            page.locator('#chat-input').wait_for()
            assert page.evaluate('window.isSecureContext')
            identity = page.evaluate("fetch('/api/v1/auths/').then(r=>r.json()).then(r=>r.role)")
            assert identity == 'admin'
            assert not page.evaluate("document.cookie.includes('token=')")
            # Navigation must remain local even for links in imported content.
            assert page.evaluate("""() => {
                const link = document.createElement('a');
                link.href = 'https://outside.invalid/synthetic';
                link.target = '_blank';
                document.body.append(link);
                const event = new MouseEvent('click', {cancelable:true, bubbles:true});
                link.dispatchEvent(event);
                link.remove();
                return event.defaultPrevented && window.open('https://outside.invalid/') === null;
            }""")
            assert len(context.pages) == 1
            if stage == 'login':
                assert any(
                    cookie['name'] == 'token' and cookie['secure'] and cookie['httpOnly']
                    for cookie in context.cookies()
                )
                reply = page.evaluate(
                    """async (model) => {
                    const r = await fetch('/api/chat/completions', {
                        method:'POST',headers:{'Content-Type':'application/json'},
                        body:JSON.stringify({model,stream:false,
                          messages:[{role:'user',content:'Reply with just the word BLUE.'}],
                          params:{num_predict:24,temperature:0}})
                    });
                    const data = await r.json();
                    return r.ok && !!data.choices?.[0]?.message?.content?.trim();
                }""",
                    CHAT,
                )
                assert reply
            assert not errors, errors[:3]
            assert not outside, outside[:3]
            if stage == 'login':
                print('PASS browser login, secure cookie and real inference over a private HTTPS hostname on loopback')
            else:
                print('PASS administrator created through the first-run UI, protected links and private session')
        except BaseException:
            if path := os.getenv('LOCALAI_TEST_SCREENSHOTS'):
                page.screenshot(path=str(Path(path) / ('setup-' + stage + '.png')))
            print('Setup stage', stage, 'path', urlsplit(page.url).path, 'errors', errors[:3], 'outside', outside[:3])
            raise
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--browser', action='store_true')
    parser.add_argument('--onboarding', action='store_true', help='Test only native first-run setup and browser HTTPS')
    parser.add_argument('--private-lan', action='store_true', help='Test two clients on an isolated HTTPS Docker LAN')
    parser.add_argument('--gateway', action='store_true')
    parser.add_argument('--compose', action='store_true', help='Use isolated Compose containers and disposable volumes')
    parser.add_argument('--tls', action='store_true')
    parser.add_argument('--vision', help='Also test a preinstalled vision model, e.g. qwen3.5:0.8b')
    parser.add_argument('--screenshots', type=Path)
    args = parser.parse_args()
    if args.private_lan and (args.onboarding or args.compose or args.gateway or args.vision or args.tls or args.browser):
        parser.error('Run --private-lan alone. It creates an internal Docker network without host ports.')
    if args.onboarding and (args.compose or args.gateway or args.vision):
        parser.error('Test first-run separately from Compose, gateway or vision checks.')
    if args.compose and (args.gateway or args.tls):
        parser.error('Compose tests include the gateway and run only on loopback HTTP.')
    if args.screenshots:
        os.environ['LOCALAI_TEST_SCREENSHOTS'] = str(args.screenshots.resolve())
    with tempfile.TemporaryDirectory(prefix='test-localai-') as folder:
        root = Path(folder)
        if args.private_lan:
            from verify_lan import run_lan

            run_lan(root, CHAT, create_cert, ADMIN)
            return
        if args.onboarding:
            with server(root, tls=True, expect_no_admin=True) as base:
                assert base is None, 'An unconfigured server must refuse LAN mode.'
                print('PASS server refused LAN startup before local administrator registration')
            with server(root) as base:
                test_setup_browser(base, root, 'register')
            with server(root, tls=True) as base:
                test_setup_browser(base, root, 'login')
            return
        with compose_server() if args.compose else server(root, gateway=args.gateway) as base:
            test_api(base, vision=args.vision)
            if args.browser:
                test_browser(base, root)
        if args.tls:
            stage_legacy_settings(root)
            with server(root, {'LOCALAI_KEEP_ALIVE': '3'}, tls=True) as base:
                test_tls(base, root)


if __name__ == '__main__':
    main()
