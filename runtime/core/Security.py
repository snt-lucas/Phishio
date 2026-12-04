# Copyright (c) 2026 Lucas Lima (Back-end, Infraestrutura, Bancos de Dados e Cloud)
# e Pedro Lückeroth (Front-end). Todos os direitos reservados (All Rights Reserved).
# Permitidos leitura e modificação para fins acadêmicos; proibidos redistribuição e uso comercial.

"""Primitivas de segurança, controle de taxa, autenticação e sanitização de configuração do Phishio."""

from collections import OrderedDict, deque
import hmac
import json
import logging
import os
import re
import time
from typing import Iterable, Optional

from fastapi import HTTPException, Request

logger = logging.getLogger("PhishioSecurity")

_BASE_TRUSTED_PROXIES = frozenset({"127.0.0.1", "::1", "172.17.0.1", "172.18.0.1"})
_DEFAULT_ALLOWED_ORIGINS = ["http://localhost", "http://127.0.0.1"]
_DEV_FALLBACK_LGPD_SALT = "dev_local_salt_do_not_use_in_prod"
_MONGO_URI_CREDS_RE = re.compile(r"^(mongodb(?:\+srv)?://)([^/]+)@([^/]+)")
_dev_salt_warned = False


def is_production_env() -> bool:
    """Retorna True quando ENVIRONMENT indica ambiente de produção."""
    return os.getenv("ENVIRONMENT", "development").strip().lower() in (
        "prod",
        "production",
    )


def parse_csv_env(var_name: str, default: Iterable[str]) -> list[str]:
    """Lê uma variável CSV de ambiente e retorna itens limpos ou o padrão."""
    raw = os.getenv(var_name, "").strip()
    if not raw:
        return list(default)
    items = [item.strip() for item in raw.split(",") if item.strip()]
    return items if items else list(default)


def mask_mongo_uri(uri: str) -> str:
    """Redacta usuário e senha de URIs MongoDB antes de registrar em logs."""
    if not uri:
        return ""
    return _MONGO_URI_CREDS_RE.sub(r"\1***:***@\3", uri)


def get_trusted_proxies() -> set[str]:
    """Combina proxies locais/Docker com eventuais IPs definidos em TRUSTED_PROXIES."""
    extra = parse_csv_env("TRUSTED_PROXIES", [])
    return set(_BASE_TRUSTED_PROXIES).union(extra)


def get_allowed_origins() -> list[str]:
    """Retorna origens CORS permitidas a partir de ALLOWED_ORIGINS."""
    return parse_csv_env("ALLOWED_ORIGINS", _DEFAULT_ALLOWED_ORIGINS)


def get_allowed_origin_regex() -> Optional[str]:
    """Controla via ALLOW_ALL_CHROME_EXTENSIONS se qualquer extensão Chrome é aceita no CORS."""
    default_flag = "false" if is_production_env() else "true"
    enabled = os.getenv("ALLOW_ALL_CHROME_EXTENSIONS", default_flag).strip().lower()
    if enabled in ("1", "true", "yes", "on"):
        return r"^chrome-extension://.*"
    return None


def get_lgpd_salt() -> str:
    """Obtém o salt de anonimização LGPD falhando fechado em produção se ausente."""
    global _dev_salt_warned
    salt = os.getenv("LGPD_IP_SALT", "").strip()
    if salt:
        return salt
    if is_production_env():
        raise HTTPException(
            status_code=503,
            detail="Configuração de segurança LGPD ausente no servidor.",
        )
    if not _dev_salt_warned:
        logger.warning(
            "LGPD_IP_SALT não definido; usando salt padrão apenas para desenvolvimento local."
        )
        _dev_salt_warned = True
    return _DEV_FALLBACK_LGPD_SALT


def verify_api_key(request: Request) -> None:
    """Valida o header X-API-Key com comparação em tempo constante."""
    expected_key = os.getenv("PHISHIO_API_KEY", "").strip()
    if not expected_key:
        if is_production_env():
            raise HTTPException(
                status_code=503,
                detail="API Key de produção não configurada no servidor.",
            )
        return

    provided_key = request.headers.get("x-api-key", "")
    if not hmac.compare_digest(provided_key, expected_key):
        raise HTTPException(
            status_code=401,
            detail="API Key inválida ou ausente.",
        )


class InMemoryRateLimiter:
    """Limitador de taxa por janela deslizante em memória com teto de chaves rastreadas."""

    def __init__(self, max_tracked_keys: int = 10_000) -> None:
        self._max_tracked_keys = max(1, max_tracked_keys)
        self._buckets: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()

    def reset(self) -> None:
        """Limpa todo o histórico de requisições (uso principal em testes)."""
        self._buckets.clear()

    def _evict_if_needed(self, now: float, window_seconds: int) -> None:
        if len(self._buckets) < self._max_tracked_keys:
            return
        cutoff = now - window_seconds
        stale_keys = [
            key
            for key, timestamps in self._buckets.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for key in stale_keys:
            self._buckets.pop(key, None)

        while len(self._buckets) >= self._max_tracked_keys:
            self._buckets.popitem(last=False)

    def check(
        self, bucket: str, client_ip: str, limit: int, window_seconds: int = 60
    ) -> tuple[bool, int]:
        """Registra uma tentativa e retorna (permitido, retry_after_segundos)."""
        if limit <= 0:
            return False, max(1, window_seconds)

        now = time.monotonic()
        cutoff = now - window_seconds
        key = (bucket, client_ip or "unknown")

        timestamps = self._buckets.get(key)
        if timestamps is None:
            self._evict_if_needed(now, window_seconds)
            timestamps = deque()
            self._buckets[key] = timestamps
        else:
            self._buckets.move_to_end(key)

        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

        if len(timestamps) >= limit:
            retry_after = max(1, int(window_seconds - (now - timestamps[0])) + 1)
            return False, retry_after

        timestamps.append(now)
        return True, 0


class _PayloadTooLargeError(Exception):
    """Exceção interna para interromper leitura de stream acima do limite permitido."""


class RequestSizeLimitMiddleware:
    """Middleware ASGI puro que impõe limite máximo em bytes para corpos HTTP."""

    def __init__(self, app, max_bytes: Optional[int] = None) -> None:
        self.app = app
        self._fixed_max_bytes = max_bytes

    def _get_max_bytes(self) -> int:
        if self._fixed_max_bytes is not None:
            return self._fixed_max_bytes
        raw = os.getenv("MAX_REQUEST_BODY_BYTES", "1048576").strip()
        try:
            value = int(raw)
            return value if value > 0 else 1_048_576
        except ValueError:
            return 1_048_576

    async def _send_413(self, send) -> None:
        body = json.dumps({"detail": "Payload excede o limite máximo permitido."}).encode(
            "utf-8"
        )
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body, "more_body": False})

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        max_bytes = self._get_max_bytes()
        for header_name, header_value in scope.get("headers", []):
            if header_name.lower() == b"content-length":
                try:
                    if int(header_value.decode("ascii")) > max_bytes:
                        await self._send_413(send)
                        return
                except ValueError:
                    pass

        total_bytes = 0
        response_started = False

        async def wrapped_send(message) -> None:
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        async def limited_receive():
            nonlocal total_bytes
            message = await receive()
            if message.get("type") == "http.request":
                total_bytes += len(message.get("body", b""))
                if total_bytes > max_bytes:
                    raise _PayloadTooLargeError()
            return message

        try:
            await self.app(scope, limited_receive, wrapped_send)
        except _PayloadTooLargeError:
            if not response_started:
                await self._send_413(send)
            else:
                raise


class SecurityHeadersMiddleware:
    """Middleware ASGI puro que adiciona cabeçalhos defensivos e remove banners de servidor."""

    _EXTRA_HEADERS = (
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"no-referrer"),
        (b"cache-control", b"no-store"),
        (b"x-robots-tag", b"noindex, nofollow, noarchive"),
    )
    _STRIPPED_HEADERS = frozenset({b"x-powered-by", b"server"})

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def wrapped_send(message) -> None:
            if message.get("type") == "http.response.start":
                filtered = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k.lower() not in self._STRIPPED_HEADERS
                ]
                existing_names = {k.lower() for k, _ in filtered}
                for hdr_name, hdr_val in self._EXTRA_HEADERS:
                    if hdr_name not in existing_names:
                        filtered.append((hdr_name, hdr_val))
                message = {**message, "headers": filtered}
            await send(message)

        await self.app(scope, receive, wrapped_send)
