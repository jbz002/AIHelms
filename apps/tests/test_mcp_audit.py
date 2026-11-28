"""P2-F7 审计视图：折表语义、窗口收敛、trace 落审计。

不起 DB：直接喂 SQL 聚合行的替身给纯函数；换票 trace 那条用 fake session
验证「写进审计行的只有 trace id，没有票」。
"""

from datetime import datetime, timedelta, timezone

import pytest

from api.v1.mcp_audit import router as audit_router
from services import credential_broker as cb
from services import mcp_audit as ma

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
USERS = [
    (1, "69f2ad48fdcb2baa290629c2", "张三", "zhangsan"),
    (2, None, "", "lisi"),  # 没绑 AI Hub 身份
]


# ─── 按人 ───────────────────────────────────────────────────────────────────


def test_person_merges_decision_and_exchange_via_aihub_id():
    decision_rows = [(1, "allow", "granted", 5, NOW)]
    exchange_rows = [("69f2ad48fdcb2baa290629c2", "allow", "exchanged", 2, NOW)]

    items = ma.fold_people(decision_rows, exchange_rows, USERS)

    assert len(items) == 1
    person = items[0]
    assert person["user_id"] == 1
    assert person["name"] == "张三"
    assert person["aihub_user_id"] == "69f2ad48fdcb2baa290629c2"
    assert person["decisions"] == 5
    assert person["exchanges"] == 2


def test_person_deny_counts_and_reason_codes():
    decision_rows = [
        (2, "deny", "no_grant", 3, NOW),
        (2, "allow", "granted", 7, NOW - timedelta(minutes=5)),
    ]
    exchange_rows = [("unknown-aihub-id", "deny", "subject_not_bound", 1, NOW)]

    items = ma.fold_people(decision_rows, exchange_rows, USERS)
    by_key = {(i["subject_type"], str(i["subject_id"])): i for i in items}

    lisi = by_key[("user", "2")]
    assert lisi["decisions"] == 10
    assert lisi["denies"] == 3
    assert lisi["name"] == "lisi"  # display_name 空时回落 username
    # 原因码按次数降序：放行的 7 次在前，拒绝的 3 次仍可见
    assert lisi["reason_codes"][0] == {"code": "granted", "count": 7}
    assert lisi["reason_codes"][-1] == {"code": "no_grant", "count": 3}

    # 换票日志里的主体在 users 表里对不上 → 单列成未登记，不猜是谁
    orphan = by_key[("aihub_user", "unknown-aihub-id")]
    assert orphan["exchanges"] == 1
    assert orphan["exchange_failures"] == 1
    assert orphan["name"] == ""


def test_person_anonymous_decisions_are_kept_visible():
    items = ma.fold_people([(None, "deny", "subject_unknown", 2, NOW)], [], USERS)
    assert len(items) == 1
    assert items[0]["subject_type"] == "anonymous"
    assert items[0]["name"] == "未识别主体"
    assert items[0]["denies"] == 2


def test_person_keyword_filter_matches_name_aihub_and_local_id():
    decision_rows = [(1, "allow", "granted", 1, NOW)]
    exchange_rows = [("69f2ad48fdcb2baa290629c2", "allow", "exchanged", 1, NOW)]

    assert [i["user_id"] for i in ma.fold_people(decision_rows, exchange_rows, USERS, keyword="张")] == [1]
    assert [i["user_id"] for i in ma.fold_people(decision_rows, exchange_rows, USERS, keyword="69f2")] == [1]
    assert [i["user_id"] for i in ma.fold_people(decision_rows, exchange_rows, USERS, keyword="1")] == [1]
    assert ma.fold_people(decision_rows, exchange_rows, USERS, keyword="王五") == []


def test_person_sorted_by_last_activity_then_volume():
    decision_rows = [
        (1, "allow", "granted", 1, NOW - timedelta(hours=2)),
        (2, "allow", "granted", 9, NOW - timedelta(hours=1)),
    ]
    items = ma.fold_people(decision_rows, [], USERS)
    assert [i["user_id"] for i in items] == [2, 1]


# ─── 按 server ──────────────────────────────────────────────────────────────


def test_server_fold_merges_decisions_and_exchanges():
    decision_rows = [
        ("supply_cloud", "deny", "no_grant", 2, NOW),
        ("supply_cloud", "allow", "granted", 8, NOW),
        ("docs_mcp_server", "allow", "public_server", 4, NOW - timedelta(minutes=1)),
    ]
    exchange_rows = [("supply_cloud", "deny", "subject_not_bound", 1, NOW)]

    items = ma.fold_servers(decision_rows, exchange_rows)
    by_name = {i["server_name"]: i for i in items}

    supply = by_name["supply_cloud"]
    assert supply["decisions"] == 10
    assert supply["denies"] == 2
    assert supply["exchanges"] == 1
    assert supply["exchange_failures"] == 1
    assert {"code": "subject_not_bound", "count": 1} in supply["reason_codes"]

    docs = by_name["docs_mcp_server"]
    assert docs["decisions"] == 4
    assert docs["exchanges"] == 0
    # 最近的排前面
    assert items[0]["server_name"] == "supply_cloud"


# ─── 概览 ───────────────────────────────────────────────────────────────────


def test_summarize_totals_and_percentiles():
    decision_rows = [
        ("allow", "granted", 8),
        ("allow", "public_server", 4),
        ("deny", "no_grant", 2),
    ]
    exchange_rows = [
        ("allow", "exchanged", False, 5),
        ("allow", "exchanged", True, 3),
        ("deny", "subject_not_bound", False, 2),
    ]
    latencies = [1, 2, 3, 4, 100]

    data = ma.summarize(decision_rows, exchange_rows, latencies, 4, 3, hours=24)

    assert data["decisions"]["total"] == 14
    assert data["decisions"]["deny"] == 2
    assert data["decisions"]["allow"] == 12
    assert data["decisions"]["subjects"] == 4
    assert data["decisions"]["p50_latency_ms"] == 3
    assert data["decisions"]["p95_latency_ms"] == 100
    assert data["decisions"]["sampled"] == 5
    assert data["credentials"]["total"] == 10
    assert data["credentials"]["deny"] == 2
    assert data["credentials"]["cached_hits"] == 3
    assert data["credentials"]["reason_codes"] == [{"code": "subject_not_bound", "count": 2}]
    assert data["servers"] == 3
    assert data["reasons"][0] == {"decision": "allow", "code": "granted", "count": 8}


def test_percentile_edge_cases():
    assert ma.percentile([], 0.95) is None
    assert ma.percentile([7], 0.95) == 7
    assert ma.percentile([10, 1, 5], 0.5) == 5
    assert ma.percentile([1, 2, 3, 4], 0.95) == 4


def test_window_since_clamps():
    hours, since = ma.window_since(None)
    assert hours == ma.WINDOW_DEFAULT_HOURS
    assert since.tzinfo is not None

    assert ma.window_since(0)[0] == 1
    assert ma.window_since(10**6)[0] == ma.WINDOW_MAX_HOURS
    assert ma.window_since("bad")[0] == ma.WINDOW_DEFAULT_HOURS


# ─── 换票审计带 trace（不记票）─────────────────────────────────────────────


class _FakeSession:
    def __init__(self):
        self.added: list = []
        self.committed = False

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.committed = True

    async def rollback(self):
        pass


@pytest.mark.asyncio
async def test_exchange_audit_carries_trace_id_and_no_ticket(monkeypatch):
    async def fake_inner(**kwargs):
        return cb.CredentialResult(
            ok=True,
            reason_code=cb.R_EXCHANGED,
            token="TICKET-SECRET",
            expires_in=600,
            provider="quanyu",
        )

    monkeypatch.setattr(cb, "_exchange_inner", fake_inner)
    session = _FakeSession()

    result = await cb.exchange(
        session,
        subject_type="aihub_user",
        subject_id="69f2ad48fdcb2baa290629c2",
        target="supply_cloud",
        trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
    )

    assert result.ok is True
    assert session.committed is True
    row = session.added[0]
    assert row.trace_id == "4bf92f3577b34da6a3ce929d0e0e4736"
    assert row.target == "supply_cloud"
    # 红线：审计行里不能出现票
    assert "TICKET-SECRET" not in repr(vars(row))


# ─── 路由 ───────────────────────────────────────────────────────────────────


def test_audit_routes_registered():
    paths = {route.path for route in audit_router.routes}
    assert {
        "/mcp/audit/overview",
        "/mcp/audit/people",
        "/mcp/audit/servers",
        "/mcp/audit/decisions",
        "/mcp/audit/credentials",
        "/mcp/audit/trace/{trace_id}",
    } <= paths
