"""AI Hub 服务间集成（方式七自省验证）。

子应用持 AI Hub 签发凭证（用户 access_token）直连调用，
core/aihub_verify.verify_aihub_credential 向 AI Hub introspect 验证后
拿到 caller.user_id（= aihub_user_id），据此定位用户，供其拉取 AI 身份。
"""

import asyncio
import logging

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.database import async_session
from exceptions import UnauthorizedError
from models.db import AdminAuditLog, Department, User
from repositories import department_repo, user_repo
from services import (
    ai_key_service,
    litellm_client,
    trust_identity_service,
    user_service,
)

logger = logging.getLogger(__name__)

INTEGRATION_AUDIT_TYPE = "integration"
AIHUB_PROVIDER = "aihub"
_PROFILE_TIMEOUT_SECONDS = 5.0


async def _fetch_aihub_user_profile(
    aihub_user_id: str,
) -> dict[str, str | None] | None:
    """用服务级 AI_HUB_APP_KEY 拉取 AI Hub 用户档案；未配置或失败时返回 None 降级占位。"""
    base = (settings.ai_hub_url or "").strip().rstrip("/")
    key = (settings.ai_hub_app_key or "").strip()
    if not base or not key:
        return None
    url = f"{base}/api/v1/common/users/{aihub_user_id}"
    try:
        async with httpx.AsyncClient(
            timeout=_PROFILE_TIMEOUT_SECONDS, trust_env=False
        ) as client:
            resp = await client.get(url, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as exc:
        logger.warning(
            "fetch aihub user profile failed (%s): aihub_user_id=%s",
            type(exc).__name__,
            aihub_user_id,
        )
        return None
    if resp.status_code != 200:
        logger.warning(
            "fetch aihub user profile returned status=%s: aihub_user_id=%s",
            resp.status_code,
            aihub_user_id,
        )
        return None
    try:
        data = resp.json()
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    dept_raw = data.get("department_id")
    return {
        "username": str(data.get("username") or "").strip() or None,
        "email": str(data.get("email") or "").strip() or None,
        "real_name": str(data.get("real_name") or "").strip() or None,
        "phone": str(data.get("phone") or "").strip() or None,
        "department_id": str(dept_raw).strip() if dept_raw else None,
        "department_name": str(data.get("department_name") or "").strip() or None,
    }


async def upsert_aihub_user_with_profile(
    session: AsyncSession,
    aihub_user_id: str,
    profile: dict[str, str | None] | None,
) -> tuple[User, Department | None]:
    """按 AI Hub 档案（或占位兜底）upsert 本地用户并同步 AI Hub 部门关联。"""
    username = (profile or {}).get("username") or f"aihub_{aihub_user_id}"
    email = (profile or {}).get("email") or f"{aihub_user_id}@aihub.local"
    display_name = (profile or {}).get("real_name") or ""
    phone = (profile or {}).get("phone") or ""
    aihub_dept_id = (profile or {}).get("department_id")
    dept_name = (profile or {}).get("department_name")

    user = await user_repo.upsert_user_from_aihub(
        session,
        aihub_user_id=aihub_user_id,
        username=username,
        email=email,
        display_name=display_name,
        aihub_department_id=aihub_dept_id,
        phone=phone,
    )
    local_dept: Department | None = None
    if aihub_dept_id:
        local_dept = await department_repo.upsert_by_aihub_id(
            session, aihub_dept_id, dept_name
        )
        if local_dept is not None:
            await department_repo.set_user_aihub_department(
                session, user.id, local_dept.id
            )
    return user, local_dept


async def _upsert_integration_user(session: AsyncSession, aihub_user_id: str) -> User:
    """未知用户建档：优先从 AI Hub 补齐真实姓名/用户名/部门，失败降级为完整 id 占位。

    兜底占位名必须用**完整**的 AI Hub 用户 id：AI Hub 的用户 id 是 Mongo ObjectId，前 4 字节是
    秒级时间戳，`:8` 截断会让同一秒创建的两个人拿到同一个占位名。
    """
    profile = await _fetch_aihub_user_profile(aihub_user_id)
    user, local_dept = await upsert_aihub_user_with_profile(
        session, aihub_user_id, profile
    )
    # 不 provision 则新用户 personal 组恒为空；幂等，失败下次补建（同 SSO 路径容错）
    try:
        await user_service.provision_user_resources(session, user)
    except litellm_client.LiteLLMError:
        logger.exception("provision user resources failed, will retry next call")
    if local_dept is not None and not user.model_departments_initialized:
        try:
            await user_service.initialize_pending_model_access(session, user)
        except litellm_client.LiteLLMError:
            logger.exception(
                "initialize pending model access failed, will retry next call"
            )
    return user


async def get_user_by_aihub_id(session: AsyncSession, aihub_user_id: str) -> User:
    """按 aihub_user_id 定位用户；未知则建档（优先拉真实资料，失败降级占位）。"""
    user = await user_repo.find_user_by_aihub_user_id(session, aihub_user_id)
    if user is None:
        user = await _upsert_integration_user(session, aihub_user_id)
        # upsert/provision 路径必须显式落库（get_db 不自动 commit）
        await session.commit()
    return user


async def get_integration_identity_data(
    session: AsyncSession,
    *,
    provider: str,
    external_id: str,
    ip: str,
    claims: dict | None = None,
) -> dict:
    """按外部身份返回用户全量 AI 身份（复用 web 端 get_my_keys），并异步落审计。

    凭证验证已完成：AI Hub 走自省，信任方走本地 JWKS 验签。
    """
    if provider == AIHUB_PROVIDER:
        user = await get_user_by_aihub_id(session, external_id)
    else:
        if claims is None:
            raise UnauthorizedError("缺少信任方凭证声明")
        user = await trust_identity_service.resolve_user(session, claims)
        # 可能新建用户/建档，必须显式落库（get_db 不自动 commit）
        await session.commit()
    if not user.is_active:
        logger.warning(
            "integration identity rejected: user disabled: provider=%s id=%s",
            provider,
            external_id,
        )
        raise UnauthorizedError("用户已禁用")

    data = await ai_key_service.get_my_keys(session, user.id)
    key_count = sum(len(items or []) for items in data.values())
    asyncio.create_task(
        record_identity_pull_audit(
            user_id=user.id,
            username=user.username,
            provider=provider,
            external_id=external_id,
            ip=ip,
            key_count=key_count,
        )
    )
    return data


async def record_identity_pull_audit(
    *,
    user_id: int,
    username: str,
    provider: str,
    external_id: str,
    ip: str,
    key_count: int,
) -> None:
    """敏感 key 外流事件写入管理员审计日志（不记 key 明文）。失败仅告警不影响业务。"""
    detail = {
        "provider": provider,
        "external_id": external_id,
        "key_count": key_count,
    }
    if provider == AIHUB_PROVIDER:
        # 兼容历史审计口径
        detail["aihub_user_id"] = external_id
    for attempt in range(2):
        try:
            async with async_session() as session:
                session.add(
                    AdminAuditLog(
                        user_id=user_id,
                        username=username,
                        identity_type=INTEGRATION_AUDIT_TYPE,
                        method="GET",
                        path="/api/v1/integration/identity",
                        action="集成拉取用户 AI 身份",
                        status_code=200,
                        ip=ip,
                        detail=detail,
                    )
                )
                await session.commit()
            return
        except Exception:  # noqa: BLE001
            if attempt == 0:
                await asyncio.sleep(0.2)
                continue
            logger.warning("write integration audit log failed", exc_info=True)
