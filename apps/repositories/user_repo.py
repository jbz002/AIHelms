from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.db import Role, User, UserDepartment, UserProject, UserRole


async def count_users(
    session: AsyncSession,
    keyword: str = "",
    is_admin: bool | None = None,
    is_active: bool | None = None,
) -> int:
    stmt = select(func.count(User.id)).where(User.is_super_admin == False)
    if keyword:
        pattern = f"%{keyword}%"
        stmt = stmt.where(
            or_(
                User.username.ilike(pattern),
                User.email.ilike(pattern),
                User.phone.ilike(pattern),
                User.display_name.ilike(pattern),
            )
        )
    if is_admin is not None:
        stmt = stmt.where(User.is_admin == is_admin)
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)
    result = await session.execute(stmt)
    return result.scalar_one()


async def find_users(
    session: AsyncSession,
    page: int,
    page_size: int,
    keyword: str = "",
    is_admin: bool | None = None,
    is_active: bool | None = None,
) -> list[User]:
    offset = (page - 1) * page_size
    stmt = select(User).where(User.is_super_admin == False).order_by(User.id)
    if keyword:
        pattern = f"%{keyword}%"
        stmt = stmt.where(
            or_(
                User.username.ilike(pattern),
                User.email.ilike(pattern),
                User.phone.ilike(pattern),
                User.display_name.ilike(pattern),
            )
        )
    if is_admin is not None:
        stmt = stmt.where(User.is_admin == is_admin)
    if is_active is not None:
        stmt = stmt.where(User.is_active == is_active)
    stmt = stmt.limit(page_size).offset(offset)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def find_user_by_id(session: AsyncSession, user_id: int) -> User | None:
    result = await session.execute(select(User).where(User.id == user_id))
    return result.scalar_one_or_none()


async def find_user_by_username_or_email(
    session: AsyncSession, username: str, email: str
) -> User | None:
    result = await session.execute(
        select(User).where(or_(User.username == username, User.email == email))
    )
    return result.scalar_one_or_none()


async def find_user_by_username(session: AsyncSession, username: str) -> User | None:
    result = await session.execute(select(User).where(User.username == username))
    return result.scalar_one_or_none()


async def find_user_by_email(session: AsyncSession, email: str) -> User | None:
    result = await session.execute(select(User).where(User.email == email))
    return result.scalar_one_or_none()


async def find_user_by_email_exclude(
    session: AsyncSession, email: str, exclude_id: int
) -> User | None:
    result = await session.execute(
        select(User).where(User.email == email, User.id != exclude_id)
    )
    return result.scalar_one_or_none()


async def create_user(session: AsyncSession, user: User) -> User:
    session.add(user)
    await session.flush()
    await session.refresh(user)
    return user


async def find_user_by_aihub_user_id(
    session: AsyncSession, aihub_user_id: str
) -> User | None:
    result = await session.execute(
        select(User).where(User.aihub_user_id == aihub_user_id)
    )
    return result.scalar_one_or_none()


async def _upgrade_placeholder_fields(
    session: AsyncSession, user: User, username: str, email: str
) -> None:
    """历史占位建档的用户拿到真实资料时，在无冲突前提下升级用户名与邮箱。"""
    if (
        user.username.startswith("aihub_")
        and username
        and not username.startswith("aihub_")
        and username != user.username
        and await find_user_by_username(session, username) is None
    ):
        user.username = username
    if (
        user.email.endswith("@aihub.local")
        and email
        and not email.endswith("@aihub.local")
        and email != user.email
        and await find_user_by_email(session, email) is None
    ):
        user.email = email


async def _ensure_default_user_role(session: AsyncSession, user_id: int) -> None:
    existing_role = await session.execute(
        select(UserRole.id).where(UserRole.user_id == user_id).limit(1)
    )
    if existing_role.scalar_one_or_none() is not None:
        return
    role = await session.execute(select(Role).where(Role.name == "user"))
    default_role = role.scalar_one_or_none()
    if default_role is not None:
        session.add(UserRole(user_id=user_id, role_id=default_role.id))
        await session.flush()


async def upsert_user_from_aihub(
    session: AsyncSession,
    *,
    aihub_user_id: str,
    username: str,
    email: str,
    display_name: str,
    aihub_department_id: str | None,
    phone: str = "",
) -> User:
    """按 aihub_user_id 查/建本地用户档案。SSO 登录与集成建档两条路共用，不写密码。

    绑定顺序：先 aihub_user_id（回访），再未绑定 aihub_user_id 的本地同名账号
    （如本地 admin），都没有则新建；若同名已被其他 AI Hub 用户占用则回退完整占位名。
    已绑定时仅升级占位用户名/邮箱，不覆盖已确定的真实值，避免 unique 冲突。
    """
    user = await find_user_by_aihub_user_id(session, aihub_user_id)
    create_username = username
    if user is None:
        candidate = await find_user_by_username(session, username)
        if candidate is not None and candidate.aihub_user_id is None:
            user = candidate
        elif candidate is not None:
            create_username = f"aihub_{aihub_user_id}"
    if user is None:
        create_email = email
        if await find_user_by_email(session, create_email) is not None:
            create_email = f"{aihub_user_id}@aihub.local"
        user = User(
            username=create_username,
            email=create_email,
            hashed_password="!",
            display_name=display_name,
            phone=phone,
            aihub_user_id=aihub_user_id,
            aihub_department_id=aihub_department_id,
            is_active=True,
        )
        session.add(user)
    else:
        if display_name:
            user.display_name = display_name
        if user.aihub_user_id is None:
            user.aihub_user_id = aihub_user_id
        if aihub_department_id is not None:
            user.aihub_department_id = aihub_department_id
        if phone:
            user.phone = phone
        await _upgrade_placeholder_fields(session, user, username, email)
    await session.flush()
    await session.refresh(user)
    await _ensure_default_user_role(session, user.id)
    return user


async def replace_user_roles(
    session: AsyncSession, user_id: int, role_ids: list[int]
) -> None:
    await session.execute(delete(UserRole).where(UserRole.user_id == user_id))
    for role_id in role_ids:
        session.add(UserRole(user_id=user_id, role_id=role_id))
    await session.flush()


async def find_user_departments(
    session: AsyncSession, user_id: int
) -> list[UserDepartment]:
    result = await session.execute(
        select(UserDepartment).where(UserDepartment.user_id == user_id)
    )
    return list(result.scalars().all())


async def find_user_projects(session: AsyncSession, user_id: int) -> list[UserProject]:
    result = await session.execute(
        select(UserProject).where(UserProject.user_id == user_id)
    )
    return list(result.scalars().all())


async def replace_user_departments(
    session: AsyncSession, user_id: int, department_ids: list[int]
) -> None:
    await session.execute(
        delete(UserDepartment).where(UserDepartment.user_id == user_id)
    )
    for dept_id in department_ids:
        session.add(UserDepartment(user_id=user_id, department_id=dept_id))
    await session.flush()


async def replace_user_projects(
    session: AsyncSession, user_id: int, project_ids: list[int]
) -> None:
    await session.execute(delete(UserProject).where(UserProject.user_id == user_id))
    for proj_id in project_ids:
        session.add(UserProject(user_id=user_id, project_id=proj_id))
    await session.flush()


async def find_users_paginated(
    session: AsyncSession, page: int, page_size: int, keyword: str | None = None
) -> tuple[list[User], int]:
    kw = keyword or ""
    total = await count_users(session, kw)
    users = await find_users(session, page, page_size, kw)
    return users, total
