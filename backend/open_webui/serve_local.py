"""Single-process offline launcher. No installers, model pulls, or forwarded headers."""

import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import uvicorn
from dotenv import load_dotenv

from open_webui.local_policy import configure_environment, local_ollama_url, private_lan_ip, site_origin

ROOT = Path(__file__).resolve().parents[2]


def checked_port(value):
    if not str(value).isdigit() or not 1 <= int(value) <= 65535:
        raise ValueError('Expected a TCP port between 1 and 65535.')
    return int(value)


@contextmanager
def ollama_process():
    """Run an independent local daemon, reusing only local weights from the model store."""
    if os.getenv('LOCALAI_MANAGE_OLLAMA', 'true').lower() == 'false':
        yield
        return
    executable = shutil.which('ollama')
    if not executable:
        raise RuntimeError('Ollama is missing. Install the local runtime and stage model files before startup.')
    port = checked_port(os.getenv('LOCALAI_OLLAMA_PORT', '11435'))
    endpoint = local_ollama_url(f'http://127.0.0.1:{port}')
    os.environ['OLLAMA_BASE_URL'] = endpoint
    home = Path(os.getenv('DATA_DIR') or ROOT / 'backend/data').resolve() / 'ollama-home'
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    models = Path(os.getenv('OLLAMA_MODELS') or Path.home() / '.ollama/models').expanduser().resolve()
    if not models.is_dir():
        raise RuntimeError('The local model store is missing. Set OLLAMA_MODELS to a staged directory.')
    # The model runner does not need access to web-session secrets or DB credentials.
    env = {
        key: os.environ[key]
        for key in (
            'PATH',
            'TMPDIR',
            'TMP',
            'TEMP',
            'SystemRoot',
            'SYSTEMROOT',
            'WINDIR',
            'LOCALAPPDATA',
            'LD_LIBRARY_PATH',
            'CUDA_VISIBLE_DEVICES',
            'ROCR_VISIBLE_DEVICES',
            'LANG',
        )
        if key in os.environ
    }
    env.update(
        HOME=str(home),
        USERPROFILE=str(home),
        OLLAMA_MODELS=str(models),
        OLLAMA_HOST=urlsplit(endpoint).netloc,
        OLLAMA_NO_CLOUD='1',
        OLLAMA_NUM_PARALLEL='1',
        OLLAMA_MAX_LOADED_MODELS='1',
        OLLAMA_NOPRUNE='1',
        OLLAMA_KV_CACHE_DISK_SIZE='0',
        OLLAMA_KEEP_ALIVE=os.environ.get('LOCALAI_KEEP_ALIVE', '120') + 's',
        OLLAMA_CONTEXT_LENGTH=os.environ.get('LOCALAI_CONTEXT_LIMIT', '4096'),
        OLLAMA_MAX_QUEUE='4',
        NO_PROXY='*',
        DO_NOT_TRACK='1',
    )
    with httpx.Client(base_url=endpoint, trust_env=False, follow_redirects=False, timeout=1) as client:
        try:
            client.get('/api/version')
        except httpx.ConnectError:
            pass
        else:
            raise RuntimeError('The dedicated Ollama port is in use. Set LOCALAI_OLLAMA_PORT to a free port.')
        process = subprocess.Popen([executable, 'serve'], env=env, stdin=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError('Local Ollama exited. Check its startup log.')
                try:
                    if client.get('/api/version').is_success:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.15)
            else:
                raise RuntimeError('Local Ollama did not become ready.')
            yield
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def launch(host=None, port=None):
    if os.name == 'posix':
        os.umask(0o077)
    load_dotenv(ROOT / '.env', override=False)
    origin = site_origin(os.getenv('LOCALAI_SITE_ORIGIN', ''))
    bind = host or os.getenv('HOST') or ('0.0.0.0' if origin else '127.0.0.1')
    if bind == 'localhost':
        bind = '127.0.0.1'
    allowed = {'127.0.0.1', '::1'}
    if origin:
        allowed |= {'0.0.0.0', '::'}
    if bind not in allowed and not (origin and private_lan_ip(bind)):
        raise ValueError('Use loopback or configure LOCALAI_SITE_ORIGIN and a TLS certificate for LAN access.')
    default_port = (urlsplit(origin).port or 443) if origin else 8080
    port = checked_port(port or os.getenv('PORT', default_port))
    if origin and port != default_port:
        raise ValueError('PORT and the HTTPS origin must agree.')
    uds = os.getenv('LOCALAI_SOCKET') or None
    if uds and (origin or os.name != 'posix' or not Path(uds).is_absolute() or Path(uds).is_symlink()):
        raise ValueError('LOCALAI_SOCKET requires an absolute, private Unix socket path in local mode.')
    tls = {}
    if origin:
        for arg, key in [('ssl_certfile', 'LOCALAI_TLS_CERT'), ('ssl_keyfile', 'LOCALAI_TLS_KEY')]:
            path = Path(os.getenv(key, '')).expanduser().resolve()
            if not path.is_file() or any(
                path.is_relative_to(ROOT / folder) for folder in ('build', 'static', 'backend/open_webui/static')
            ):
                raise ValueError(f'Set {key} to a file outside all served directories.')
            tls[arg] = str(path)
    if os.name == 'posix':
        # Uvicorn replays SIGTERM after its lifespan hooks. Unwind the context
        # manager so the independent model runner never survives normal shutdown.
        def terminate(signum, frame):
            raise SystemExit(0)

        signal.signal(signal.SIGTERM, terminate)
    with ollama_process():
        configure_environment()
        if sys.platform == 'win32':
            import asyncio

            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        uvicorn.run(
            'open_webui.main:app',
            host=bind,
            port=port,
            uds=uds,
            workers=1,
            proxy_headers=False,
            forwarded_allow_ips='',
            loop='none' if sys.platform == 'win32' else 'asyncio',
            access_log=False,
            server_header=False,
            ws_per_message_deflate=False,
            ws_max_size=4 * 1024 * 1024,
            timeout_graceful_shutdown=15,
            **tls,
        )


if __name__ == '__main__':
    launch()
