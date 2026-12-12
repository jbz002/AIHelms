"""外部身份 → 本地用户映射（OIDC 登录与集成信任方共用）。

绑定顺序：
1. (provider, external_id) 已绑定 → 复用；
2. 首次登录且带 email → 复用同 email 的本地账号（同一人跨身份源合并）；
3. 都没有 → 新建用户并绑定。
"""

import hashlib
import re

from sqlalchemy.ext.asyncio import AsyncSession

from models.db import User
from repositories import user_external_identity_repo, user_repo

_SAFE_ASCII_RE = re.compile(r"^[A-Za-z0-9_.-]+$")


def safe_local_id(external_id: str) -> str:
    """把外部 id 转成可放进 username/email 的字符集，避免非法字符入库。"""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", external_id)


def _stable_id_slug(external_id: str, max_len: int = 16) -> str:
    """生成稳定的纯 ASCII 标识段；含非 ASCII（如中文姓名）或超长时改用短哈希避免撞名。"""
    if (
        _SAFE_ASCII_RE.fullmatch(external_id)
        and len(external_id) <= max_len
        and any(ch.isalnum() for ch in external_id)
    ):
        return external_id
    return hashlib.sha256(external_id.encode("utf-8")).hexdigest()[: min(12, max_len)]


async def unique_username(
    session: AsyncSession, base: str, external_id: str, prefix: str
) -> str:
    candidate = (base or f"{prefix}_{_stable_id_slug(external_id, 16)}")[:64]
    if await user_repo.find_user_by_username(session, candidate) is None:
        return candidate
    digest = hashlib.sha256(f"{prefix}:{external_id}".encode("utf-8")).hexdigest()[:8]
    fallback = f"{candidate[: 64 - len(digest) - 1]}_{digest}"
    if await user_repo.find_user_by_username(session, fallback) is None:
        return fallback
    seq = 2
    while True:
        suffix = f"_{digest}_{seq}"
        numbered = f"{candidate[: 64 - len(suffix)]}{suffix}"
        if await user_repo.find_user_by_username(session, numbered) is None:
            return numbered
        seq += 1


async def resolve_user(
    session: AsyncSession,
    *,
    provider: str,
    external_id: str,
    email: str = "",
    display_name: str = "",
    username: str = "",
    local_email_domain: str = "external.local",
) -> tuple[User, bool]:
    """定位/创建本地用户，返回 (用户, 是否本次新建)。"""
    identity = await user_external_identity_repo.find_by_provider_external(
        session, provider, external_id
    )
    if identity is not None:
        user = await user_repo.find_user_by_id(session, identity.user_id)
        if user is not None:
            if display_name:
                user.display_name = display_name
            if email and not identity.email:
                identity.email = email
            await session.flush()
            return user, False

    user = await user_repo.find_user_by_email(session, email) if email else None
    created = user is None
    if created:
        user = User(
            username=await unique_username(session, username, external_id, provider),
            email=email
            or f"{provider}_{_stable_id_slug(external_id, 32)}@{local_email_domain}",
            hashed_password="!",
            display_name=display_name,
            is_active=True,
        )
        session.add(user)
        await session.flush()
    await user_external_identity_repo.create(
        session,
        user_id=user.id,
        provider=provider,
        external_id=external_id,
        email=email,
    )
    return user, created
