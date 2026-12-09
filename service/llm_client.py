"""Unified local-only OpenAI-compatible LLM client (Ollama + llama.cpp).

Strict privacy and safety boundaries:
- Loopback hosts only (`127.0.0.1`, `localhost`, `::1`): never sends player data to external APIs.
- Auto-discovers running local runtimes (explicit `LOCAL_LLM_URL` -> Ollama -> llama-server).
- Strips Qwen3 `<think>...</think>` blocks and JSON markdown fences before strict parsing.
- Bounded concurrency, short in-memory response cache, and clean fallback errors.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from service.config import get_settings

logger = logging.getLogger(__name__)

LOOPBACK_HOSTS = frozenset({'127.0.0.1', 'localhost', '::1'})
PREFERRED_MODEL_PREFIXES = (
    'qwen3:4b',
    'qwen3:8b',
    'qwen2.5:7b',
    'qwen2.5:3b',
    'gemma3:4b',
    'gemma4',
    'llama3.2',
    'qwen3',
)

PROBE_TIMEOUT_SECONDS = 1.2
CHAT_TIMEOUT_SECONDS = 35.0
MAX_CONCURRENT_REQUESTS = 4
MAX_RESPONSE_CHARS = 6000
RESPONSE_CACHE_TTL_SECONDS = 300.0
MAX_CACHE_ENTRIES = 128

_THINK_BLOCK_RE = re.compile(r'<think>.*?</think>', re.DOTALL | re.IGNORECASE)
_FENCE_RE = re.compile(r'```(?:json)?\s*\n?(.*?)\n?```', re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class LocalBackend:
    provider: str  # 'ollama' | 'llama_server' | 'custom_local'
    base_url: str
    model: str


def is_loopback_url(url: str) -> bool:
    """Allow only HTTP loopback endpoints so local inference never leaks externally."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return parsed.scheme in {'http', 'https'} and (parsed.hostname or '').lower() in LOOPBACK_HOSTS


def strip_thinking_and_fences(raw: str) -> str:
    """Remove Qwen3 thinking blocks and markdown code fences safely."""
    cleaned = _THINK_BLOCK_RE.sub('', str(raw or '')).strip()
    fence = _FENCE_RE.fullmatch(cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    return cleaned


def extract_json_object(raw: str) -> dict[str, Any]:
    """Parse a strict JSON object from model output, rejecting non-object payloads."""
    cleaned = strip_thinking_and_fences(raw)
    try:
        parsed = json.loads(cleaned)
    except ValueError:
        start = cleaned.find('{')
        end = cleaned.rfind('}')
        if start < 0 or end <= start:
            raise ValueError('JSON 객체를 찾을 수 없습니다.') from None
        parsed = json.loads(cleaned[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError('JSON 객체 형식이 아닙니다.')
    return parsed


def _pick_preferred_model(names: list[str], preferred: str | None = None) -> str | None:
    cleaned = [name.strip() for name in names if isinstance(name, str) and name.strip()]
    if not cleaned:
        return None
    if preferred:
        for name in cleaned:
            if name == preferred or name.startswith(preferred):
                return name
    lowered = [(name.lower(), name) for name in cleaned]
    for prefix in PREFERRED_MODEL_PREFIXES:
        for low, original in lowered:
            if low.startswith(prefix):
                return original
    return cleaned[0]


class LocalLLMClient:
    """Single shared local LLM client backing match briefs, climb plans, and RAG Q&A."""

    def __init__(self, http_client: httpx.AsyncClient | None = None):
        self.http_client: httpx.AsyncClient | None = http_client
        self._semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
        self._cache: dict[str, tuple[float, str]] = {}

    def set_client(self, client: httpx.AsyncClient | None) -> None:
        self.http_client = client

    def clear_cache(self) -> None:
        self._cache.clear()

    async def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        if not is_loopback_url(url):
            raise ValueError('로컬 루프백 주소(127.0.0.1/localhost)만 허용합니다.')
        client = self.http_client
        if client is not None and not getattr(client, 'is_closed', False):
            return await client.request(method, url, follow_redirects=False, **kwargs)
        async with httpx.AsyncClient(trust_env=False) as scoped:
            return await scoped.request(method, url, follow_redirects=False, **kwargs)

    async def _probe_ollama(self, base_url: str, preferred_model: str | None) -> LocalBackend | None:
        if not is_loopback_url(base_url):
            return None
        try:
            resp = await asyncio.wait_for(
                self._request('GET', f'{base_url}/api/tags', timeout=PROBE_TIMEOUT_SECONDS),
                timeout=PROBE_TIMEOUT_SECONDS,
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            models = [m.get('name', '') for m in data.get('models', []) if isinstance(m, dict)]
            chosen = _pick_preferred_model(models, preferred_model)
            if not chosen:
                return None
            return LocalBackend(provider='ollama', base_url=base_url, model=chosen)
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError):
            return None

    async def _probe_llama_server(self, base_url: str, preferred_model: str | None) -> LocalBackend | None:
        if not is_loopback_url(base_url):
            return None
        try:
            resp = await asyncio.wait_for(
                self._request('GET', f'{base_url}/health', timeout=PROBE_TIMEOUT_SECONDS),
                timeout=PROBE_TIMEOUT_SECONDS,
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            if not isinstance(data, dict) or data.get('status') != 'ok':
                return None
            model_name = preferred_model or 'Qwen3-4B-Q4_K_M'
            return LocalBackend(provider='llama_server', base_url=base_url, model=model_name)
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError):
            return None

    async def _probe_openai_models(self, base_url: str, preferred_model: str | None) -> LocalBackend | None:
        if not is_loopback_url(base_url):
            return None
        try:
            resp = await asyncio.wait_for(
                self._request('GET', f'{base_url}/v1/models', timeout=PROBE_TIMEOUT_SECONDS),
                timeout=PROBE_TIMEOUT_SECONDS,
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            ids = [m.get('id', '') for m in data.get('data', []) if isinstance(m, dict)]
            chosen = _pick_preferred_model(ids, preferred_model) or preferred_model
            if not chosen:
                return None
            return LocalBackend(provider='custom_local', base_url=base_url, model=chosen)
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError):
            return None

    async def discover_backend(self) -> LocalBackend | None:
        """Discover an active loopback local LLM daemon without blocking startup."""
        cfg = get_settings()
        preferred = cfg.LOCAL_LLM_MODEL

        # 1. Explicit LOCAL_LLM_URL override (Ollama, llama-server, or generic local OpenAI-compatible server)
        if cfg.LOCAL_LLM_URL:
            if not is_loopback_url(cfg.LOCAL_LLM_URL):
                logger.warning('Ignoring non-loopback LOCAL_LLM_URL for privacy safety')
                return None
            for probe in (self._probe_ollama, self._probe_llama_server, self._probe_openai_models):
                found = await probe(cfg.LOCAL_LLM_URL, preferred)
                if found is not None:
                    return found
            return None

        # 2. Auto-detect Ollama first (easiest local setup on macOS/Windows), then llama-server
        ollama = await self._probe_ollama(cfg.OLLAMA_URL, preferred)
        if ollama is not None:
            return ollama
        return await self._probe_llama_server(cfg.LLAMA_SERVER_URL, preferred)

    async def status(self) -> dict[str, Any]:
        backend = await self.discover_backend()
        if backend is None:
            return {
                'available': False,
                'provider': None,
                'model': None,
                'mode': 'grounded_fallback',
                'description': '로컬 LLM이 꺼져 있어 자체 97,000경기 DB 기반 근거 요약 모드로 동작합니다.',
                'setup_hint': 'ollama serve 후 ollama pull qwen3:4b 를 실행하면 로컬 AI 심화 코칭이 자동으로 켜집니다.',
            }
        provider_label = {'ollama': 'Ollama', 'llama_server': 'llama.cpp', 'custom_local': '로컬 서버'}.get(
            backend.provider, '로컬 LLM'
        )
        return {
            'available': True,
            'provider': backend.provider,
            'model': backend.model,
            'mode': 'local_llm',
            'description': f'로컬 AI 연결됨 ({provider_label} · {backend.model})',
            'setup_hint': None,
        }

    def _cache_key(self, backend: LocalBackend, messages: list[dict[str, str]], max_tokens: int) -> str:
        raw = json.dumps(
            {'p': backend.provider, 'm': backend.model, 'msg': messages, 'max': max_tokens},
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha256(raw.encode('utf-8')).hexdigest()

    def _cache_get(self, key: str) -> str | None:
        entry = self._cache.get(key)
        if entry is None:
            return None
        expires_at, content = entry
        if time.monotonic() > expires_at:
            self._cache.pop(key, None)
            return None
        return content

    def _cache_set(self, key: str, content: str) -> None:
        if len(self._cache) >= MAX_CACHE_ENTRIES:
            oldest_key = next(iter(self._cache))
            self._cache.pop(oldest_key, None)
        self._cache[key] = (time.monotonic() + RESPONSE_CACHE_TTL_SECONDS, content)

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 380,
        temperature: float = 0.2,
        json_mode: bool = False,
        use_cache: bool = True,
    ) -> tuple[str, LocalBackend]:
        """Execute a bounded local chat completion against the discovered loopback daemon."""
        backend = await self.discover_backend()
        if backend is None:
            raise RuntimeError('실행 중인 로컬 LLM 서버를 찾지 못했습니다.')

        cache_key = self._cache_key(backend, messages, max_tokens)
        if use_cache:
            cached = self._cache_get(cache_key)
            if cached is not None:
                return cached, backend

        payload: dict[str, Any] = {
            'model': backend.model,
            'messages': messages,
            'max_tokens': max_tokens,
            'temperature': temperature,
            'stream': False,
        }
        if json_mode:
            payload['response_format'] = {'type': 'json_object'}
        if backend.provider == 'llama_server':
            payload['chat_template_kwargs'] = {'enable_thinking': False}
            payload['cache_prompt'] = False

        async with self._semaphore:
            response = await self._request(
                'POST',
                f'{backend.base_url}/v1/chat/completions',
                json=payload,
                timeout=CHAT_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            data = response.json()

        try:
            content = data['choices'][0]['message']['content']
        except (KeyError, IndexError, TypeError):
            raise ValueError('로컬 모델 응답 형식이 올바르지 않습니다.') from None

        if not isinstance(content, str) or not content.strip() or len(content) > MAX_RESPONSE_CHARS:
            raise ValueError('로컬 모델 응답 길이가 허용 범위를 벗어났습니다.')

        cleaned = strip_thinking_and_fences(content)
        if use_cache:
            self._cache_set(cache_key, cleaned)
        return cleaned, backend

    async def chat_json(
        self,
        messages: list[dict[str, str]],
        *,
        max_tokens: int = 420,
        temperature: float = 0.15,
        use_cache: bool = True,
    ) -> tuple[dict[str, Any], LocalBackend]:
        raw, backend = await self.chat(
            messages,
            max_tokens=max_tokens,
            temperature=temperature,
            json_mode=True,
            use_cache=use_cache,
        )
        return extract_json_object(raw), backend


llm_client = LocalLLMClient()
