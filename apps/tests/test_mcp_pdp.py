"""P2 PDP：差量策略判定与原因码。

不起 DB：仓储与用户授权全部 monkeypatch。重点验 fail-closed 的几条：
机器自身无授权、server 未开机器委托、委托过期/缺失、工具未过审。
"""

from types import SimpleNamespace

import pytest

from services import mcp_pdp


def _server(**kw):
    base = dict(
        id=2,
        server_name="supply_cloud",
        is_published=True,
        requires_approval=False,
        sync_to_litellm=True,
        is_public=False,
        allow_machine_delegation=False,
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _tool(**kw):
    base = dict(
        tool_name="supplier_search",
        tool_key="supply_cloud.supplier_search",
        is_active=True,
        review_status="approved",
        risk_level="read",
    )
    base.update(kw)
    return SimpleNamespace(**base)


def _env(
    monkeypatch,
    *,
    server=None,
    tools=None,
    authorized=(),
    limits=None,
    machine_ok=True,
    has_expired=False,
):
    async def find_server(session, name):
        if server is False:  # 约定：False = server 不存在
            return None
        return _server() if server is None else server

    async def find_tools(session, server_id):
        return list(tools if tools is not None else [_tool()])

    async def user_authz(session, user_id):
        return set(authorized), dict(limits or {})

    async def delegation(session, sa_id, user_id, server_id, tool_name):
        return machine_ok

    async def any_delegation(session, sa_id, user_id, *, server_id, tool_name):
        if not has_expired:
            return None
        if has_expired == "revoked":
            return SimpleNamespace(id=1, revoked_at=object())
        return SimpleNamespace(id=1, revoked_at=None)

    async def policy_version(session):
        return 11

    monkeypatch.setattr(mcp_pdp.mcp_repo, "find_server_by_name", find_server)
    monkeypatch.setattr(mcp_pdp.mcp_repo, "find_tools_by_server", find_tools)
    monkeypatch.setattr(mcp_pdp, "_user_authorization", user_authz)
    monkeypatch.setattr(
        mcp_pdp.service_account_service, "delegation_allows", delegation
    )
    monkeypatch.setattr(mcp_pdp.service_account_repo, "find_any_delegation", any_delegation)
    monkeypatch.setattr(mcp_pdp.mcp_authz_repo, "current_policy_version", policy_version)
    # 单测不碰 Redis：L2 的语义由专门的用例用 FakeRedis 覆盖
    monkeypatch.setattr(mcp_pdp, "L2_ENABLED", False)
    mcp_pdp.clear_cache()


async def _decide(monkeypatch, **kw):
    params = dict(
        subject_type="user",
        subject_id=1,
        actor_kind="human",
        actor_service_account_id=None,
        server_name="supply_cloud",
        tool_name="supplier_search",
        policy_version=11,
    )
    params.update(kw)
    return await mcp_pdp._decide(None, **params)


@pytest.mark.asyncio
async def test_server_offline(monkeypatch):
    _env(monkeypatch, server=False)
    d = await _decide(monkeypatch)
    assert (d.decision, d.reason_code) == ("deny", mcp_pdp.R_SERVER_OFFLINE)


@pytest.mark.asyncio
async def test_unpublished_or_catalog_only(monkeypatch):
    for kw in (
        {"is_published": False},
        {"requires_approval": True},
        {"sync_to_litellm": False},
    ):
        _env(monkeypatch, server=_server(**kw))
        d = await _decide(monkeypatch)
        assert d.reason_code == mcp_pdp.R_SERVER_OFFLINE, kw


@pytest.mark.asyncio
async def test_tool_not_found_and_not_approved(monkeypatch):
    _env(monkeypatch, tools=[])
    assert (await _decide(monkeypatch)).reason_code == mcp_pdp.R_TOOL_NOT_FOUND

    _env(monkeypatch, tools=[_tool(review_status="pending")])
    d = await _decide(monkeypatch)
    assert d.reason_code == mcp_pdp.R_TOOL_NOT_APPROVED
    assert d.tool_key == "supply_cloud.supplier_search"


@pytest.mark.asyncio
async def test_no_grant_and_tool_limit(monkeypatch):
    _env(monkeypatch, authorized=())
    assert (await _decide(monkeypatch)).reason_code == mcp_pdp.R_NO_GRANT

    # 有 server 级授权但被工具级限制排除
    _env(monkeypatch, authorized=(2,), limits={2: ["supplier_order_search"]})
    assert (await _decide(monkeypatch)).reason_code == mcp_pdp.R_NO_GRANT


@pytest.mark.asyncio
async def test_human_allowed(monkeypatch):
    _env(monkeypatch, authorized=(2,))
    d = await _decide(monkeypatch)
    assert (d.decision, d.reason_code) == ("allow", mcp_pdp.R_GRANTED)
    assert d.policy_version == 11
    assert d.obligations == {"requires_approval": False}

    _env(monkeypatch, server=_server(is_public=True), authorized=(2,))
    d = await _decide(monkeypatch)
    assert (d.decision, d.reason_code) == ("allow", mcp_pdp.R_PUBLIC_SERVER)


@pytest.mark.asyncio
async def test_machine_needs_server_switch(monkeypatch):
    _env(monkeypatch, authorized=(2,), machine_ok=True)
    d = await _decide(monkeypatch, actor_kind="service", actor_service_account_id=5)
    assert d.reason_code == mcp_pdp.R_MACHINE_NOT_ALLOWED


@pytest.mark.asyncio
async def test_machine_delegation_reasons(monkeypatch):
    server = _server(allow_machine_delegation=True)

    _env(monkeypatch, server=server, authorized=(2,), machine_ok=True)
    d = await _decide(monkeypatch, actor_kind="service", actor_service_account_id=5)
    assert (d.decision, d.reason_code) == ("allow", mcp_pdp.R_GRANTED)

    _env(monkeypatch, server=server, authorized=(2,), machine_ok=False)
    d = await _decide(monkeypatch, actor_kind="service", actor_service_account_id=5)
    assert d.reason_code == mcp_pdp.R_DELEGATION_MISSING

    _env(
        monkeypatch, server=server, authorized=(2,), machine_ok=False, has_expired=True
    )
    d = await _decide(monkeypatch, actor_kind="service", actor_service_account_id=5)
    assert d.reason_code == mcp_pdp.R_DELEGATION_EXPIRED

    _env(monkeypatch, server=server, authorized=(2,), machine_ok=False, has_expired="revoked")
    d = await _decide(monkeypatch, actor_kind="service", actor_service_account_id=5)
    assert d.reason_code == mcp_pdp.R_DELEGATION_REVOKED

    # 服务账号身份缺失（actor=service 但没带 sa_id）
    _env(monkeypatch, server=server, authorized=(2,))
    d = await _decide(monkeypatch, actor_kind="service", actor_service_account_id=None)
    assert d.reason_code == mcp_pdp.R_MACHINE_SELF


@pytest.mark.asyncio
async def test_machine_self_denied(monkeypatch):
    _env(monkeypatch, authorized=(2,))
    d = await _decide(monkeypatch, subject_id=None, actor_kind="service")
    assert d.reason_code == mcp_pdp.R_MACHINE_SELF


@pytest.mark.asyncio
async def test_anonymous_human_denied(monkeypatch):
    _env(monkeypatch, authorized=(2,))
    d = await _decide(monkeypatch, subject_type="anonymous", subject_id=None)
    assert d.reason_code == mcp_pdp.R_NO_GRANT


@pytest.mark.asyncio
async def test_authorize_caches_within_policy_version(monkeypatch):
    _env(monkeypatch, authorized=(2,))
    first = await mcp_pdp.authorize(
        None,
        subject_type="user",
        subject_id=1,
        actor_kind="human",
        server_name="supply_cloud",
        tool_name="supplier_search",
        log=False,
    )
    second = await mcp_pdp.authorize(
        None,
        subject_type="user",
        subject_id=1,
        actor_kind="human",
        server_name="supply_cloud",
        tool_name="supplier_search",
        log=False,
    )
    assert first.cached is False
    assert second.cached is True
    assert second.decision == "allow"

    # 策略版本变了 → 缓存自然失效
    async def bumped(session):
        return 12

    monkeypatch.setattr(mcp_pdp.mcp_authz_repo, "current_policy_version", bumped)
    third = await mcp_pdp.authorize(
        None,
        subject_type="user",
        subject_id=1,
        actor_kind="human",
        server_name="supply_cloud",
        tool_name="supplier_search",
        log=False,
    )
    assert third.cached is False
# ─── P2-F8：两级缓存的失效语义 ────────────────────────────────────────────────


def _counting_env(monkeypatch, *, server_calls: list, authz_calls: list, version: int):
    """在 _env 基础上给两段重查询装计数器，policy_version 可切换。"""
    tools = [
        _tool(),
        _tool(tool_name="arrival_search", tool_key="supply_cloud.arrival_search"),
        _tool(tool_name="stock_search", tool_key="supply_cloud.stock_search"),
    ]
    _env(monkeypatch, authorized=(2,), tools=tools)

    original_server = mcp_pdp.mcp_repo.find_server_by_name
    original_authz = mcp_pdp._user_authorization

    async def counting_server(session, name):
        server_calls.append(name)
        return await original_server(session, name)

    async def counting_authz(session, user_id):
        authz_calls.append(user_id)
        return await original_authz(session, user_id)

    async def policy_version(session):
        return version

    monkeypatch.setattr(mcp_pdp.mcp_repo, "find_server_by_name", counting_server)
    monkeypatch.setattr(mcp_pdp, "_user_authorization", counting_authz)
    monkeypatch.setattr(mcp_pdp.mcp_authz_repo, "current_policy_version", policy_version)


async def _authorize_once(**kw):
    params = dict(
        subject_type="user",
        subject_id=1,
        actor_kind="human",
        server_name="supply_cloud",
        tool_name="supplier_search",
    )
    params.update(kw)
    return await mcp_pdp.authorize(None, log=False, **params)


@pytest.mark.asyncio
async def test_meta_and_authz_cached_within_same_policy_version(monkeypatch):
    server_calls: list = []
    authz_calls: list = []
    _counting_env(monkeypatch, server_calls=server_calls, authz_calls=authz_calls, version=11)

    # 不同工具 → 决策缓存必然 miss，但元数据与授权集应当复用
    for tool in ("supplier_search", "arrival_search", "stock_search"):
        decision = await _authorize_once(tool_name=tool)
        assert decision.decision == "allow"

    assert len(server_calls) == 1, server_calls
    assert len(authz_calls) == 1, authz_calls


@pytest.mark.asyncio
async def test_policy_version_change_invalidates_both_caches(monkeypatch):
    server_calls: list = []
    authz_calls: list = []
    _counting_env(monkeypatch, server_calls=server_calls, authz_calls=authz_calls, version=11)
    await _authorize_once()
    assert (len(server_calls), len(authz_calls)) == (1, 1)

    # 撤销授权会 bump policy_version：下一次调用必须重新算
    monkeypatch.setattr(
        mcp_pdp.mcp_authz_repo,
        "current_policy_version",
        lambda session: _const(12),
    )
    await _authorize_once()
    assert (len(server_calls), len(authz_calls)) == (2, 2)


async def _const(value):
    return value


@pytest.mark.asyncio
async def test_ttl_expiry_forces_refetch(monkeypatch):
    """版本没变时，TTL 是唯一的兜底失效手段（推进时钟而不是等真实时间）。"""
    import itertools

    server_calls: list = []
    authz_calls: list = []
    _counting_env(monkeypatch, server_calls=server_calls, authz_calls=authz_calls, version=11)

    ticks = itertools.count(start=0, step=mcp_pdp.CACHE_TTL_SECONDS + 1)
    monkeypatch.setattr(mcp_pdp.time, "monotonic", lambda: next(ticks))

    await _authorize_once()
    await _authorize_once()
    assert len(server_calls) == 2
    assert len(authz_calls) == 2


@pytest.mark.asyncio
async def test_clear_cache_drops_every_layer(monkeypatch):
    server_calls: list = []
    authz_calls: list = []
    _counting_env(monkeypatch, server_calls=server_calls, authz_calls=authz_calls, version=11)

    await _authorize_once()
    assert (len(server_calls), len(authz_calls)) == (1, 1)

    mcp_pdp.clear_cache()
    await _authorize_once()
    assert (len(server_calls), len(authz_calls)) == (2, 2)


@pytest.mark.asyncio
async def test_offline_server_is_cached_as_meta(monkeypatch):
    """下线 server 的「不存在」也要缓存，否则每次调用都白查一遍元数据。"""
    calls: list = []

    async def find_server(session, name):
        calls.append(name)
        return None

    async def policy_version(session):
        return 11

    monkeypatch.setattr(mcp_pdp.mcp_repo, "find_server_by_name", find_server)
    monkeypatch.setattr(mcp_pdp.mcp_authz_repo, "current_policy_version", policy_version)
    monkeypatch.setattr(mcp_pdp, "L2_ENABLED", False)
    mcp_pdp.clear_cache()

    for _ in range(3):
        decision = await _authorize_once(server_name="ghost_server")
        assert decision.reason_code == mcp_pdp.R_SERVER_OFFLINE
    assert len(calls) == 1


# ─── Redis L2：进程重启 / 长空闲后仍然便宜 ───────────────────────────────────


class _FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value
        return True


async def _const_version(value):
    async def policy_version(session):
        return value

    return policy_version


@pytest.mark.asyncio
async def test_l2_hit_skips_database(monkeypatch):
    server_calls: list = []
    authz_calls: list = []
    _counting_env(monkeypatch, server_calls=server_calls, authz_calls=authz_calls, version=11)
    fake = _FakeRedis()
    monkeypatch.setattr(mcp_pdp, "L2_ENABLED", True)
    monkeypatch.setattr(mcp_pdp, "get_redis", lambda: fake)

    await _authorize_once()
    assert (len(server_calls), len(authz_calls)) == (1, 1)
    assert len(fake.store) == 2  # meta + authz 各写一条

    # 模拟进程重启：L1 清空，L2 还在
    mcp_pdp.clear_cache()
    await _authorize_once()
    assert (len(server_calls), len(authz_calls)) == (1, 1)


@pytest.mark.asyncio
async def test_l2_keys_carry_policy_version(monkeypatch):
    server_calls: list = []
    authz_calls: list = []
    _counting_env(monkeypatch, server_calls=server_calls, authz_calls=authz_calls, version=11)
    fake = _FakeRedis()
    monkeypatch.setattr(mcp_pdp, "L2_ENABLED", True)
    monkeypatch.setattr(mcp_pdp, "get_redis", lambda: fake)

    await _authorize_once()
    assert fake.store and all(key.endswith(":11") for key in fake.store)

    mcp_pdp.clear_cache()
    monkeypatch.setattr(
        mcp_pdp.mcp_authz_repo,
        "current_policy_version",
        await _const_version(12),
    )
    await _authorize_once()
    assert (len(server_calls), len(authz_calls)) == (2, 2)
    assert any(key.endswith(":12") for key in fake.store)


@pytest.mark.asyncio
async def test_l2_failure_degrades_to_database(monkeypatch):
    server_calls: list = []
    authz_calls: list = []
    _counting_env(monkeypatch, server_calls=server_calls, authz_calls=authz_calls, version=11)

    class _BrokenRedis:
        async def get(self, key):
            raise RuntimeError("redis down")

        async def set(self, key, value, ex=None):
            raise RuntimeError("redis down")

    monkeypatch.setattr(mcp_pdp, "L2_ENABLED", True)
    monkeypatch.setattr(mcp_pdp, "get_redis", lambda: _BrokenRedis())

    decision = await _authorize_once()
    assert decision.decision == "allow"
    assert (len(server_calls), len(authz_calls)) == (1, 1)
