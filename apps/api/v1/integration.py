"""AIHelms 集成端点。

支持两类信任源：
1. AI Hub 自省（原方式七）：Bearer 原样转发 AI Hub `/auth/introspect`；
2. 集成信任方（形态 A）：对方平台签发的短时用户 JWT，AIHelms 用其 JWKS 本地验签。
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from jose import jwt
from jose.exceptions import JWTError
from sqlalchemy.ext.asyncio import AsyncSession

from core.aihub_verify import verify_aihub_credential
from core.config import settings
from core.deps import get_db
from services import integration_service, trust_identity_service

router = APIRouter(prefix="/integration", tags=["服务集成"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def _unverified_issuer(token: str) -> str | None:
    try:
        return jwt.get_unverified_claims(token).get("iss")
    except JWTError:
        return None


async def verify_integration_caller(request: Request) -> dict:
    """先按信任方本地验签，再回退 AI Hub 自省。

    未验签 `iss` 命中信任方 issuer 时只走本地验签：过期/签名错误直接 401，
    不回落 AI Hub，避免错误语义被掩盖成「凭证无效」。
    """
    authorization = request.headers.get("Authorization", "")
    token = (
        authorization.split(" ", 1)[1] if authorization.startswith("Bearer ") else ""
    )
    if token and trust_identity_service.enabled():
        if _unverified_issuer(token) == settings.integration_trust_issuer:
            claims = await trust_identity_service.verify_token(token)
            return {
                "caller_type": "user",
                "provider": trust_identity_service.provider_name(),
                "user_id": str(claims["sub"]).strip(),
                "claims": claims,
            }
    caller = await verify_aihub_credential(request)
    caller["provider"] = integration_service.AIHUB_PROVIDER
    caller["claims"] = None
    return caller


@router.get("/identity", summary="拉取用户 AI 身份")
async def get_integration_identity_keys(
    request: Request,
    caller: dict = Depends(verify_integration_caller),
    session: AsyncSession = Depends(get_db),
):
    if caller.get("caller_type") != "user":
        raise HTTPException(status_code=403, detail="个人数据需用户凭证")
    external_id = str(caller.get("user_id") or "").strip()
    if not external_id:
        raise HTTPException(status_code=401, detail="凭证未携带用户身份")
    data = await integration_service.get_integration_identity_data(
        session,
        provider=caller.get("provider") or integration_service.AIHUB_PROVIDER,
        external_id=external_id,
        claims=caller.get("claims"),
        ip=_client_ip(request),
    )
    return {"code": 200, "message": "ok", "data": data}
