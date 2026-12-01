"""AI Hub 服务间集成（方式七自省验证）。

子应用持 AI Hub 签发凭证（用户 access_token）直连调用，
core/aihub_verify.verify_aihub_credential 向 AI Hub introspect 验证后
拿到 caller.user_id（= aihub_user_id），据此定位用户，供其拉取 AI 身份。
"""

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from core.database import async_session
from exceptions import UnauthorizedError
from models.db import AdminAuditLog, User
from repositories import user_repo
from services import (
    ai_key_service,
    litellm_client,
    trust_identity_service,
    user_service,
)

logger = logging.getLogger(__name__)

INTEGRATION_AUDIT_TYPE = "integration"
AIHUB_PROVIDER = "aihub"


async def _upsert_integration_user(session: AsyncSession, aihub_user_id: str) -> User:
    """未知用户占位建档（同 SSO 首登占位逻辑）；后续 SSO 登录会补全档案。

    占位用户名必须用**完整**的 AI Hub 用户 id：AI Hub 的用户 id 是 Mongo ObjectId，前 4 字节是
    秒级时间戳，`:8` 截断会让同一秒创建的两个人拿到同一个占位名；而 upsert 在 aihub_user_id
    未命中时会按用户名复用旧账号，于是后者被并进前者（拿到前者的个人模型 key、额度记在前者
    账上，PDP 又按 aihub_user_id 查不到本人 → 一律 no_grant）。批量导入员工时尤其容易成批触发。
    """
    user = await user_repo.upsert_user_from_aihub(
        session,
        aihub_user_id=aihub_user_id,
        username=f"aihub_{aihub_user_id}",
        email=f"{aihub_user_id}@aihub.local",
        display_name="",
        aihub_department_id=None,
        phone="",
    )
    # 不 provision 则新用户 personal 组恒为空；幂等，失败下次补建（同 SSO 路径容错）
    try:
        await user_service.provision_user_resources(session, user)
    except litellm_client.LiteLLMError:
        logger.exception("provision user resources failed, will retry next call")
    return user


async def get_user_by_aihub_id(session: AsyncSession, aihub_user_id: str) -> User:
    """按 aihub_user_id 定位用户；未知则占位建档（同 SSO 首登占位逻辑）。"""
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
