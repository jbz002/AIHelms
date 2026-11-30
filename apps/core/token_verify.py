"""外部 JWT 验签（JWKS 缓存），供 OIDC 登录与集成信任方共用。

- JWKS 按 URL 缓存 1 小时；IdP 不可达时 fail-closed（UnauthorizedError）。
- 拒绝 HS* 对称签名（JWKS 场景只接受非对称算法）。
- 只做签名与 iss/aud/exp 校验，业务 claim 与 nonce 由调用方处理。
"""

import logging
import time

import httpx
from jose import jwk, jwt
from jose.exceptions import JWTError

from core.config import settings
from exceptions import UnauthorizedError

logger = logging.getLogger(__name__)

JWKS_TTL_SECONDS = 3600

_jwks_cache: dict[str, tuple[float, dict]] = {}


def reset_caches() -> None:
    _jwks_cache.clear()


async def load_jwks(url: str, *, timeout: float | None = None) -> dict:
    now = time.monotonic()
    cached = _jwks_cache.get(url)
    if cached and now - cached[0] < JWKS_TTL_SECONDS:
        return cached[1]
    try:
        async with httpx.AsyncClient(
            timeout=timeout or settings.oidc_timeout_seconds
        ) as client:
            response = await client.get(url)
    except httpx.HTTPError:
        logger.warning("jwks unreachable: url=%s", url, exc_info=True)
        raise UnauthorizedError("身份源不可用")
    if response.status_code != 200:
        logger.warning("jwks failed: url=%s status=%s", url, response.status_code)
        raise UnauthorizedError("身份源不可用")
    raw = response.json()
    _jwks_cache[url] = (now, raw)
    return raw


def select_jwk(jwks: dict, kid: str | None) -> dict:
    keys = jwks.get("keys") or []
    if kid:
        for key in keys:
            if key.get("kid") == kid:
                return key
    if len(keys) == 1:
        return keys[0]
    raise UnauthorizedError("身份源签名密钥不匹配")


async def verify_jwt(
    token: str,
    *,
    issuer: str,
    audience: str,
    jwks_url: str,
    timeout: float | None = None,
) -> dict:
    try:
        header = jwt.get_unverified_header(token)
        algorithm = header.get("alg") or "RS256"
        if algorithm.upper().startswith("HS"):
            raise UnauthorizedError("身份源签名算法不受支持")
        key = jwk.construct(
            select_jwk(await load_jwks(jwks_url, timeout=timeout), header.get("kid")),
            algorithm,
        )
        return jwt.decode(
            token,
            key,
            algorithms=[algorithm],
            audience=audience or None,
            issuer=issuer or None,
            options={"verify_at_hash": False},
        )
    except JWTError:
        logger.warning("jwt verify failed: issuer=%s", issuer, exc_info=True)
        raise UnauthorizedError("身份令牌校验失败")
