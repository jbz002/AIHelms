import logging

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.security import create_access_token
from exceptions import NotFoundError, UnauthorizedError
from models.db import Permission, RolePermission, User, UserRole
from repositories import department_repo, user_repo
from services import litellm_client, user_service

from core.time_utils import fmt_local_time

logger = logging.getLogger(__name__)


async def _upsert_and_sign(
    session: AsyncSession,
    aihub_user: dict,
    app_roles: list[str],
    phone: str = "",
) -> tuple[str, User]:
    """upsert 本地用户档案 + 签本地 JWT。OAuth2/Ticket 两条登录链共用后半段。"""
    aihub_user_id = str(aihub_user["id"])
    email = aihub_user.get("email") or f"{aihub_user_id}@aihub.local"
    username = aihub_user.get("username") or f"aihub_{aihub_user_id}"
    # 兜底名用完整 id，不用 id[:8]：ObjectId 前 8 位是秒级时间戳，同一秒创建的两个人会撞名，
    # 而 upsert 会按用户名复用旧账号 → 后者被并进前者（见 integration_service 同处注释）。
    user = await user_repo.upsert_user_from_aihub(
        session,
        aihub_user_id=aihub_user_id,
        username=username,
        email=email,
        display_name=aihub_user.get("real_name") or "",
        aihub_department_id=(
            str(aihub_user["department_id"])
            if aihub_user.get("department_id")
            else None
        ),
        phone=phone,
    )

    # 同步 AIHub 部门到本地 departments + user_departments（让 /me 的 departments 关系有数据）
    # aihub 三个用户信息接口均返 department_name，ticket/oauth2 两条路径统一从 aihub_user 取
    aihub_dept_id = aihub_user.get("department_id")
    local_dept = (
        await department_repo.upsert_by_aihub_id(
            session, str(aihub_dept_id), aihub_user.get("department_name")
        )
        if aihub_dept_id
        else None
    )
    await department_repo.set_user_aihub_department(
        session, user.id, local_dept.id if local_dept else None
    )

    # is_admin 由 app_roles 映射，permissions 仍走本地 RBAC
    token = await issue_login_token(
        session,
        user,
        is_admin=settings.ai_hub_admin_role in app_roles,
        extra_claims={"aihub_user_id": aihub_user_id, "app_roles": app_roles},
    )
    # SSO 首登部门初始模型授权（一次性，调部门不重复发放）。key 未建成时
    # initialize_pending_model_access 自行跳过，下次登录重试。
    if local_dept and not user.model_departments_initialized:
        try:
            await user_service.initialize_pending_model_access(session, user)
            await session.commit()
        except litellm_client.LiteLLMError:
            logger.exception(
                "initialize pending model access failed, will retry next login"
            )
    return token, user


async def issue_login_token(
    session: AsyncSession,
    user: User,
    *,
    is_admin: bool,
    extra_claims: dict,
) -> str:
    """签本地 JWT 并补建 LiteLLM 账号/个人主 Key（各 SSO 登录链共用）。"""
    permissions = await get_user_permissions(session, user.id)
    token_data = {
        "sub": str(user.id),
        "username": user.username,
        "is_admin": is_admin,
        "permissions": permissions,
        **extra_claims,
    }
    token = create_access_token(token_data)
    # get_db 依赖不自动 commit，SSO upsert 必须显式落库（否则请求结束回滚，用户档案丢失）
    await session.commit()
    try:
        await user_service.provision_user_resources(session, user)
    except litellm_client.LiteLLMError:
        logger.exception("provision user resources failed, will retry next login")
    return token


async def oauth2_login(session: AsyncSession, code: str) -> tuple[str, User]:
    """OAuth2 授权码登录（独立打开应用场景）。code → /token → /me 补 app_roles+phone。"""
    if not settings.ai_hub_url:
        raise RuntimeError("AI Hub 未配置(ai_hub_url 为空)")

    base = settings.ai_hub_url.rstrip("/")
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(f"{base}/api/v1/auth/token", json={"code": code})
        if resp.status_code != 200:
            logger.warning(
                "aihub token exchange failed: status=%s body=%s",
                resp.status_code,
                resp.text,
            )
            raise UnauthorizedError("授权码无效或已过期")
        data = resp.json()
        aihub_token = data["access_token"]
        aihub_user = data["user"]

        # /token user 无 app_roles/phone，补调 /me（app_code 触发 app_roles 返回）
        # department_name 三个接口都返，无需再单独调 /departments/{id}
        app_roles: list[str] = []
        phone: str = ""
        me = await client.get(
            f"{base}/api/v1/auth/me",
            params={"app_code": settings.ai_hub_app_code},
            headers={"Authorization": f"Bearer {aihub_token}"},
        )
        if me.status_code == 200:
            me_data = me.json()
            app_roles = list(me_data.get("app_roles") or [])
            phone = me_data.get("phone") or ""
            # /me 比 /token user 字段更全，优先用它（含 department_name）
            aihub_user = me_data

    return await _upsert_and_sign(session, aihub_user, app_roles, phone)


async def ticket_login(session: AsyncSession, ticket: str) -> tuple[str, User]:
    """Ticket 登录（从 AI Hub 跳转场景）。ticket → /verify-ticket（带 app_code）直接返 user+app_roles。"""
    if not settings.ai_hub_url:
        raise RuntimeError("AI Hub 未配置(ai_hub_url 为空)")

    base = settings.ai_hub_url.rstrip("/")
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(
            f"{base}/api/v1/auth/verify-ticket",
            json={"ticket": ticket, "app_code": settings.ai_hub_app_code},
        )
        if resp.status_code != 200:
            logger.warning(
                "aihub ticket verify failed: status=%s body=%s",
                resp.status_code,
                resp.text,
            )
            raise UnauthorizedError("Ticket 无效或已过期")
        aihub_user = resp.json()
        app_roles = list(aihub_user.get("app_roles") or [])

    # verify-ticket 不返 access_token/phone；phone 留空（不覆盖已有关键档案）
    return await _upsert_and_sign(session, aihub_user, app_roles, phone="")


async def get_user_permissions(session: AsyncSession, user_id: int) -> list[str]:
    result = await session.execute(
        select(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(UserRole, UserRole.role_id == RolePermission.role_id)
        .where(UserRole.user_id == user_id)
        .distinct()
    )
    return list(result.scalars().all())


async def get_current_user_info(session: AsyncSession, user_id: int) -> dict:
    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise NotFoundError("user", user_id)
    permissions = await get_user_permissions(session, user_id)
    departments = [
        {"id": ud.department.id, "name": ud.department.name}
        for ud in user.departments
        if ud.department
    ]
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "phone": user.phone,
        "display_name": user.display_name,
        "avatar": user.avatar,
        "position": user.position,
        "is_active": user.is_active,
        "is_admin": user.is_admin,
        "created_at": fmt_local_time(user.created_at),
        "permissions": permissions,
        "roles": [
            {
                "id": ur.role.id,
                "name": ur.role.name,
                "display_name": ur.role.display_name,
            }
            for ur in user.roles
        ],
        "departments": departments,
    }


def list_login_providers() -> dict:
    """登录页可用的身份源（公开信息，不含任何凭据）。"""
    return {
        "aihub": {
            "enabled": bool(settings.ai_hub_url),
            "display_name": "AI Hub",
        },
        "oidc": {
            "enabled": settings.oidc_enabled,
            "display_name": settings.oidc_display_name,
        },
    }
