"""OpenID Connect 登录（授权码 + PKCE，与 AI Hub 并存）。

- discovery / JWKS 进程内缓存 1 小时，IdP 不可达时 fail-closed。
- state + PKCE verifier + nonce 存 Redis（一次性消费），防 CSRF 与授权码拦截。
- ID Token 用 JWKS 验签并校验 iss / aud / exp / nonce；缺失的档案字段回退 userinfo。
- 用户按 (provider="oidc", sub) 绑定到本地用户；新用户按 email 复用同名账号，否则建档。
"""

import base64
import hashlib
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
from jose import jwk, jwt
from jose.exceptions import JWTError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.redis_client import get_redis
from exceptions import UnauthorizedError
from models.db import User
from repositories import user_external_identity_repo, user_repo
from services import auth_service

logger = logging.getLogger(__name__)

PROVIDER = "oidc"
_STATE_PREFIX = "aihelms:oidc:state:"
_DISCOVERY_TTL_SECONDS = 3600
_JWKS_TTL_SECONDS = 3600

_discovery_cache: tuple[float, "OidcDiscovery"] | None = None
_jwks_cache: tuple[float, dict] | None = None


@dataclass(frozen=True)
class OidcDiscovery:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str
    userinfo_endpoint: str


def reset_caches() -> None:
    """清空 discovery/JWKS 缓存（配置变更或测试用）。"""
    global _discovery_cache, _jwks_cache
    _discovery_cache = None
    _jwks_cache = None


def _discovery_url() -> str:
    if settings.oidc_discovery_url:
        return settings.oidc_discovery_url
    return f"{settings.oidc_issuer.rstrip('/')}/.well-known/openid-configuration"


async def _get_json(url: str) -> dict:
    async with httpx.AsyncClient(timeout=settings.oidc_timeout_seconds) as client:
        response = await client.get(url)
    if response.status_code != 200:
        logger.warning(
            "oidc endpoint failed: url=%s status=%s", url, response.status_code
        )
        raise UnauthorizedError("身份源不可用")
    return response.json()


async def load_discovery() -> OidcDiscovery:
    global _discovery_cache
    now = time.monotonic()
    if _discovery_cache and now - _discovery_cache[0] < _DISCOVERY_TTL_SECONDS:
        return _discovery_cache[1]
    try:
        raw = await _get_json(_discovery_url())
    except (httpx.HTTPError, ValueError):
        logger.warning("oidc discovery unreachable", exc_info=True)
        raise UnauthorizedError("身份源不可用")
    missing = [
        key
        for key in ("issuer", "authorization_endpoint", "token_endpoint", "jwks_uri")
        if not raw.get(key)
    ]
    if missing:
        logger.warning("oidc discovery missing keys: %s", missing)
        raise UnauthorizedError("身份源配置不完整")
    if settings.oidc_issuer and raw["issuer"].rstrip(
        "/"
    ) != settings.oidc_issuer.rstrip("/"):
        logger.warning(
            "oidc issuer mismatch: configured=%s actual=%s",
            settings.oidc_issuer,
            raw["issuer"],
        )
        raise UnauthorizedError("身份源校验失败")
    discovery = OidcDiscovery(
        issuer=raw["issuer"],
        authorization_endpoint=raw["authorization_endpoint"],
        token_endpoint=raw["token_endpoint"],
        jwks_uri=raw["jwks_uri"],
        userinfo_endpoint=raw.get("userinfo_endpoint") or "",
    )
    _discovery_cache = (now, discovery)
    return discovery


async def _load_jwks() -> dict:
    global _jwks_cache
    now = time.monotonic()
    if _jwks_cache and now - _jwks_cache[0] < _JWKS_TTL_SECONDS:
        return _jwks_cache[1]
    discovery = await load_discovery()
    try:
        raw = await _get_json(discovery.jwks_uri)
    except (httpx.HTTPError, ValueError):
        logger.warning("oidc jwks unreachable", exc_info=True)
        raise UnauthorizedError("身份源不可用")
    _jwks_cache = (now, raw)
    return raw


def build_code_challenge(verifier: str) -> str:
    """RFC 7636 S256：base64url(sha256(verifier))，去掉 padding。"""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


async def build_authorize_url(redirect_uri: str) -> str:
    if not settings.oidc_enabled:
        raise UnauthorizedError("未启用 OpenID Connect 登录")
    discovery = await load_discovery()
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    nonce = secrets.token_urlsafe(32)
    state_payload = json.dumps(
        {"verifier": verifier, "nonce": nonce, "redirect_uri": redirect_uri}
    )
    await get_redis().set(
        _STATE_PREFIX + state, state_payload, ex=settings.oidc_state_ttl_seconds
    )
    params = {
        "response_type": "code",
        "client_id": settings.oidc_client_id,
        "redirect_uri": redirect_uri,
        "scope": settings.oidc_scopes,
        "state": state,
        "nonce": nonce,
        "code_challenge": build_code_challenge(verifier),
        "code_challenge_method": "S256",
    }
    return f"{discovery.authorization_endpoint}?{urlencode(params)}"


async def _consume_state(state: str) -> dict:
    raw = await get_redis().getdel(_STATE_PREFIX + state)
    if not raw:
        raise UnauthorizedError("登录状态已失效，请重新登录")
    return json.loads(raw)


async def _exchange_code(code: str, verifier: str, redirect_uri: str) -> dict:
    discovery = await load_discovery()
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "client_id": settings.oidc_client_id,
        "code_verifier": verifier,
    }
    if settings.oidc_client_secret:
        form["client_secret"] = settings.oidc_client_secret
    try:
        async with httpx.AsyncClient(timeout=settings.oidc_timeout_seconds) as client:
            response = await client.post(
                discovery.token_endpoint,
                data=form,
                headers={"Accept": "application/json"},
            )
    except httpx.HTTPError:
        logger.warning("oidc token exchange unreachable", exc_info=True)
        raise UnauthorizedError("身份源不可用")
    if response.status_code != 200:
        logger.warning("oidc token exchange failed: status=%s", response.status_code)
        raise UnauthorizedError("授权码无效或已过期")
    body = response.json()
    if not body.get("id_token"):
        raise UnauthorizedError("身份源未返回 id_token")
    return body


def _select_jwk(jwks: dict, kid: str | None) -> dict:
    keys = jwks.get("keys") or []
    if kid:
        for key in keys:
            if key.get("kid") == kid:
                return key
    if len(keys) == 1:
        return keys[0]
    raise UnauthorizedError("身份源签名密钥不匹配")


async def verify_id_token(id_token: str, expected_nonce: str) -> dict:
    discovery = await load_discovery()
    try:
        header = jwt.get_unverified_header(id_token)
        algorithm = header.get("alg") or "RS256"
        if algorithm.upper().startswith("HS"):
            raise UnauthorizedError("身份源签名算法不受支持")
        key = jwk.construct(
            _select_jwk(await _load_jwks(), header.get("kid")), algorithm
        )
        claims = jwt.decode(
            id_token,
            key,
            algorithms=[algorithm],
            audience=settings.oidc_client_id,
            issuer=discovery.issuer,
            options={"verify_at_hash": False},
        )
    except JWTError:
        logger.warning("oidc id token verify failed", exc_info=True)
        raise UnauthorizedError("身份令牌校验失败")
    if claims.get("nonce") != expected_nonce:
        raise UnauthorizedError("身份令牌校验失败")
    return claims


async def _fetch_userinfo(access_token: str) -> dict:
    discovery = await load_discovery()
    if not discovery.userinfo_endpoint or not access_token:
        return {}
    try:
        async with httpx.AsyncClient(timeout=settings.oidc_timeout_seconds) as client:
            response = await client.get(
                discovery.userinfo_endpoint,
                headers={"Authorization": f"Bearer {access_token}"},
            )
    except httpx.HTTPError:
        logger.warning("oidc userinfo unreachable", exc_info=True)
        return {}
    return response.json() if response.status_code == 200 else {}


def claim_str(claims: dict, name: str) -> str:
    value = claims.get(name)
    return str(value).strip() if value else ""


def roles_from_claims(claims: dict) -> list[str]:
    raw = claims.get(settings.oidc_roles_claim) or []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw if item]


def is_admin_from_claims(claims: dict) -> bool:
    admin_roles = {
        role.strip() for role in settings.oidc_admin_roles.split(",") if role.strip()
    }
    return bool(admin_roles & set(roles_from_claims(claims)))


def _safe_local_id(external_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", external_id)


async def _unique_username(session: AsyncSession, base: str, external_id: str) -> str:
    candidate = (base or f"oidc_{_safe_local_id(external_id)[:16]}")[:64]
    if await user_repo.find_user_by_username(session, candidate) is None:
        return candidate
    suffix = _safe_local_id(external_id)[:8]
    return f"{candidate[: 64 - len(suffix) - 1]}_{suffix}"


async def resolve_user(session: AsyncSession, claims: dict) -> User:
    external_id = claim_str(claims, "sub")
    if not external_id:
        raise UnauthorizedError("身份源未返回用户标识")
    email = claim_str(claims, settings.oidc_email_claim)
    display_name = claim_str(claims, settings.oidc_name_claim)
    username = claim_str(claims, settings.oidc_username_claim)

    identity = await user_external_identity_repo.find_by_provider_external(
        session, PROVIDER, external_id
    )
    if identity is not None:
        user = await user_repo.find_user_by_id(session, identity.user_id)
        if user is not None:
            if display_name:
                user.display_name = display_name
            if email and not identity.email:
                identity.email = email
            await session.flush()
            return user

    # 首次登录：优先复用同 email 的本地账号（同一人在 AI Hub 与 OIDC 各有一套身份时合并）
    user = await user_repo.find_user_by_email(session, email) if email else None
    if user is None:
        user = User(
            username=await _unique_username(session, username, external_id),
            email=email or f"oidc_{_safe_local_id(external_id)[:32]}@oidc.local",
            hashed_password="!",
            display_name=display_name,
            is_active=True,
        )
        session.add(user)
        await session.flush()
    await user_external_identity_repo.create(
        session,
        user_id=user.id,
        provider=PROVIDER,
        external_id=external_id,
        email=email,
    )
    return user


async def login_with_code(
    session: AsyncSession, code: str, state: str
) -> tuple[str, User]:
    if not settings.oidc_enabled:
        raise UnauthorizedError("未启用 OpenID Connect 登录")
    state_payload = await _consume_state(state)
    token_body = await _exchange_code(
        code, state_payload["verifier"], state_payload["redirect_uri"]
    )
    claims = dict(await verify_id_token(token_body["id_token"], state_payload["nonce"]))
    if not claim_str(claims, settings.oidc_email_claim):
        claims.update(await _fetch_userinfo(token_body.get("access_token", "")))

    user = await resolve_user(session, claims)
    if not user.is_active:
        logger.warning("oidc login rejected: user disabled: %s", user.id)
        raise UnauthorizedError("用户已禁用")
    token = await auth_service.issue_login_token(
        session,
        user,
        is_admin=is_admin_from_claims(claims),
        extra_claims={
            "auth_provider": PROVIDER,
            "external_id": claim_str(claims, "sub"),
            "roles": roles_from_claims(claims),
        },
    )
    return token, user
