"""Offline Ollama inventory, admission control, local model selection and memory policy."""

import asyncio
import math
import os
import re
from collections import Counter
from datetime import datetime

import httpx
from fastapi import HTTPException

from open_webui.local_policy import local_ollama_url
from open_webui.warm_auto_router import CATEGORY_CODING, CATEGORY_REASONING, CATEGORY_VISION, Pipe

AUTO_ID = 'local-auto'
_classifier = Pipe()


def _limit(key, default, minimum, maximum):
    value = int(os.getenv(key, default))
    if not minimum <= value <= maximum:
        raise ValueError(f'{key} must be between {minimum} and {maximum}')
    return value


IDLE = _limit('LOCALAI_KEEP_ALIVE', 120, 0, 900)
CONTEXT = _limit('LOCALAI_CONTEXT_LIMIT', 4096, 1024, 32768)
OUTPUT = _limit('LOCALAI_OUTPUT_LIMIT', min(2048, CONTEXT), 128, CONTEXT)
PENDING = _limit('LOCALAI_QUEUE_LIMIT', 12, 1, 64)


class InferenceQueue:
    """One worker process and one event loop. One heavy request at a time.

    Reserve a slot through the *end* of the upstream stream. Cancelled waiters
    must be removed from both counters so the admin can still release memory.
    """

    def __init__(self):
        self.lock = asyncio.Lock()
        self.clients = Counter()
        self.release_after_reply = False

    @property
    def keep_alive(self):
        return 0 if self.release_after_reply else IDLE

    def set_release_after_reply(self, enabled: bool):
        # One event loop owns admission and the temporary server-wide setting.
        # A change cannot interrupt a running chat or a queued embedding batch.
        if self.pending:
            raise HTTPException(409, 'Wait for the model queue to become idle.')
        if not enabled and not IDLE:
            raise HTTPException(409, 'The server is configured to release memory after each request.')
        self.release_after_reply = enabled

    @property
    def pending(self):
        return sum(self.clients.values())

    async def enter(self, user_id: str, *, maintenance=False):
        if maintenance and self.pending:
            raise HTTPException(409, 'Inference is active or queued. Try again when the server is idle.')
        if self.pending >= PENDING or self.clients[user_id] >= 3:
            raise HTTPException(429, 'The local model queue is full. Try again shortly.')
        self.clients[user_id] += 1

        def remove():
            self.clients[user_id] -= 1
            if self.clients[user_id] == 0:
                del self.clients[user_id]

        try:
            await asyncio.wait_for(self.lock.acquire(), timeout=300)
        except BaseException as exc:
            remove()
            if isinstance(exc, TimeoutError):
                raise HTTPException(503, 'The local model queue timed out.') from exc
            raise

        released = False

        def release():
            nonlocal released
            if not released:
                released = True
                self.lock.release()
                remove()

        return release

    def status(self):
        return {
            'active': self.lock.locked(),
            'waiting': max(0, self.pending - int(self.lock.locked())),
            'limit': PENDING,
        }


queue = InferenceQueue()


def endpoint():
    return local_ollama_url(os.environ['OLLAMA_BASE_URL'])


def local_tag(model: dict) -> bool:
    name = model.get('model') or model.get('name') or ''
    return bool(
        isinstance(name, str)
        and re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.:/-]{0,254}', name)
        and not re.search(r'(^|[.:/_-])cloud($|[.:/_-])', name, re.I)
        and not model.get('remote_model')
        and not model.get('remote_host')
        and not model.get('remote')
        and name != AUTO_ID
    )


def client():
    return httpx.AsyncClient(base_url=endpoint(), trust_env=False, follow_redirects=False, timeout=12)


async def _read(session, path, data=None, timeout=12):
    try:
        response = await session.request('POST' if data is not None else 'GET', path, json=data, timeout=timeout)
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict) or result.get('error'):
            raise ValueError
        return result
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(503, f'Local Ollama request failed ({path}). Check the offline server and model.') from exc


# Metadata depends on the local manifest digest. Never cache a user's permissions.
_capabilities: dict[tuple[str, str], list[str]] = {}


async def capabilities(session, tag, *, refresh=False):
    name = tag.get('model') or tag.get('name')
    key = (name, tag.get('digest'))
    if not local_tag(tag) or not key[1] or tag.get('size', 0) <= 0:
        return []
    if refresh or key not in _capabilities:
        details = await _read(session, '/api/show', {'model': name})
        if not local_tag({**details, 'model': name}):
            return []
        caps = [c for c in details.get('capabilities', []) if isinstance(c, str)]
        if len(_capabilities) >= 512:
            _capabilities.clear()
        _capabilities[key] = caps
    return _capabilities[key]


async def inventory(*, include_embeddings=False):
    async with client() as session:
        tags, running = await asyncio.gather(_read(session, '/api/tags'), _read(session, '/api/ps'))
        loaded = {m['model']: m for m in running.get('models', []) if local_tag(m) and m.get('model')}
        models = []
        for tag in tags.get('models', []):
            try:
                caps = await capabilities(session, tag)
            except HTTPException:
                continue  # A broken or deleted manifest shouldn't hide the other models.
            if 'completion' not in caps and not (include_embeddings and 'embedding' in caps):
                continue
            name = tag.get('model') or tag['name']
            model = {
                'model': name,
                'name': name,
                'urls': [0],
                'connection_type': 'local',
                'size': tag['size'],
                'digest': tag['digest'],
                'details': tag.get('details', {}),
                'capabilities': caps,
                'modified_at': tag.get('modified_at'),
            }
            if active := loaded.get(name):
                model['memory'] = active.get('size', 0)
                model['vram'] = active.get('size_vram', 0)
                try:
                    model['expires_at'] = int(datetime.fromisoformat(active['expires_at']).timestamp())
                except (ValueError, KeyError, TypeError, OverflowError):
                    model['expires_at'] = 0
            models.append(model)
        return models


async def installed(session, name, kind):
    """Recheck the manifest at dispatch, including aliases that point at cloud models."""
    if not local_tag({'model': name}):
        raise HTTPException(404, 'Local model not found.')
    names = {name} if ':' in name else {name, f'{name}:latest'}
    tags = await _read(session, '/api/tags')
    for tag in tags.get('models', []):
        if (tag.get('model') or tag.get('name')) in names:
            caps = await capabilities(session, tag, refresh=True)
            if kind in caps:
                return caps
    raise HTTPException(404, 'This model is unavailable locally or lacks the required capability.')


def embedding_names() -> set[str]:
    configured = os.environ.get('RAG_EMBEDDING_MODEL', 'nomic-embed-text')
    return {configured, f'{configured}:latest'} if ':' not in configured else {configured}


def embedding_status(models: list[dict]) -> dict:
    expected = embedding_names()
    for item in models:
        if item['model'] in expected and 'embedding' in item['capabilities']:
            return {
                'id': item['model'],
                'available': True,
                'loaded': 'expires_at' in item,
                'memory': item.get('memory', 0),
            }
    return {
        'id': os.environ.get('RAG_EMBEDDING_MODEL', 'nomic-embed-text'),
        'available': False,
        'loaded': False,
        'memory': 0,
    }


async def change_memory(name, load, user_id):
    release = await queue.enter(user_id, maintenance=True)
    try:
        async with client() as session:
            if not load and name in embedding_names():
                await installed(session, name, 'embedding')
                await _read(session, '/api/embed', {'model': name, 'input': [], 'keep_alive': 0}, timeout=300)
            else:
                await installed(session, name, 'completion')
                args = {'model': name, 'stream': False, 'keep_alive': (queue.keep_alive or min(60, IDLE or 60)) if load else 0}
                if load:
                    args['options'] = {'num_ctx': CONTEXT}
                await _read(session, '/api/generate', args, timeout=300)
        return {'status': True}
    finally:
        release()


def constrain(payload: dict, caps: list[str]):
    """Use operator limits even if a chat preset, URL or browser overrides them."""
    payload['keep_alive'] = queue.keep_alive
    if 'tools' not in caps:
        payload.pop('tools', None)
        payload.pop('tool_choice', None)
    if 'thinking' not in caps:
        payload.pop('think', None)
    if 'vision' not in caps and any(m.get('images') for m in payload.get('messages', [])):
        raise HTTPException(400, 'Use Scan text or select a local vision model for images.')
    options = payload.get('options')
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise HTTPException(400, 'Invalid model options.')
    safe = {}
    for key, value in options.items():
        if key == 'stop':
            stops = [value] if isinstance(value, str) else value
            if (
                not isinstance(stops, list)
                or len(stops) > 64
                or not all(isinstance(stop, str) and len(stop) <= 1024 for stop in stops)
            ):
                raise HTTPException(400, 'Invalid stop sequences.')
            safe[key] = [stop for stop in stops if stop]
        elif key in {'seed', 'top_k', 'repeat_last_n'}:
            if type(value) is not int or not -(2**31) <= value < 2**31:
                raise HTTPException(400, f'Invalid model option {key}.')
            if key == 'repeat_last_n' and value > CONTEXT:
                value = CONTEXT
            safe[key] = value
        elif key in {'temperature', 'top_p', 'min_p', 'repeat_penalty', 'frequency_penalty', 'presence_penalty'}:
            if type(value) not in (int, float) or abs(value) > 3.4e38 or not math.isfinite(value):
                raise HTTPException(400, f'Invalid model option {key}.')
            safe[key] = value
    for option, limit in [('num_ctx', CONTEXT), ('num_predict', OUTPUT)]:
        value = options.get(option)
        safe[option] = value if type(value) is int and 0 < value <= limit else limit
    safe.setdefault('temperature', 0.2)
    payload['options'] = safe


def task_type(data):
    user_message = data.get('user_message') or data.get('parent_message') or {}
    messages = data.get('messages') or []
    latest = user_message or next((m for m in reversed(messages) if m.get('role') == 'user'), {})
    prompt = latest.get('content', '')
    if isinstance(prompt, list):
        prompt = '\n'.join(str(p.get('text', '')) for p in prompt if isinstance(p, dict) and p.get('type') == 'text')
    return _classifier.classify_intent(str(prompt)[:16000], messages=[*messages, user_message, data])


def choose(models, data):
    """Select only visible, installed base models. Prefer warm weights within a task."""
    kind = task_type(data)
    candidates = [m for m in models if m.get('ollama') and not m.get('preset')]
    if kind == CATEGORY_VISION:
        candidates = [m for m in candidates if 'vision' in m['ollama']['capabilities']]
    if not candidates:
        if kind == CATEGORY_VISION:
            raise HTTPException(400, 'No shared vision model is available. Use Scan text for documents.')
        raise HTTPException(404, 'Ask the administrator to share a local chat model.')

    def rank(m):
        name = m['id'].lower()
        coding = any(term in name for term in ('coder', 'code-', 'codex', 'starcoder', 'codestral'))
        reasoning = 'thinking' in m['ollama']['capabilities'] or any(
            term in name for term in ('deepseek-r1', 'reason', 'qwq')
        )
        if kind == CATEGORY_CODING:
            preferred = coding
        elif kind == CATEGORY_REASONING:
            preferred = reasoning
        else:
            preferred = kind == CATEGORY_VISION or not coding
        return (not preferred, not m.get('loaded'), m['ollama']['size'], name)

    selected = min(candidates, key=rank)
    reason = 'already loaded' if selected.get('loaded') else 'smallest suitable model'
    return selected['id'], {'category': kind, 'reason': f'{kind} · {reason}'}


def auto_descriptor(models):
    bases = [m for m in models if m.get('ollama') and not m.get('preset')]
    if bases:
        return {
            'id': AUTO_ID,
            'name': 'Auto · local',
            'object': 'model',
            'created': 0,
            'owned_by': 'local',
            'connection_type': 'local',
            'tags': [],
            'info': {
                'meta': {
                    'description': 'Choose an available local model for each message and reuse loaded weights where possible.',
                    'capabilities': {'vision': any('vision' in m['ollama']['capabilities'] for m in bases)},
                }
            },
        }
