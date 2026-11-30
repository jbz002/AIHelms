"""集成信任方：不走 AI Hub 的外部平台用户令牌验证（形态 A）。

对方平台用户登录后，其服务端签发**短时用户 JWT**（`sub`=对方用户 ID、
`aud`=AIHelms、`iss`=配置的 issuer），AIHelms 用对方 JWKS 本地验签，
按 `(provider, sub)` 映射本地用户，供 `/integration/identity` 返回该用户 AI 身份。

约束：
- 只接受用户维度令牌（必须有 `sub` 与 `exp`），服务态令牌一律拒；
- 令牌有效期不得超过 `INTEGRATION_TRUST_MAX_TTL_SECONDS`（默认 300s），
  以弥补本地验签没有实时吊销能力；
- 用户首次出现自动建档并开通个人主 key（同 AI Hub 通道）。
"""

import logging
import time

from sqlalchemy.ext.asyncio import AsyncSession

from core import token_verify
from core.config import settings
from exceptions import UnauthorizedError
from models.db import User
from services import external_identity_service, litellm_client, user_service

logger = logging.getLogger(__name__)


def enabled() -> bool:
    return settings.integration_trust_enabled


def provider_name() -> str:
    return settings.integration_trust_provider or "partner"


def email_from_claims(claims: dict) -> str:
    value = claims.get(settings.integration_trust_email_claim)
    return str(value).strip() if value else ""


async def verify_token(token: str) -> dict:
    claims = await token_verify.verify_jwt(
        token,
        issuer=settings.integration_trust_issuer,
        audience=settings.integration_trust_audience,
        jwks_url=settings.integration_trust_jwks_url,
        timeout=settings.oidc_timeout_seconds,
    )
    if not str(claims.get("sub") or "").strip():
        raise UnauthorizedError("凭证缺少用户标识")
    expires_at = claims.get("exp")
    if expires_at is None:
        raise UnauthorizedError("凭证缺少有效期")
    remaining = int(expires_at) - int(time.time())
    if remaining > settings.integration_trust_max_ttl_seconds:
        logger.warning("trust token ttl too long: remaining=%s", remaining)
        raise UnauthorizedError("凭证有效期过长")
    return claims


async def resolve_user(session: AsyncSession, claims: dict) -> User:
    external_id = str(claims["sub"]).strip()
    user, created = await external_identity_service.resolve_user(
        session,
        provider=provider_name(),
        external_id=external_id,
        email=email_from_claims(claims),
        display_name=str(claims.get("name") or "").strip(),
        local_email_domain="trust.local",
    )
    if created:
        # 不 provision 则新用户 personal 组恒为空；幂等，失败下次补建
        try:
            await user_service.provision_user_resources(session, user)
        except litellm_client.LiteLLMError:
            logger.exception("provision user resources failed, will retry next call")
    return user
