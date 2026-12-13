"""回归：删除用户须级联清理 user_departments / user_roles / user_projects。

历史缺陷（2026-12-13 线上清理测试账号，7 个账号全部 500）：
User.roles / departments / projects 三个关系只配了 passive_deletes=True，而
lazy="selectin" 会在加载用户时把关联行一并读进 Session。SQLAlchemy 的
passive_deletes 只对"尚未加载"的子对象生效，已加载的关联行在 parent 删除时仍走
级联逻辑；关系上没有 delete 级联，ORM 只能把外键置 NULL，撞上 user_id 的
NOT NULL 约束（user_departments_user_id_fkey 的 ON DELETE CASCADE 根本轮不到），
接口因此抛 IntegrityError 返 500。

用例走接口层（DELETE /api/v1/users/{id}），依赖 dev 中间件数据库。
"""

import uuid

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from core.database import async_session, close_engine
from core.security import create_access_token
from main import app
from models.db import (
    AiKey,
    Department,
    Project,
    Role,
    User,
    UserDepartment,
    UserProject,
    UserRole,
)

USERS_PATH = "/api/v1/users"

# 多个用例共用全局 async engine：统一跑在同一个 session event loop 上，
# 否则连接跨 loop 复用会报 "another operation is in progress"
pytestmark = pytest.mark.asyncio(loop_scope="session")


@pytest_asyncio.fixture(scope="module", loop_scope="session", autouse=True)
async def _dispose_engine() -> None:
    """本模块的连接建立在 session loop 上，模块结束即释放，避免后续模块复用。"""
    yield
    await close_engine()


@pytest_asyncio.fixture(loop_scope="session")
async def client() -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _admin_headers() -> dict[str, str]:
    async with async_session() as session:
        admin_id = (
            await session.execute(
                select(User.id)
                .where((User.is_admin.is_(True)) | (User.is_super_admin.is_(True)))
                .limit(1)
            )
        ).scalar_one_or_none()
    if admin_id is None:
        pytest.skip("开发库没有管理员账号，接口层用例无法鉴权")
    token = create_access_token(
        {
            "sub": str(admin_id),
            "username": "delete-cascade-test",
            "is_admin": True,
            "permissions": [],
        }
    )
    return {"Authorization": f"Bearer {token}"}


async def _create_user(session, suffix: str) -> User:
    user = User(
        username=f"zz_cascade_{suffix}",
        email=f"zz_cascade_{suffix}@example.invalid",
        hashed_password="x",
        display_name=f"cascade {suffix}",
    )
    session.add(user)
    await session.flush()
    return user


async def _create_department(session) -> Department:
    dept = Department(name=f"zz_cascade_dept_{uuid.uuid4().hex[:8]}")
    session.add(dept)
    await session.flush()
    return dept


async def _create_project(session) -> Project:
    project = Project(name=f"zz_cascade_project_{uuid.uuid4().hex[:8]}")
    session.add(project)
    await session.flush()
    return project


async def _create_role(session) -> Role:
    role = Role(
        name=f"zz_cascade_role_{uuid.uuid4().hex[:8]}",
        display_name="cascade role",
    )
    session.add(role)
    await session.flush()
    return role


async def _count_rows(session, model, user_id: int) -> int:
    rows = await session.execute(select(model.id).where(model.user_id == user_id))
    return len(rows.scalars().all())


async def _cleanup(
    user_ids: list[int],
    dept_ids: list[int],
    project_ids: list[int],
    role_ids: list[int],
) -> None:
    async with async_session() as session:
        for model in (UserDepartment, UserRole, UserProject):
            await session.execute(delete(model).where(model.user_id.in_(user_ids)))
        await session.execute(delete(AiKey).where(AiKey.owner_id.in_(user_ids)))
        await session.execute(delete(User).where(User.id.in_(user_ids)))
        if dept_ids:
            await session.execute(delete(Department).where(Department.id.in_(dept_ids)))
        if project_ids:
            await session.execute(delete(Project).where(Project.id.in_(project_ids)))
        if role_ids:
            await session.execute(delete(Role).where(Role.id.in_(role_ids)))
        await session.commit()


async def test_delete_user_with_departments_roles_and_key_clears_associations(
    client: httpx.AsyncClient,
) -> None:
    """带部门/角色/项目/个人 Key 的用户可删，关联行一并清除，其他用户不受影响。"""
    headers = await _admin_headers()
    async with async_session() as session:
        target = await _create_user(session, f"target_{uuid.uuid4().hex[:6]}")
        bystander = await _create_user(session, f"other_{uuid.uuid4().hex[:6]}")
        dept = await _create_department(session)
        project = await _create_project(session)
        role = await _create_role(session)
        session.add_all(
            [
                UserDepartment(user_id=target.id, department_id=dept.id),
                UserProject(user_id=target.id, project_id=project.id),
                UserRole(user_id=target.id, role_id=role.id),
                UserDepartment(user_id=bystander.id, department_id=dept.id),
            ]
        )
        # 个人 Key：created_by 指向他人（本人创建的 Key 会被资源引用检查拦下，
        # 那是既有语义，见 test_delete_user_with_self_created_key_returns_409）
        key = AiKey(
            name="个人主 Key",
            key_type="personal_main",
            owner_type="user",
            owner_id=target.id,
            created_by=bystander.id,
            is_active=True,
        )
        session.add(key)
        await session.commit()
        target_id = target.id
        bystander_id = bystander.id

    try:
        resp = await client.delete(f"{USERS_PATH}/{target_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["code"] == 200
        assert body["message"] == "用户删除成功"

        async with async_session() as session:
            assert await session.get(User, target_id) is None
            assert await _count_rows(session, UserDepartment, target_id) == 0
            assert await _count_rows(session, UserRole, target_id) == 0
            assert await _count_rows(session, UserProject, target_id) == 0
            # 其他用户及其部门关联不受影响
            assert await session.get(User, bystander_id) is not None
            assert await _count_rows(session, UserDepartment, bystander_id) == 1
            # 既有语义：硬删除前先把名下 Key 禁用（LiteLLM 侧预算置 0），行保留
            orphan_key = (
                await session.execute(select(AiKey).where(AiKey.owner_id == target_id))
            ).scalar_one()
            assert orphan_key.is_active is False
    finally:
        await _cleanup([target_id, bystander_id], [dept.id], [project.id], [role.id])


async def test_delete_user_without_associations_succeeds(
    client: httpx.AsyncClient,
) -> None:
    """无任何关联行的用户仍能正常删除。"""
    headers = await _admin_headers()
    async with async_session() as session:
        user = await _create_user(session, f"plain_{uuid.uuid4().hex[:6]}")
        await session.commit()
        user_id = user.id

    try:
        resp = await client.delete(f"{USERS_PATH}/{user_id}", headers=headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["code"] == 200
        async with async_session() as session:
            assert await session.get(User, user_id) is None
    finally:
        await _cleanup([user_id], [], [], [])


async def test_delete_nonexistent_user_returns_404(client: httpx.AsyncClient) -> None:
    """删除不存在的用户返回 404 业务错误，不是 500。"""
    headers = await _admin_headers()
    missing_id = 2_000_000_000
    resp = await client.delete(f"{USERS_PATH}/{missing_id}", headers=headers)
    assert resp.status_code == 404, resp.text
    assert resp.json()["message"] == "用户不存在"


async def test_delete_user_with_self_created_key_returns_409(
    client: httpx.AsyncClient,
) -> None:
    """本人创建的 Key 命中资源引用检查，返回 409（既有语义，非本 bug）。"""
    headers = await _admin_headers()
    async with async_session() as session:
        user = await _create_user(session, f"selfkey_{uuid.uuid4().hex[:6]}")
        await session.flush()
        session.add(
            AiKey(
                name="个人主 Key",
                key_type="personal_main",
                owner_type="user",
                owner_id=user.id,
                created_by=user.id,
                is_active=True,
            )
        )
        await session.commit()
        user_id = user.id

    try:
        resp = await client.delete(f"{USERS_PATH}/{user_id}", headers=headers)
        assert resp.status_code == 409, resp.text
        assert "AI Key" in resp.json()["message"]
        async with async_session() as session:
            assert await session.get(User, user_id) is not None
    finally:
        await _cleanup([user_id], [], [], [])
