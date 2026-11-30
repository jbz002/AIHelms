"""外部身份绑定仓储：多 SSO provider 下按 (provider, external_id) 定位本地用户。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.db import UserExternalIdentity


async def find_by_provider_external(
    session: AsyncSession, provider: str, external_id: str
) -> UserExternalIdentity | None:
    result = await session.execute(
        select(UserExternalIdentity).where(
            UserExternalIdentity.provider == provider,
            UserExternalIdentity.external_id == external_id,
        )
    )
    return result.scalar_one_or_none()


async def find_by_user(
    session: AsyncSession, user_id: int
) -> list[UserExternalIdentity]:
    result = await session.execute(
        select(UserExternalIdentity).where(UserExternalIdentity.user_id == user_id)
    )
    return list(result.scalars().all())


async def create(
    session: AsyncSession,
    *,
    user_id: int,
    provider: str,
    external_id: str,
    email: str = "",
) -> UserExternalIdentity:
    identity = UserExternalIdentity(
        user_id=user_id,
        provider=provider,
        external_id=external_id,
        email=email,
    )
    session.add(identity)
    await session.flush()
    return identity
