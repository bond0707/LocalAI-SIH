"""Run the native private HTTPS launcher on an isolated, disposable Docker LAN.

The test has no published ports, external bridge, production database, host
certificates or client-side model mounts. It reuses staged application images.
"""

from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
import os
from pathlib import Path
import secrets
import subprocess

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'https://chat.intra:8443'

# Send synthetic credentials and the disposable certificate over stdin only.
# A client receives its own credentials and the public certificate, never the key.
BOOTSTRAP = """
import os
from pathlib import Path
import httpx

os.umask(0o077)
for name in ('cert.pem', 'key.pem'):
    (Path('/app/backend/data') / name).write_text(params[name])
with httpx.Client(base_url='http://127.0.0.1:8080', trust_env=False, timeout=60) as client:
    result = client.post('/api/v1/auths/signup', json=params['admin'])
    result.raise_for_status()
    assert result.json()['role'] == 'admin'
    for account in params['accounts']:
        client.post('/api/v1/auths/add', json=account).raise_for_status()
    client.post('/api/models/share', json={'model': params['model'], 'shared': True}).raise_for_status()
    client.post('/api/v1/auths/signout').raise_for_status()
"""

CLIENT = """
import json
import ssl
import httpx

tls = ssl.create_default_context(cadata=params['cert'])
site = params['origin']
with httpx.Client(base_url=site, headers={'Origin': site}, timeout=180, verify=tls, trust_env=False) as client:
    login = client.post('/api/v1/auths/signin', json=params['account'])
    login.raise_for_status()
    assert login.json()['role'] == 'user'
    assert 'secure' in login.headers['set-cookie'].lower()
    assert 'httponly' in login.headers['set-cookie'].lower()
    status = client.get('/api/models/local').raise_for_status().json()
    assert status['lan'] and [model['id'] for model in status['models']] == [params['model']]
    if 'own' in params:
        assert client.get('/api/v1/chats/' + params['own']).status_code == 200
        assert client.get('/api/v1/chats/' + params['other']).status_code in {401, 403, 404}
    else:
        question = {'role': 'user', 'content': 'Reply with just the word GREEN.'}
        result = client.post('/api/chat/completions', json={
            'model': 'local-auto', 'messages': [question], 'stream': False,
            'params': {'num_predict': 24, 'temperature': 0},
        }).raise_for_status().json()
        assert result['selected_model_id'] == params['model']
        assert result['choices'][0]['message']['content'].strip()
        chat = client.post('/api/v1/chats/new', json={'chat': {
            'title': params['title'], 'models': [params['model']],
            'history': {'messages': {}, 'currentId': None},
        }}).raise_for_status().json()
        print(json.dumps({'id': chat['id']}))
    client.post('/api/v1/auths/signout').raise_for_status()
"""


def run_lan(root: Path, model: str, create_cert, admin: dict):
    if not __debug__:
        raise RuntimeError('Run verification without Python optimization.')
    project = 'localai-lan-test-' + secrets.token_hex(6)
    path = root / 'private-lan.json'
    environment = {
        **os.environ,
        'OLLAMA_MODELS': str(Path(os.environ.get('OLLAMA_MODELS', '~/.ollama/models')).expanduser().resolve()),
        'LOCALAI_KEEP_ALIVE': '30',
        'LOCALAI_CONTEXT_LIMIT': '4096',
        'LOCALAI_OUTPUT_LIMIT': '256',
        'LOCALAI_QUEUE_LIMIT': '12',
        'RAG_EMBEDDING_MODEL': 'nomic-embed-text',
    }

    def compose(*args, file=path, source=None):
        command = ['docker', 'compose', '--env-file', os.devnull, '-p', project, '-f', str(file), *args]
        result = subprocess.run(
            command, input=source, text=True, capture_output=True, cwd=ROOT, env=environment, timeout=270
        )
        if result.returncode:
            raise RuntimeError(f'Private LAN test failed at {args[0]}.\n{result.stderr[-750:]}')
        return result.stdout

    def execute(service, script, params):
        payload = 'import json\nparams = json.loads(' + repr(json.dumps(params)) + ')\n' + script
        return compose('exec', '-T', service, 'python', '-I', '-B', '-', source=payload)

    settings = json.loads(compose('config', '--format', 'json', file=ROOT / 'docker-compose.yaml'))
    runner = settings['services']['ollama']
    app = settings['services']['open-webui']
    assert runner.pop('network_mode') == 'none'
    assert app['network_mode'] == 'service:ollama'
    assert runner['environment']['OLLAMA_HOST'] == '127.0.0.1:11434'
    assert all(item.get('read_only') and item['target'] == '/models' for item in runner['volumes'])
    runner['networks'] = {'private': {'aliases': ['chat.intra']}}
    app.pop('build', None)
    app['volumes'] = ['webui-data:/app/backend/data']
    app['environment'].update(LOCALAI_SOCKET='', HOST='127.0.0.1', PORT='8080', LOCALAI_SITE_ORIGIN='')
    app['healthcheck']['test'] = [
        'CMD', 'python', '-c',
        "import httpx; httpx.get('http://127.0.0.1:8080/health', trust_env=False).raise_for_status()",
    ]
    for service in (runner, app):
        assert not service.get('ports')
        service['restart'] = 'no'
        service['pull_policy'] = 'never'

    spec = {
        'services': {'ollama': runner, 'open-webui': app},
        'networks': {'private': {'internal': True}},
        'volumes': {'webui-data': {}},
    }

    def start():
        path.write_text(json.dumps(spec))
        compose('up', '-d', '--no-build', '--pull', 'never', '--wait', '--wait-timeout', '180')

    create_cert(root)
    accounts = [
        {'name': 'Test ' + name, 'email': name + '@example.com', 'password': secrets.token_urlsafe(20), 'role': 'user'}
        for name in ('north', 'south')
    ]
    cert = (root / 'cert.pem').read_text()
    path.write_text(json.dumps(spec))
    if compose('ps', '-aq').strip():
        raise RuntimeError('Test project name already in use.')
    try:
        start()
        execute('open-webui', BOOTSTRAP, {
            'key.pem': (root / 'key.pem').read_text(),
            'cert.pem': cert, 'admin': admin, 'accounts': accounts, 'model': model,
        })
        print('PASS loopback registration and account setup inside an unpublished server')
        app['environment'].update(
            HOST='0.0.0.0', PORT='8443', LOCALAI_SITE_ORIGIN=ORIGIN,
            LOCALAI_TLS_CERT='/app/backend/data/cert.pem',
            LOCALAI_TLS_KEY='/app/backend/data/key.pem',
        )
        app['healthcheck']['test'] = [
            'CMD', 'python', '-c',
            "import ssl,httpx; ctx=ssl.create_default_context(cafile='/app/backend/data/cert.pem'); "
            "httpx.get('https://127.0.0.1:8443/health', verify=ctx, trust_env=False).raise_for_status()",
        ]
        clients = ['client-a', 'client-b']
        for name in clients:
            spec['services'][name] = {
                'image': app['image'], 'pull_policy': 'never', 'user': '10001:10001',
                'entrypoint': ['python', '-I', '-B', '-c', 'import time; time.sleep(900)'],
                'read_only': True, 'tmpfs': ['/tmp'], 'cap_drop': ['ALL'],
                'security_opt': ['no-new-privileges:true'], 'networks': ['private'],
            }
        start()
        addresses = set()
        for name in ('ollama', *clients):
            cid = compose('ps', '-q', name).strip()
            network = json.loads(subprocess.check_output(
                ['docker', 'inspect', '--format', '{{json .NetworkSettings.Networks}}', cid], text=True
            ))
            assert len(network) == 1
            info = next(iter(network.values()))
            internal = subprocess.check_output(
                ['docker', 'network', 'inspect', '--format', '{{.Internal}}', info['NetworkID']], text=True
            )
            assert internal.strip() == 'true'
            address = ipaddress.ip_address(info['IPAddress'])
            assert address.is_private and not address.is_loopback
            addresses.add(address)
        assert len(addresses) == 3
        print('PASS separate server and client IPs on an internal-only network, with no host ports')

        def client(idx, history=None):
            params = {
                'account': accounts[idx], 'cert': cert, 'origin': ORIGIN, 'model': model,
                'title': 'Private LAN record ' + str(idx),
            }
            if history:
                params.update(own=history[idx], other=history[1 - idx])
            output = execute(clients[idx], CLIENT, params)
            if not history:
                return json.loads(output)['id']

        with ThreadPoolExecutor(2) as pool:
            history = list(pool.map(client, (0, 1)))
            assert history[0] != history[1]
            print('PASS two HTTPS clients signed in and received replies from one shared local model')
            list(pool.map(lambda idx: client(idx, history), (0, 1)))
        logs = compose('logs', '--no-log-prefix')
        for account in [admin, *accounts]:
            assert account['password'] not in logs and account['email'] not in logs
        assert 'just the word GREEN' not in logs and 'Private LAN record' not in logs
        print('PASS separate private chat histories after re-login and no private markers in service logs')
    finally:
        # This generated project owns one temporary database and no externally named volumes.
        compose('down', '--volumes', '--timeout', '15')
