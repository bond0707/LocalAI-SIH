"""Read-only preflight for a prepared workstation, without launching any services."""

import argparse
import hashlib
import json
import os
import re
import shutil
import ssl
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
sys.path.insert(0, str(BACKEND))
from open_webui.local_policy import SAMPLE_KEYS, configure_environment


def require(check, detail):
    if not check:
        raise ValueError(detail)


def check_digest(path, expected):
    with path.open('rb') as file:
        require(hashlib.file_digest(file, 'sha256').hexdigest() == expected, f'Checksum mismatch for {path.name}')


def check_assets():
    ui = Path(os.getenv('FRONTEND_BUILD_DIR', ROOT / 'build'))
    for file in (
        'index.html',
        'sandbox.html',
        'pyodide/offline.json',
        'pyodide/pyodide.js',
        'pyodide/pyodide.asm.mjs',
        'pyodide/pyodide.asm.wasm',
        'pyodide/python_stdlib.zip',
    ):
        path = ui / file
        require(path.is_file() and path.stat().st_size, f'Missing built UI asset {file}. Run npm run build.')
    manifest = json.loads((ui / 'pyodide/offline.json').read_text())
    core = manifest.get('core', {})
    require(
        set(core) == {'pyodide.js', 'pyodide.asm.mjs', 'pyodide.asm.wasm', 'python_stdlib.zip'},
        'Missing Python runtime hashes. Rebuild the UI.',
    )
    for name, digest in core.items():
        check_digest(ui / 'pyodide' / name, digest)
    packages = manifest['packages']
    for wheel in packages.values():
        name = wheel['file_name']
        require(re.fullmatch(r'[\w.+-]+\.whl', name), 'Unexpected Pyodide wheel name.')
        check_digest(ui / 'pyodide' / name, wheel['sha256'])
    print(f'OK  UI, {len(core)} Python runtime files and {len(packages)} optional wheels verified against the build manifest')


def check_python():
    require(sys.version_info >= (3, 11), 'Use Python 3.11 or later.')
    missing, changed = [], []
    for line in (BACKEND / 'requirements.txt').read_text().splitlines():
        spec = line.partition('#')[0].strip()
        if not spec:
            continue
        dependency = Requirement(spec)
        if dependency.marker and not dependency.marker.evaluate():
            continue
        try:
            if not dependency.specifier.contains(version(dependency.name)):
                changed.append(dependency.name)
        except PackageNotFoundError:
            missing.append(dependency.name)
    require(not missing, 'Missing Python packages: ' + ', '.join(missing))
    if changed:
        print('WARN Installed versions differ from the staging pins for ' + ', '.join(changed))
    from open_webui.retrieval.loaders.local_ocr import verified_weights

    verified_weights()
    print('OK  Python dependencies present and the three OCR model hashes match')


def check_models(full):
    from open_webui.local_models import embedding_names, local_tag

    if os.environ.get('LOCALAI_MANAGE_OLLAMA', 'true').lower() == 'false':
        print('SKIP Operator-managed Ollama. Verify available models in Local models after startup.')
        return
    require(shutil.which('ollama'), 'The Ollama executable must be on PATH.')
    store = Path(os.environ.get('OLLAMA_MODELS') or '~/.ollama/models').expanduser().resolve()
    manifests = store / 'manifests'
    require(
        manifests.is_dir() and (store / 'blobs').is_dir(), 'Missing Ollama manifests or blobs. Check OLLAMA_MODELS.'
    )
    verified, candidates = set(), set()
    for path in sorted(manifests.rglob('*')):
        if path.is_dir() or path.name.startswith('.'):
            continue
        parts = path.relative_to(manifests).parts
        if len(parts) < 4:
            continue
        name = '/'.join(parts[2:-1] if parts[1] == 'library' else parts[1:-1]) + ':' + parts[-1]
        manifest = json.loads(path.read_text(encoding='utf-8'))
        if not local_tag({'model': name}):
            continue

        def blob(entry):
            digest = entry['digest']
            require(re.fullmatch(r'sha256:[0-9a-f]{64}', digest), 'Invalid local manifest digest.')
            file = store / 'blobs' / digest.replace(':', '-')
            require(file.is_file() and file.stat().st_size == entry['size'], f'Missing or incomplete blob for {name}')
            if full and digest not in verified:
                check_digest(file, digest[7:])
            verified.add(digest)
            return file

        config = json.loads(blob(manifest['config']).read_text(encoding='utf-8'))
        if not local_tag({**config, 'model': name}) or not manifest['layers']:
            continue
        for layer in manifest['layers']:
            blob(layer)
        candidates.add(name)

    require(candidates - embedding_names(), 'No local chat model candidate. Stage a completion model.')
    require(candidates & embedding_names(), 'Missing the configured search model. Check RAG_EMBEDDING_MODEL.')
    kind = 'SHA-256 digests' if full else 'file sizes'
    print(f'OK  {len(candidates)} local model manifests, including search, and {len(verified)} blob {kind}')
    print('    The server checks actual completion, embedding and vision capabilities at runtime.')


def check_settings():
    configure_environment()
    from open_webui.local_models import IDLE, CONTEXT, OUTPUT, PENDING

    origin = os.environ['LOCALAI_SITE_ORIGIN']
    key = os.environ.get('WEBUI_SECRET_KEY') or os.environ.get('WEBUI_JWT_SECRET_KEY')
    if key in SAMPLE_KEYS:
        print('WARN Published sample signing key ignored. The server uses a private generated key.')
    elif key:
        require(len(key.strip()) >= 32, 'Set a random signing key of 32+ characters or leave it blank.')
    if origin:
        port = urlsplit(origin).port or 443
        require(int(os.getenv('PORT') or port) == port, 'PORT and the HTTPS origin must agree.')
        cert, keyfile = (os.getenv(k) for k in ('LOCALAI_TLS_CERT', 'LOCALAI_TLS_KEY'))
        require(cert and keyfile, 'Both the LAN certificate and private key are required.')
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(cert, keyfile, password='')
        print('OK  Private HTTPS origin and matching TLS key pair. Check trust and hostname from a client.')
    else:
        require(
            os.getenv('HOST', '') in {'', 'localhost', '127.0.0.1', '::1'},
            'Loopback launch requires a local bind address.',
        )
        print('OK  Loopback-only web configuration')
    print(f'OK  Idle timeout {IDLE}s, context {CONTEXT}, output {OUTPUT}, queue limit {PENDING}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hash-models', action='store_true', help='Stream and verify every model blob SHA-256 digest')
    args = parser.parse_args()
    load_dotenv(ROOT / '.env', override=False)
    # A managed server uses a dedicated port even if an older .env specifies a different URL.
    if os.getenv('LOCALAI_MANAGE_OLLAMA', 'true').lower() != 'false':
        os.environ['OLLAMA_BASE_URL'] = 'http://127.0.0.1:' + os.getenv('LOCALAI_OLLAMA_PORT', '11435')
    failed = False
    for check in (check_settings, check_assets, check_python, lambda: check_models(args.hash_models)):
        try:
            check()
        except (ImportError, KeyError, OSError, ValueError, TypeError) as exc:
            print(f'ERROR {exc}')
            failed = True
    print('No database, network or inference service was opened. Verify host isolation separately.')
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
