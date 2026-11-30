"""P2-F4 Token Broker：换票、缓存、失败码。

不起 DB / Redis / 真网络：Redis 用内存 fake，AI Hub 与全域认证中心用
httpx.MockTransport。重点验三件事——失败收敛成稳定码、缓存不重复换票、
票不因异常路径泄漏（这里用「审计字段里没有票」间接表达）。
"""

import json
from contextlib import asynccontextmanager

import httpx
import pytest

from core.config import settings
from services import credential_broker as cb

AIHUB_USER = "69f2ad48fdcb2baa290629c2"


# ─── 测试替身 ───────────────────────────────────────────────────────────────


class FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int] = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value
        self.ttls[key] = ex or 0
        return True

    async def delete(self, key):
        self.ttls.pop(key, None)
        return 1 if self.store.pop(key, None) is not None else 0


@pytest.fixture
def fake_redis(monkeypatch):
    fake = FakeRedis()

    monkeypatch.setattr(cb, "get_redis", lambda: fake)

    @asynccontextmanager
    async def _lock(key, ttl=None):
        yield

    monkeypatch.setattr(cb, "redis_lock", _lock)

    monkeypatch.setattr(settings, "mcp_credential_broker_enabled", True)
    monkeypatch.setattr(settings, "quanyu_auth_url", "http://quanyu.test")
    monkeypatch.setattr(settings, "quanyu_app_id", "app-aihelms")
    monkeypatch.setattr(settings, "quanyu_app_secret", "secret-not-logged")
    monkeypatch.setattr(settings, "quanyu_target_app_id", "scp")
    monkeypatch.setattr(settings, "quanyu_target_app_ids", "supply_cloud:scp,product_order:pop")
    monkeypatch.setattr(settings, "ai_hub_url", "http://aihub.test")
    monkeypatch.setattr(settings, "ai_hub_app_key", "ak-test")
    monkeypatch.setattr(settings, "quanyu_token_refresh_margin_seconds", 60)
    return fake


def _wire_http(monkeypatch, *, user=None, user_status=None, exchange=None, aihub=None):
    """把 httpx.AsyncClient 替到 MockTransport：按路径分发上游。

    注意 ``cb.httpx`` 就是 httpx 模块本身，同一测试里只能调一次（会叠加）。
    ``aihub`` 接 ai-hub 的委托换票接口；``exchange`` 接全域认证中心。
    """

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/api/v1/auth/delegation/exchange" in url:
            return aihub(request)
        if "/api/v1/common/users/" in url:
            if user_status is not None:
                return httpx.Response(user_status, json={})
            if user is None:
                return httpx.Response(404, json={"detail": "not found"})
            return httpx.Response(200, json=user)
        if url.endswith("/aiIdentity/exchange"):
            return exchange(request)
        return httpx.Response(500, json={"unexpected": url})

    transport = httpx.MockTransport(handler)
    real = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = transport
        return real(*args, **kwargs)

    monkeypatch.setattr(cb.httpx, "AsyncClient", factory)


def _ok_exchange(expires_in=300, token="delegation-token-value"):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"code": 200, "data": {"token": token, "expiresIn": expires_in}}
        )

    return handler


# ─── 目标解析 ───────────────────────────────────────────────────────────────


def test_target_mapping_is_whitelist(fake_redis):
    assert cb.target_app_for("supply_cloud") == "scp"
    assert cb.target_app_for("product_order") == "pop"
    # 映射存在时未命中一律空串（docs 检索这类不需要全域身份）
    assert cb.target_app_for("docs_mcp_server") == ""


def test_target_falls_back_to_single_app(fake_redis, monkeypatch):
    monkeypatch.setattr(settings, "quanyu_target_app_ids", "")
    assert cb.target_app_for("anything") == "scp"


# ─── 失败码 ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_unknown_target_denies_without_upstream(fake_redis, monkeypatch):
    called = []

    def handler(request):
        called.append(str(request.url))
        return httpx.Response(500)

    _wire_http(monkeypatch, exchange=handler)

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="docs_mcp_server"
    )

    assert result.ok is False
    assert result.reason_code == cb.R_TARGET_UNKNOWN
    assert called == []


@pytest.mark.asyncio
async def test_unconfigured_provider_denies(fake_redis, monkeypatch):
    monkeypatch.setattr(settings, "quanyu_app_secret", "")

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )

    assert result.reason_code == cb.R_PROVIDER_UNAVAILABLE


@pytest.mark.asyncio
async def test_user_without_dingtalk_identity_is_not_bound(fake_redis, monkeypatch):
    _wire_http(monkeypatch, user={"id": AIHUB_USER, "username": "someone"})

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )

    assert result.ok is False
    assert result.reason_code == cb.R_SUBJECT_NOT_BOUND


@pytest.mark.asyncio
async def test_aihub_5xx_is_provider_unavailable(fake_redis, monkeypatch):
    # 404 才是 not_bound；5xx 属于提供方不可用
    _wire_http(monkeypatch, user_status=502)

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )

    assert result.reason_code == cb.R_PROVIDER_UNAVAILABLE


@pytest.mark.asyncio
async def test_exchange_rejected_with_bind_message_is_not_bound(fake_redis, monkeypatch):
    _wire_http(
        monkeypatch,
        user={"dingtalk_union_id": "union-1"},
        exchange=lambda r: httpx.Response(
            200, json={"code": 400, "msg": "该用户未绑定全域账号"}
        ),
    )

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )

    assert result.reason_code == cb.R_SUBJECT_NOT_BOUND


@pytest.mark.asyncio
async def test_exchange_rejected_other_message_is_provider_unavailable(
    fake_redis, monkeypatch
):
    _wire_http(
        monkeypatch,
        user={"dingtalk_union_id": "union-1"},
        exchange=lambda r: httpx.Response(200, json={"code": 500, "msg": "系统繁忙"}),
    )

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )

    assert result.reason_code == cb.R_PROVIDER_UNAVAILABLE


# ─── 正常路径与缓存 ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_exchange_returns_header_and_token(fake_redis, monkeypatch):
    _wire_http(monkeypatch, user={"dingtalk_union_id": "union-1"}, exchange=_ok_exchange())

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )

    assert result.ok is True
    assert result.reason_code == cb.R_EXCHANGED
    assert result.header == cb.DELEGATION_HEADER == "X-AI-Delegation"
    assert result.token == "delegation-token-value"
    assert result.expires_in == 300
    assert result.cached is False


@pytest.mark.asyncio
async def test_second_call_hits_cache_and_skips_upstream(fake_redis, monkeypatch):
    hits = {"exchange": 0}

    def handler(request):
        hits["exchange"] += 1
        return httpx.Response(200, json={"code": 200, "data": {"token": "t1", "expiresIn": 300}})

    _wire_http(monkeypatch, user={"dingtalk_union_id": "union-1"}, exchange=handler)

    first = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )
    second = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )

    assert first.cached is False and second.cached is True
    assert hits["exchange"] == 1
    # TTL = expires_in − margin
    key = cb._cache_key("aihub_user", AIHUB_USER, "supply_cloud", "human")
    assert fake_redis.ttls[key] == 240


@pytest.mark.asyncio
async def test_invalidate_forces_new_exchange(fake_redis, monkeypatch):
    hits = {"exchange": 0}

    def handler(request):
        hits["exchange"] += 1
        return httpx.Response(200, json={"code": 200, "data": {"token": "t1", "expiresIn": 300}})

    _wire_http(monkeypatch, user={"dingtalk_union_id": "union-1"}, exchange=handler)

    await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )
    deleted = await cb.invalidate(
        subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )
    again = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )

    assert deleted is True
    assert again.cached is False
    assert hits["exchange"] == 2


@pytest.mark.asyncio
async def test_cache_failure_degrades_to_direct_exchange(fake_redis, monkeypatch):
    class BrokenRedis:
        async def get(self, key):
            raise RuntimeError("redis down")

        async def set(self, key, value, ex=None):
            raise RuntimeError("redis down")

    monkeypatch.setattr(cb, "get_redis", lambda: BrokenRedis())
    _wire_http(monkeypatch, user={"dingtalk_union_id": "union-1"}, exchange=_ok_exchange())

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )

    assert result.ok is True
    assert result.cached is False


@pytest.mark.asyncio
async def test_actor_kind_changes_cache_bucket(fake_redis, monkeypatch):
    hits = {"exchange": 0}

    def handler(request):
        hits["exchange"] += 1
        return httpx.Response(200, json={"code": 200, "data": {"token": "t", "expiresIn": 300}})

    _wire_http(monkeypatch, user={"dingtalk_union_id": "union-1"}, exchange=handler)

    await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )
    await cb.exchange(
        None,
        subject_type="aihub_user",
        subject_id=AIHUB_USER,
        target="supply_cloud",
        actor_kind="service",
    )

    assert hits["exchange"] == 2  # 人类票与机器票不共用


# ─── AI Hub 原生提供方（aihub）─────────────────────────────────────────────


AIHUB_APP = "trade-follow"


@pytest.fixture
def aihub_target(monkeypatch):
    """把 trade_follow 登记为 AI Hub 原生应用（全域映射原样保留，两者互不影响）。"""
    monkeypatch.setattr(settings, "aihub_delegation_targets", f"trade_follow:{AIHUB_APP}")


def _aihub_ok(expires_in=300, token="aihub-ticket-value"):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"access_token": token, "expires_in": expires_in})

    return handler


def _aihub_403(reason: str) -> httpx.Response:
    return httpx.Response(403, json={"detail": {"reason": reason, "message": "无权"}})


@pytest.mark.asyncio
async def test_aihub_target_uses_aihub_provider_without_dingtalk_lookup(
    fake_redis, monkeypatch, aihub_target
):
    """AI Hub 原生目标：主体原样交给 ai-hub 换票，不查钉钉身份、不碰全域认证中心。"""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _aihub_ok()(request)

    _wire_http(monkeypatch, aihub=handler)

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="trade_follow"
    )

    assert result.ok is True
    assert result.provider == "aihub"
    assert result.header == cb.DELEGATION_HEADER == "X-AI-Delegation"
    assert result.token == "aihub-ticket-value"
    assert result.expires_in == 300
    # 只发了一次请求：ai-hub 的换票接口，带本平台的服务 key，主体与目标应用编码进请求体
    assert [str(r.url) for r in seen] == [
        "http://aihub.test/api/v1/auth/delegation/exchange"
    ]
    assert seen[0].headers["authorization"] == "Bearer ak-test"
    assert json.loads(seen[0].content) == {
        "user_id": AIHUB_USER,
        "target_app_code": AIHUB_APP,
    }


@pytest.mark.asyncio
async def test_aihub_provider_does_not_need_quanyu_secrets(fake_redis, monkeypatch, aihub_target):
    """配不配全域密钥与 aihub 提供方无关（是否配齐由各提供方自己判断）。"""
    monkeypatch.setattr(settings, "quanyu_app_secret", "")
    monkeypatch.setattr(settings, "quanyu_auth_url", "")
    _wire_http(monkeypatch, aihub=_aihub_ok())

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="trade_follow"
    )

    assert result.ok is True and result.provider == "aihub"


@pytest.mark.asyncio
async def test_aihub_provider_unconfigured_is_unavailable(fake_redis, monkeypatch, aihub_target):
    monkeypatch.setattr(settings, "ai_hub_app_key", "")
    called = []
    _wire_http(monkeypatch, aihub=lambda r: called.append(r) or _aihub_ok()(r))

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="trade_follow"
    )

    assert result.ok is False
    assert result.reason_code == cb.R_PROVIDER_UNAVAILABLE
    assert result.provider == "aihub"
    assert called == []


@pytest.mark.asyncio
async def test_unlisted_target_never_reaches_aihub(fake_redis, monkeypatch):
    """没登记在 aihub_delegation_targets 的目标 → target_unknown，不向任何上游发请求。"""
    monkeypatch.setattr(settings, "aihub_delegation_targets", "")
    called = []

    def handler(request):
        called.append(str(request.url))
        return httpx.Response(500)

    _wire_http(monkeypatch, aihub=handler, exchange=handler)

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="trade_follow"
    )

    assert result.ok is False
    assert result.reason_code == cb.R_TARGET_UNKNOWN
    assert called == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response, expected",
    [
        (_aihub_403("denied"), "subject_not_entitled"),
        (_aihub_403("caller_not_allowed"), "provider_unavailable"),
        (httpx.Response(403, json={"detail": "旧版纯文本"}), "subject_not_entitled"),
        (httpx.Response(401, json={"detail": "API Key 无效或已禁用"}), "provider_unavailable"),
        (httpx.Response(502, json={}), "provider_unavailable"),
        (httpx.Response(200, json={"access_token": "", "expires_in": 300}), "provider_unavailable"),
        (httpx.Response(200, json={"access_token": "t", "expires_in": 0}), "provider_unavailable"),
    ],
)
async def test_aihub_failures_collapse_to_stable_codes(
    fake_redis, monkeypatch, aihub_target, response, expected
):
    """用户进不了应用 → subject_not_entitled；平台自身的问题（不在名单 / key 无效 / 上游故障）
    一律 provider_unavailable——两者给用户的引导完全不同，不能混。"""
    _wire_http(monkeypatch, aihub=lambda r: response)

    result = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="trade_follow"
    )

    assert result.ok is False
    assert result.reason_code == expected
    assert result.provider == "aihub"


@pytest.mark.asyncio
async def test_aihub_tickets_are_cached_per_target_and_invalidated(fake_redis, monkeypatch, aihub_target):
    hits = {"aihub": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        hits["aihub"] += 1
        return _aihub_ok(expires_in=120)(request)

    _wire_http(monkeypatch, aihub=handler)

    first = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="trade_follow"
    )
    second = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="trade_follow"
    )

    assert first.cached is False and second.cached is True and second.provider == "aihub"
    assert hits["aihub"] == 1
    key = cb._cache_key("aihub_user", AIHUB_USER, "trade_follow", "human")
    assert fake_redis.ttls[key] == 60  # 120 − margin 60

    assert (
        await cb.invalidate(subject_type="aihub_user", subject_id=AIHUB_USER, target="trade_follow")
        is True
    )
    again = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="trade_follow"
    )
    assert again.cached is False and hits["aihub"] == 2


@pytest.mark.asyncio
async def test_quanyu_and_aihub_targets_are_independent(fake_redis, monkeypatch, aihub_target):
    """全域目标照旧走全域，AI Hub 原生目标走 ai-hub：同一用户对两类平台各持一张票。"""
    quanyu_calls, aihub_calls = [], []
    _wire_http(
        monkeypatch,
        user={"dingtalk_union_id": "union-1"},
        exchange=lambda r: quanyu_calls.append(r) or _ok_exchange(token="quanyu-ticket")(r),
        aihub=lambda r: aihub_calls.append(r) or _aihub_ok(token="aihub-ticket")(r),
    )

    quanyu = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="supply_cloud"
    )
    aihub = await cb.exchange(
        None, subject_type="aihub_user", subject_id=AIHUB_USER, target="trade_follow"
    )

    assert (quanyu.provider, quanyu.token) == ("quanyu", "quanyu-ticket")
    assert (aihub.provider, aihub.token) == ("aihub", "aihub-ticket")
    assert len(quanyu_calls) == 1 and len(aihub_calls) == 1


def test_target_mappings_are_disjoint():
    assert cb.aihub_app_for("trade_follow") == ""  # 未配置映射：谁都不算 AI Hub 原生目标
    assert cb.target_app_for("trade_follow") == ""  # 也不在全域映射里
