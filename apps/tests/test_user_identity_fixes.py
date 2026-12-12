"""外部身份防撞名、AI Hub 集成拉取真实档案与占位升级单元测试。"""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from core.config import settings
from models.db import User
from repositories import user_repo
from services import external_identity_service, integration_service

# --- external_identity_service ---


@pytest.mark.asyncio
async def test_unique_username_keeps_ascii_and_hashes_chinese_sub(monkeypatch) -> None:
    taken: set[str] = set()

    async def fake_find(_session, username: str):
        return SimpleNamespace(username=username) if username in taken else None

    monkeypatch.setattr(user_repo, "find_user_by_username", fake_find)

    ascii_name = await external_identity_service.unique_username(
        None, "", "wanghongjun", "chuangyin"
    )
    assert ascii_name == "chuangyin_wanghongjun"

    names = []
    for sub in ("马欣丽", "汪洪军", "张三丰"):
        uname = await external_identity_service.unique_username(
            None, "", sub, "chuangyin"
        )
        assert "_" not in uname.removeprefix("chuangyin_")
        assert uname not in taken
        taken.add(uname)
        names.append(uname)

    assert len(set(names)) == 3


@pytest.mark.asyncio
async def test_unique_username_increments_on_repeated_collision(monkeypatch) -> None:
    taken = {"alice"}

    async def fake_find(_session, username: str):
        return SimpleNamespace(username=username) if username in taken else None

    monkeypatch.setattr(user_repo, "find_user_by_username", fake_find)

    first = await external_identity_service.unique_username(
        None, "alice", "sub-1", "oidc"
    )
    assert first.startswith("alice_")
    taken.add(first)

    second = await external_identity_service.unique_username(
        None, "alice", "sub-1", "oidc"
    )
    assert second == f"{first}_2"


@pytest.mark.asyncio
async def test_resolve_user_generates_distinct_local_emails_for_chinese_subs(
    monkeypatch,
) -> None:
    created_users: list[User] = []

    class FakeSession:
        def add(self, obj) -> None:
            if isinstance(obj, User):
                obj.id = len(created_users) + 1
                created_users.append(obj)

        async def flush(self) -> None:
            return None

    async def fake_find_ext(_session, _provider, _ext_id):
        return None

    async def fake_find_user(_session, username: str):
        return next((u for u in created_users if u.username == username), None)

    monkeypatch.setattr(
        "services.external_identity_service.user_external_identity_repo.find_by_provider_external",
        fake_find_ext,
    )
    monkeypatch.setattr(
        "services.external_identity_service.user_external_identity_repo.create",
        AsyncMock(),
    )
    monkeypatch.setattr(user_repo, "find_user_by_username", fake_find_user)

    session = FakeSession()
    u1, c1 = await external_identity_service.resolve_user(
        session,
        provider="chuangyin",
        external_id="马欣丽",
        display_name="马欣丽",
        local_email_domain="trust.local",
    )
    u2, c2 = await external_identity_service.resolve_user(
        session,
        provider="chuangyin",
        external_id="汪洪军",
        display_name="汪洪军",
        local_email_domain="trust.local",
    )

    assert c1 and c2
    assert u1.username != u2.username
    assert u1.email != u2.email
    assert u1.email.endswith("@trust.local")
    assert "___" not in u1.email


# --- user_repo.upsert_user_from_aihub ---


class _FakeScalarResult:
    def __init__(self, value) -> None:
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _FakeRepoSession:
    def __init__(self) -> None:
        self.added: list[object] = []

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        return None

    async def refresh(self, _obj: object) -> None:
        return None

    async def execute(self, _stmt):
        return _FakeScalarResult(1)


@pytest.mark.asyncio
async def test_upsert_user_from_aihub_upgrades_placeholder_and_preserves_display_name(
    monkeypatch,
) -> None:
    existing = User(
        id=17,
        username="aihub_6ab07532",
        email="6ab07532ce554ab7cdcca789@aihub.local",
        hashed_password="!",
        display_name="贾二伟",
        aihub_user_id="6ab07532ce554ab7cdcca789",
        is_active=True,
    )

    async def fake_find_by_aid(_session, _aid: str):
        return existing

    async def fake_none(_session, _val: str):
        return None

    monkeypatch.setattr(user_repo, "find_user_by_aihub_user_id", fake_find_by_aid)
    monkeypatch.setattr(user_repo, "find_user_by_username", fake_none)
    monkeypatch.setattr(user_repo, "find_user_by_email", fake_none)

    updated = await user_repo.upsert_user_from_aihub(
        _FakeRepoSession(),
        aihub_user_id="6ab07532ce554ab7cdcca789",
        username="jiaerwei",
        email="jiaerwei@company.com",
        display_name="",
        aihub_department_id="dept-1",
    )

    assert updated.username == "jiaerwei"
    assert updated.email == "jiaerwei@company.com"
    assert updated.display_name == "贾二伟"


@pytest.mark.asyncio
async def test_upsert_user_from_aihub_does_not_merge_different_aihub_user_by_username(
    monkeypatch,
) -> None:
    other = User(
        id=10,
        username="zhangwei",
        email="other@aihub.local",
        hashed_password="!",
        display_name="张伟A",
        aihub_user_id="aid-A",
        is_active=True,
    )

    async def fake_find_by_aid(_session, _aid: str):
        return None

    async def fake_find_by_username(_session, username: str):
        return other if username == "zhangwei" else None

    async def fake_find_by_email(_session, _email: str):
        return None

    monkeypatch.setattr(user_repo, "find_user_by_aihub_user_id", fake_find_by_aid)
    monkeypatch.setattr(user_repo, "find_user_by_username", fake_find_by_username)
    monkeypatch.setattr(user_repo, "find_user_by_email", fake_find_by_email)

    session = _FakeRepoSession()
    created = await user_repo.upsert_user_from_aihub(
        session,
        aihub_user_id="aid-B",
        username="zhangwei",
        email="aid-B@aihub.local",
        display_name="张伟B",
        aihub_department_id=None,
    )

    assert created is not other
    assert created.username == "aihub_aid-B"
    assert created.aihub_user_id == "aid-B"


# --- integration_service ---


@pytest.mark.asyncio
async def test_fetch_aihub_user_profile_returns_none_when_unconfigured(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "ai_hub_url", "http://aihub")
    monkeypatch.setattr(settings, "ai_hub_app_key", "")
    assert await integration_service._fetch_aihub_user_profile("uid-1") is None


@pytest.mark.asyncio
async def test_fetch_aihub_user_profile_parses_and_falls_back_on_error(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "ai_hub_url", "http://aihub")
    monkeypatch.setattr(settings, "ai_hub_app_key", "ak-test")

    class OkClient:
        def __init__(self, **_kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, _url: str, headers: dict):
            assert headers["Authorization"] == "Bearer ak-test"
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "username": "yeyangming",
                    "real_name": "叶杨明",
                    "email": "",
                    "phone": "13800000000",
                    "department_id": "dept-rd",
                    "department_name": "研发部",
                },
            )

    monkeypatch.setattr(httpx, "AsyncClient", OkClient)
    profile = await integration_service._fetch_aihub_user_profile("6ab9d92e")
    assert profile == {
        "username": "yeyangming",
        "email": None,
        "real_name": "叶杨明",
        "phone": "13800000000",
        "department_id": "dept-rd",
        "department_name": "研发部",
    }

    class FailClient(OkClient):
        async def get(self, _url: str, headers: dict):
            raise httpx.ConnectError("unreachable")

    monkeypatch.setattr(httpx, "AsyncClient", FailClient)
    assert await integration_service._fetch_aihub_user_profile("6ab9d92e") is None


@pytest.mark.asyncio
async def test_upsert_integration_user_populates_profile_and_department(
    monkeypatch,
) -> None:
    captured: dict = {}
    fake_user = SimpleNamespace(id=99, model_departments_initialized=False)
    fake_dept = SimpleNamespace(id=2)

    async def fake_fetch(_aid: str):
        return {
            "username": "yeyangming",
            "email": None,
            "real_name": "叶杨明",
            "phone": "",
            "department_id": "dept-rd",
            "department_name": "研发部",
        }

    async def fake_upsert(_session, **kwargs):
        captured.update(kwargs)
        return fake_user

    set_dept = AsyncMock()
    provision = AsyncMock()
    init_models = AsyncMock()

    monkeypatch.setattr(integration_service, "_fetch_aihub_user_profile", fake_fetch)
    monkeypatch.setattr(user_repo, "upsert_user_from_aihub", fake_upsert)
    monkeypatch.setattr(
        integration_service.department_repo,
        "upsert_by_aihub_id",
        AsyncMock(return_value=fake_dept),
    )
    monkeypatch.setattr(
        integration_service.department_repo, "set_user_aihub_department", set_dept
    )
    monkeypatch.setattr(
        integration_service.user_service, "provision_user_resources", provision
    )
    monkeypatch.setattr(
        integration_service.user_service,
        "initialize_pending_model_access",
        init_models,
    )

    user = await integration_service._upsert_integration_user(
        None, "6ab9d92e0b800f5e5fb8e58d"
    )

    assert user is fake_user
    assert captured["username"] == "yeyangming"
    assert captured["display_name"] == "叶杨明"
    assert captured["email"] == "6ab9d92e0b800f5e5fb8e58d@aihub.local"
    assert captured["aihub_department_id"] == "dept-rd"
    set_dept.assert_awaited_once_with(None, 99, 2)
    provision.assert_awaited_once()
    init_models.assert_awaited_once()


@pytest.mark.asyncio
async def test_upsert_integration_user_falls_back_to_placeholder_when_profile_missing(
    monkeypatch,
) -> None:
    captured: dict = {}
    fake_user = SimpleNamespace(id=100, model_departments_initialized=False)

    monkeypatch.setattr(
        integration_service, "_fetch_aihub_user_profile", AsyncMock(return_value=None)
    )

    async def fake_upsert(_session, **kwargs):
        captured.update(kwargs)
        return fake_user

    provision = AsyncMock()
    init_models = AsyncMock()
    monkeypatch.setattr(user_repo, "upsert_user_from_aihub", fake_upsert)
    monkeypatch.setattr(
        integration_service.user_service, "provision_user_resources", provision
    )
    monkeypatch.setattr(
        integration_service.user_service,
        "initialize_pending_model_access",
        init_models,
    )

    await integration_service._upsert_integration_user(None, "6ab9d92e0b800f5e5fb8e58d")

    assert captured["username"] == "aihub_6ab9d92e0b800f5e5fb8e58d"
    assert captured["display_name"] == ""
    assert captured["aihub_department_id"] is None
    provision.assert_awaited_once()
    init_models.assert_not_awaited()
