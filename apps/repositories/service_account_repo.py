"""服务账号与委托授权的数据访问（P2）。"""

from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.db import DelegationGrant, ServiceAccount


def _now() -> datetime:
    return datetime.now(timezone.utc)


def delegation_active_clause():
    """生效中的委托：未撤销且未过期。"""
    return (
        DelegationGrant.revoked_at.is_(None),
        or_(
            DelegationGrant.expires_at.is_(None),
            DelegationGrant.expires_at > _now(),
        ),
    )


# ─── 服务账号 ────────────────────────────────────────────────────────────────


async def list_service_accounts(session: AsyncSession) -> list[ServiceAccount]:
    result = await session.execute(select(ServiceAccount).order_by(ServiceAccount.id))
    return list(result.scalars().all())


async def find_by_id(session: AsyncSession, sa_id: int) -> ServiceAccount | None:
    return await session.get(ServiceAccount, sa_id)


async def find_by_name(session: AsyncSession, name: str) -> ServiceAccount | None:
    result = await session.execute(
        select(ServiceAccount).where(ServiceAccount.name == name)
    )
    return result.scalars().first()


async def find_by_token_hash(
    session: AsyncSession, token_hash: str
) -> ServiceAccount | None:
    result = await session.execute(
        select(ServiceAccount).where(ServiceAccount.token_hash == token_hash)
    )
    return result.scalars().first()


async def create(session: AsyncSession, sa: ServiceAccount) -> ServiceAccount:
    session.add(sa)
    await session.flush()
    await session.refresh(sa)
    return sa


async def delete(session: AsyncSession, sa: ServiceAccount) -> None:
    await session.delete(sa)


# ─── 委托授权 ────────────────────────────────────────────────────────────────


async def list_delegations(
    session: AsyncSession,
    service_account_id: int | None = None,
    user_id: int | None = None,
    include_revoked: bool = False,
) -> list[DelegationGrant]:
    stmt = select(DelegationGrant).order_by(DelegationGrant.id.desc())
    if not include_revoked:
        for clause in delegation_active_clause():
            stmt = stmt.where(clause)
    if service_account_id is not None:
        stmt = stmt.where(DelegationGrant.service_account_id == service_account_id)
    if user_id is not None:
        stmt = stmt.where(DelegationGrant.user_id == user_id)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def find_delegation_by_id(
    session: AsyncSession, grant_id: int
) -> DelegationGrant | None:
    return await session.get(DelegationGrant, grant_id)


async def find_active_delegation(
    session: AsyncSession,
    service_account_id: int,
    user_id: int,
    target_type: str,
    target_id: int,
) -> DelegationGrant | None:
    stmt = select(DelegationGrant).where(
        DelegationGrant.service_account_id == service_account_id,
        DelegationGrant.user_id == user_id,
        DelegationGrant.target_type == target_type,
        DelegationGrant.target_id == target_id,
        *delegation_active_clause(),
    )
    result = await session.execute(stmt)
    return result.scalars().first()


async def active_delegations_for(
    session: AsyncSession, service_account_id: int, user_id: int
) -> list[DelegationGrant]:
    stmt = select(DelegationGrant).where(
        DelegationGrant.service_account_id == service_account_id,
        DelegationGrant.user_id == user_id,
        *delegation_active_clause(),
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def create_delegation(
    session: AsyncSession, grant: DelegationGrant
) -> DelegationGrant:
    session.add(grant)
    await session.flush()
    await session.refresh(grant)
    return grant


async def revoke_delegation(
    session: AsyncSession, grant: DelegationGrant, revoked_by: int | None = None
) -> None:
    grant.revoked_at = _now()
    grant.revoked_by = revoked_by
    await session.flush()


async def find_any_delegation(
    session: AsyncSession,
    service_account_id: int,
    user_id: int,
    *,
    server_id: int,
    tool_name: str | None,
) -> DelegationGrant | None:
    """是否存在曾覆盖该 (server, tool) 的委托——含已过期/已撤销。

    只用于把「从来没有委托」和「有过但已失效」区分成不同原因码；判定本身仍看生效记录。
    """
    from repositories import mcp_authz_repo

    result = await session.execute(
        select(DelegationGrant)
        .where(
            DelegationGrant.service_account_id == service_account_id,
            DelegationGrant.user_id == user_id,
        )
        .order_by(DelegationGrant.id.desc())
    )
    # 同一 (账号, 用户, 范围) 可能留下多条历史行（撤销后重建）。原因码要说的是
    # 「最近一次为什么不行」：未撤销的（= 只是过期）优先，其次才是最新那条已撤销的。
    # 不排序会按物理顺序返回，可能拿到很久以前那条 revoked，把「过期」误报成「已撤销」。
    grants = sorted(
        result.scalars().all(), key=lambda g: (g.revoked_at is not None, -g.id)
    )
    for grant in grants:
        if grant.target_type == "server" and grant.target_id == server_id:
            return grant
        if grant.target_type != "toolset":
            continue
        toolset = await mcp_authz_repo.find_toolset_by_id(session, grant.target_id)
        for item in list(toolset.items or []) if toolset else []:
            if not isinstance(item, dict):
                continue
            if item.get("server_id") != server_id:
                continue
            if tool_name is None or item.get("tool_name") == tool_name:
                return grant
    return None
