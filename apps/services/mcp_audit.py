"""P2-F7 审计视图：按人 / 按 server / 按决策 / 按 trace。

数据源只有两张审计表（`authz_decision_logs`、`credential_exchange_logs`）；
策略变更审计仍在授权中心页（`mcp_grants` 的 `granted_by` / `revoked_by`）。
**不读票、不读工具入参、不读业务返回体**（`02` §8.3 日志红线）。

身份口径：决策日志的 subject 是 AIHelms `users.id`，换票日志的 subject 是
AI Hub user id（换票的连接键在 AI Hub）。视图用 `users` 表把两者并到同一个人；
并对不上的主体单列成「未登记」，宁可显示孤行，也不猜是谁。

时间窗口默认 24 小时，最多 90 天；P95 取窗口内最近 5000 条决策的延迟，
够看趋势，不会把大表整列拉进内存。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.time_utils import fmt_local_time
from models.db import AuthzDecisionLog, CredentialExchangeLog, McpTool, User

WINDOW_DEFAULT_HOURS = 24
WINDOW_MAX_HOURS = 24 * 90
LATENCY_SAMPLE = 5000
TRACE_LIMIT = 200
PAGE_SIZE_MAX = 100

SUBJECT_USER = "user"
SUBJECT_AIHUB = "aihub_user"
SUBJECT_ANONYMOUS = "anonymous"


# ----------------------------------------------------------------------
# 时间窗口
# ----------------------------------------------------------------------


def window_since(hours: int | None) -> tuple[int, datetime]:
    """把「最近 N 小时」收敛成合法窗口，返回 (hours, since)。"""
    try:
        value = WINDOW_DEFAULT_HOURS if hours is None else int(hours)
    except (TypeError, ValueError):
        value = WINDOW_DEFAULT_HOURS
    value = max(1, min(value, WINDOW_MAX_HOURS))
    return value, datetime.now(timezone.utc) - timedelta(hours=value)


# ----------------------------------------------------------------------
# 纯折表：输入是 SQL 聚合行，输出是视图条目（可单测，不碰 DB）
# ----------------------------------------------------------------------


@dataclass
class _Person:
    subject_type: str
    subject_id: int | str | None
    user_id: int | None = None
    aihub_user_id: str | None = None
    name: str = ""
    decisions: int = 0
    denies: int = 0
    exchanges: int = 0
    exchange_failures: int = 0
    cached_hits: int = 0
    last_at: datetime | None = None
    reasons: Counter = field(default_factory=Counter)

    def touch(self, at: datetime | None) -> None:
        if at is not None and (self.last_at is None or at > self.last_at):
            self.last_at = at

    def to_dict(self) -> dict:
        return {
            "subject_type": self.subject_type,
            "subject_id": self.subject_id,
            "user_id": self.user_id,
            "aihub_user_id": self.aihub_user_id,
            "name": self.name,
            "decisions": self.decisions,
            "denies": self.denies,
            "exchanges": self.exchanges,
            "exchange_failures": self.exchange_failures,
            "cached_hits": self.cached_hits,
            "last_at": fmt_local_time(self.last_at),
            "reason_codes": [
                {"code": code, "count": count} for code, count in self.reasons.most_common(3)
            ],
        }


def fold_people(
    decision_rows,
    exchange_rows,
    users,
    *,
    keyword: str = "",
    limit: int = 100,
) -> list[dict]:
    """把决策/换票的聚合行折成按人列表。

    decision_rows: (subject_id, decision, reason_code, count, last_at)
    exchange_rows: (subject_id(aihub str), result, reason_code, count, last_at)
    users: (id, aihub_user_id, display_name, username)
    """
    by_aihub: dict[str, tuple[int, str]] = {}
    by_user: dict[int, tuple[str | None, str]] = {}
    for uid, aihub_id, display_name, username in users:
        name = display_name or username or f"#{uid}"
        by_user[int(uid)] = (str(aihub_id) if aihub_id else None, name)
        if aihub_id:
            by_aihub[str(aihub_id)] = (int(uid), name)

    buckets: dict[str, _Person] = {}

    for subject_id, decision, reason_code, count, last_at in decision_rows:
        count = int(count or 0)
        if subject_id is None:
            key = "anon"
            person = buckets.get(key)
            if person is None:
                person = _Person(
                    subject_type=SUBJECT_ANONYMOUS, subject_id=None, name="未识别主体"
                )
                buckets[key] = person
        else:
            key = f"user:{subject_id}"
            person = buckets.get(key)
            if person is None:
                aihub_id, name = by_user.get(int(subject_id), (None, ""))
                person = _Person(
                    subject_type=SUBJECT_USER,
                    subject_id=int(subject_id),
                    user_id=int(subject_id),
                    aihub_user_id=aihub_id,
                    name=name,
                )
                buckets[key] = person
        person.decisions += count
        if decision == "deny":
            person.denies += count
        if reason_code:
            person.reasons[str(reason_code)] += count
        person.touch(last_at)

    for subject_id, result, reason_code, count, last_at in exchange_rows:
        count = int(count or 0)
        raw = str(subject_id)
        hit = by_aihub.get(raw)
        if hit is not None:
            uid, name = hit
            key = f"user:{uid}"
            person = buckets.get(key)
            if person is None:
                person = _Person(
                    subject_type=SUBJECT_USER,
                    subject_id=uid,
                    user_id=uid,
                    aihub_user_id=raw,
                    name=name,
                )
                buckets[key] = person
        else:
            key = f"aihub:{raw}"
            person = buckets.get(key)
            if person is None:
                person = _Person(
                    subject_type=SUBJECT_AIHUB,
                    subject_id=raw,
                    aihub_user_id=raw,
                    name="",
                )
                buckets[key] = person
        person.exchanges += count
        if result != "allow":
            person.exchange_failures += count
        if reason_code:
            person.reasons[str(reason_code)] += count
        person.touch(last_at)

    items = [person.to_dict() for person in buckets.values()]
    needle = (keyword or "").strip().lower()
    if needle:
        items = [
            item
            for item in items
            if needle in (item["name"] or "").lower()
            or needle in (item["aihub_user_id"] or "").lower()
            or needle == str(item["subject_id"]).lower()
        ]
    items.sort(
        key=lambda item: (item["last_at"] or "", item["decisions"] + item["exchanges"]),
        reverse=True,
    )
    return items[: max(1, min(int(limit or 100), 500))]


def fold_servers(decision_rows, exchange_rows) -> list[dict]:
    """按 server 折表。

    decision_rows: (server_name, decision, reason_code, count, last_at)
    exchange_rows: (target, result, reason_code, count, last_at)
    """
    buckets: dict[str, dict] = {}
    reasons: dict[str, Counter] = {}

    def bucket_for(name: str) -> dict:
        item = buckets.get(name)
        if item is None:
            item = {
                "server_name": name,
                "decisions": 0,
                "denies": 0,
                "exchanges": 0,
                "exchange_failures": 0,
                "last_at": None,
            }
            buckets[name] = item
            reasons[name] = Counter()
        return item

    def touch(item: dict, at: datetime | None) -> None:
        if at is not None and (item["last_at"] is None or at > item["last_at"]):
            item["last_at"] = at

    for server_name, decision, reason_code, count, last_at in decision_rows:
        name = str(server_name)
        item = bucket_for(name)
        item["decisions"] += int(count or 0)
        if decision == "deny":
            item["denies"] += int(count or 0)
        if reason_code:
            reasons[name][str(reason_code)] += int(count or 0)
        touch(item, last_at)

    for target, result, reason_code, count, last_at in exchange_rows:
        name = str(target)
        item = bucket_for(name)
        item["exchanges"] += int(count or 0)
        if result != "allow":
            item["exchange_failures"] += int(count or 0)
        if reason_code:
            reasons[name][str(reason_code)] += int(count or 0)
        touch(item, last_at)

    items = []
    for name, item in buckets.items():
        item["reason_codes"] = [
            {"code": code, "count": count} for code, count in reasons[name].most_common(5)
        ]
        item["last_at"] = fmt_local_time(item["last_at"])
        items.append(item)
    items.sort(
        key=lambda item: (item["last_at"] or "", item["decisions"] + item["exchanges"]),
        reverse=True,
    )
    return items


def percentile(values, ratio: float) -> int | None:
    """最近邻百分位（样本已截断，够看趋势）。"""
    numbers = [int(v) for v in values if v is not None]
    if not numbers:
        return None
    numbers.sort()
    index = min(len(numbers) - 1, max(0, int(round(ratio * (len(numbers) - 1)))))
    return numbers[index]


def summarize(
    decision_rows, exchange_rows, latencies, subject_count, server_count, *, hours: int
) -> dict:
    """概览折表（纯函数，可单测）。

    decision_rows: (decision, reason_code, count)
    exchange_rows: (result, reason_code, cached, count)
    subject_count / server_count: 窗口内 distinct 主体数与 server 数（SQL 另查）
    """
    decisions_total = sum(int(row[2] or 0) for row in decision_rows)
    decisions_deny = sum(int(row[2] or 0) for row in decision_rows if row[0] == "deny")

    reason_counter: Counter = Counter()
    for decision, reason_code, count in decision_rows:
        if reason_code:
            reason_counter[(str(decision), str(reason_code))] += int(count or 0)

    exchanges_total = sum(int(row[3] or 0) for row in exchange_rows)
    exchanges_deny = sum(int(row[3] or 0) for row in exchange_rows if row[0] != "allow")
    exchange_reasons: Counter = Counter()
    cached_hits = 0
    for result, reason_code, cached, count in exchange_rows:
        if reason_code and result != "allow":
            exchange_reasons[str(reason_code)] += int(count or 0)
        if cached:
            cached_hits += int(count or 0)

    values = [int(v) for v in latencies if v is not None]
    return {
        "hours": hours,
        "decisions": {
            "total": decisions_total,
            "deny": decisions_deny,
            "allow": decisions_total - decisions_deny,
            "subjects": int(subject_count or 0),
            "p50_latency_ms": percentile(values, 0.5),
            "p95_latency_ms": percentile(values, 0.95),
            "sampled": len(values),
        },
        "credentials": {
            "total": exchanges_total,
            "deny": exchanges_deny,
            "allow": exchanges_total - exchanges_deny,
            "cached_hits": cached_hits,
            "reason_codes": [
                {"code": code, "count": count}
                for code, count in exchange_reasons.most_common(5)
            ],
        },
        "servers": int(server_count or 0),
        "reasons": [
            {"decision": decision, "code": code, "count": count}
            for (decision, code), count in reason_counter.most_common(8)
        ],
    }


# ----------------------------------------------------------------------
# 查询
# ----------------------------------------------------------------------


def _page_args(page: int, page_size: int) -> tuple[int, int]:
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 20), PAGE_SIZE_MAX))
    return page, page_size


async def _load_users(session: AsyncSession, *, user_ids, aihub_ids):
    user_ids = [int(i) for i in user_ids if i is not None]
    aihub_ids = [str(i) for i in aihub_ids if i]
    if not user_ids and not aihub_ids:
        return []
    clauses = []
    if user_ids:
        clauses.append(User.id.in_(user_ids))
    if aihub_ids:
        clauses.append(User.aihub_user_id.in_(aihub_ids))
    condition = clauses[0] if len(clauses) == 1 else clauses[0] | clauses[1]
    rows = (
        await session.execute(
            select(User.id, User.aihub_user_id, User.display_name, User.username).where(
                condition
            )
        )
    ).all()
    return [tuple(row) for row in rows]


async def _aihub_id_of(session: AsyncSession, user_id: int) -> str | None:
    row = await session.execute(select(User.aihub_user_id).where(User.id == user_id))
    value = row.scalar_one_or_none()
    return str(value) if value else None


async def _tool_risks(session: AsyncSession, tool_keys) -> dict[str, str]:
    keys = [str(key) for key in tool_keys if key]
    if not keys:
        return {}
    rows = (
        await session.execute(
            select(McpTool.tool_key, McpTool.risk_level).where(McpTool.tool_key.in_(keys))
        )
    ).all()
    return {str(key): str(risk or "read") for key, risk in rows if key}


async def people_overview(
    session: AsyncSession, *, hours: int | None = None, keyword: str = "", limit: int = 100
) -> dict:
    hours, since = window_since(hours)
    decision_rows = (
        await session.execute(
            select(
                AuthzDecisionLog.subject_id,
                AuthzDecisionLog.decision,
                AuthzDecisionLog.reason_code,
                func.count(),
                func.max(AuthzDecisionLog.created_at),
            )
            .where(AuthzDecisionLog.created_at >= since)
            .group_by(
                AuthzDecisionLog.subject_id,
                AuthzDecisionLog.decision,
                AuthzDecisionLog.reason_code,
            )
        )
    ).all()
    exchange_rows = (
        await session.execute(
            select(
                CredentialExchangeLog.subject_id,
                CredentialExchangeLog.result,
                CredentialExchangeLog.reason_code,
                func.count(),
                func.max(CredentialExchangeLog.created_at),
            )
            .where(CredentialExchangeLog.created_at >= since)
            .group_by(
                CredentialExchangeLog.subject_id,
                CredentialExchangeLog.result,
                CredentialExchangeLog.reason_code,
            )
        )
    ).all()

    users = await _load_users(
        session,
        user_ids=[row[0] for row in decision_rows if row[0] is not None],
        aihub_ids=[row[0] for row in exchange_rows],
    )
    items = fold_people(decision_rows, exchange_rows, users, keyword=keyword, limit=limit)
    return {"hours": hours, "items": items}


async def servers_overview(session: AsyncSession, *, hours: int | None = None) -> dict:
    hours, since = window_since(hours)
    decision_rows = (
        await session.execute(
            select(
                AuthzDecisionLog.server_name,
                AuthzDecisionLog.decision,
                AuthzDecisionLog.reason_code,
                func.count(),
                func.max(AuthzDecisionLog.created_at),
            )
            .where(AuthzDecisionLog.created_at >= since)
            .group_by(
                AuthzDecisionLog.server_name,
                AuthzDecisionLog.decision,
                AuthzDecisionLog.reason_code,
            )
        )
    ).all()
    exchange_rows = (
        await session.execute(
            select(
                CredentialExchangeLog.target,
                CredentialExchangeLog.result,
                CredentialExchangeLog.reason_code,
                func.count(),
                func.max(CredentialExchangeLog.created_at),
            )
            .where(CredentialExchangeLog.created_at >= since)
            .group_by(
                CredentialExchangeLog.target,
                CredentialExchangeLog.result,
                CredentialExchangeLog.reason_code,
            )
        )
    ).all()
    return {"hours": hours, "items": fold_servers(decision_rows, exchange_rows)}


async def list_decisions(
    session: AsyncSession,
    *,
    page: int = 1,
    page_size: int = 20,
    hours: int | None = None,
    user_id: int | None = None,
    server_name: str = "",
    tool_name: str = "",
    decision: str = "",
    reason_code: str = "",
    trace_id: str = "",
) -> dict:
    hours, since = window_since(hours)
    clauses = [AuthzDecisionLog.created_at >= since]
    if user_id:
        clauses.append(AuthzDecisionLog.subject_id == user_id)
    if server_name:
        clauses.append(AuthzDecisionLog.server_name == server_name)
    if tool_name:
        clauses.append(AuthzDecisionLog.tool_name == tool_name)
    if decision:
        clauses.append(AuthzDecisionLog.decision == decision)
    if reason_code:
        clauses.append(AuthzDecisionLog.reason_code == reason_code)
    if trace_id:
        clauses.append(AuthzDecisionLog.trace_id == trace_id.strip())

    page, page_size = _page_args(page, page_size)
    total = (
        await session.execute(
            select(func.count()).select_from(AuthzDecisionLog).where(*clauses)
        )
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(AuthzDecisionLog)
                .where(*clauses)
                .order_by(AuthzDecisionLog.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )

    users = await _load_users(
        session, user_ids=[row.subject_id for row in rows if row.subject_id], aihub_ids=[]
    )
    names = {int(uid): (display or username or f"#{uid}") for uid, _a, display, username in users}
    risks = await _tool_risks(session, [row.tool_key for row in rows if row.tool_key])
    return {
        "hours": hours,
        "page": page,
        "page_size": page_size,
        "total": int(total or 0),
        "items": [_serialize_decision(row, names, risks) for row in rows],
    }


async def list_credentials(
    session: AsyncSession,
    *,
    page: int = 1,
    page_size: int = 20,
    hours: int | None = None,
    user_id: int | None = None,
    server_name: str = "",
    result: str = "",
    reason_code: str = "",
    trace_id: str = "",
) -> dict:
    hours, since = window_since(hours)
    clauses = [CredentialExchangeLog.created_at >= since]
    if user_id:
        aihub_id = await _aihub_id_of(session, user_id)
        # 没绑 AI Hub 身份的人不可能有换票记录：用不会命中的值收敛成空表
        clauses.append(CredentialExchangeLog.subject_id == (aihub_id or "-"))
    if server_name:
        clauses.append(CredentialExchangeLog.target == server_name)
    if result:
        clauses.append(CredentialExchangeLog.result == result)
    if reason_code:
        clauses.append(CredentialExchangeLog.reason_code == reason_code)
    if trace_id:
        clauses.append(CredentialExchangeLog.trace_id == trace_id.strip())

    page, page_size = _page_args(page, page_size)
    total = (
        await session.execute(
            select(func.count()).select_from(CredentialExchangeLog).where(*clauses)
        )
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(CredentialExchangeLog)
                .where(*clauses)
                .order_by(CredentialExchangeLog.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )

    users = await _load_users(
        session, user_ids=[], aihub_ids=[row.subject_id for row in rows if row.subject_id]
    )
    by_aihub = {
        str(aihub): (int(uid), display or username or f"#{uid}")
        for uid, aihub, display, username in users
        if aihub
    }
    return {
        "hours": hours,
        "page": page,
        "page_size": page_size,
        "total": int(total or 0),
        "items": [_serialize_credential(row, by_aihub) for row in rows],
    }


async def trace_detail(session: AsyncSession, trace_id: str) -> dict:
    """一条 trace 的决策与换票（`05` S8：一个 trace id 还原全链路）。"""
    value = (trace_id or "").strip()
    decisions = (
        (
            await session.execute(
                select(AuthzDecisionLog)
                .where(AuthzDecisionLog.trace_id == value)
                .order_by(AuthzDecisionLog.id.asc())
                .limit(TRACE_LIMIT)
            )
        )
        .scalars()
        .all()
    )
    credentials = (
        (
            await session.execute(
                select(CredentialExchangeLog)
                .where(CredentialExchangeLog.trace_id == value)
                .order_by(CredentialExchangeLog.id.asc())
                .limit(TRACE_LIMIT)
            )
        )
        .scalars()
        .all()
    )

    users = await _load_users(
        session,
        user_ids=[row.subject_id for row in decisions if row.subject_id],
        aihub_ids=[row.subject_id for row in credentials if row.subject_id],
    )
    names = {int(uid): (display or username or f"#{uid}") for uid, _a, display, username in users}
    by_aihub = {
        str(aihub): (int(uid), display or username or f"#{uid}")
        for uid, aihub, display, username in users
        if aihub
    }
    risks = await _tool_risks(session, [row.tool_key for row in decisions if row.tool_key])
    return {
        "trace_id": value,
        "decisions": [_serialize_decision(row, names, risks) for row in decisions],
        "credentials": [_serialize_credential(row, by_aihub) for row in credentials],
    }


async def overview(session: AsyncSession, *, hours: int | None = None) -> dict:
    hours, since = window_since(hours)
    decision_rows = (
        await session.execute(
            select(
                AuthzDecisionLog.decision,
                AuthzDecisionLog.reason_code,
                func.count(),
            )
            .where(AuthzDecisionLog.created_at >= since)
            .group_by(AuthzDecisionLog.decision, AuthzDecisionLog.reason_code)
        )
    ).all()
    exchange_rows = (
        await session.execute(
            select(
                CredentialExchangeLog.result,
                CredentialExchangeLog.reason_code,
                CredentialExchangeLog.cached,
                func.count(),
            )
            .where(CredentialExchangeLog.created_at >= since)
            .group_by(
                CredentialExchangeLog.result,
                CredentialExchangeLog.reason_code,
                CredentialExchangeLog.cached,
            )
        )
    ).all()
    latencies = (
        (
            await session.execute(
                select(AuthzDecisionLog.latency_ms)
                .where(
                    AuthzDecisionLog.created_at >= since,
                    AuthzDecisionLog.latency_ms.is_not(None),
                )
                .order_by(AuthzDecisionLog.id.desc())
                .limit(LATENCY_SAMPLE)
            )
        )
        .scalars()
        .all()
    )
    subject_count = (
        await session.execute(
            select(func.count(func.distinct(AuthzDecisionLog.subject_id))).where(
                AuthzDecisionLog.created_at >= since,
                AuthzDecisionLog.subject_id.is_not(None),
            )
        )
    ).scalar_one()
    server_count = (
        await session.execute(
            select(func.count(func.distinct(AuthzDecisionLog.server_name))).where(
                AuthzDecisionLog.created_at >= since
            )
        )
    ).scalar_one()
    return summarize(
        decision_rows,
        exchange_rows,
        latencies,
        subject_count,
        server_count,
        hours=hours,
    )


# ----------------------------------------------------------------------
# 序列化
# ----------------------------------------------------------------------


def _serialize_decision(
    row: AuthzDecisionLog, names: dict[int, str], risks: dict[str, str]
) -> dict:
    subject_id = row.subject_id
    return {
        "id": row.id,
        "created_at": fmt_local_time(row.created_at),
        "subject_type": row.subject_type,
        "subject_id": subject_id,
        "subject_name": names.get(int(subject_id), "") if subject_id else "",
        "actor_kind": row.actor_kind,
        "actor_service_account_id": row.actor_service_account_id,
        "server_name": row.server_name,
        "tool_name": row.tool_name,
        "tool_key": row.tool_key,
        "tool_risk_level": risks.get(str(row.tool_key or ""), ""),
        "decision": row.decision,
        "reason_code": row.reason_code,
        "policy_version": row.policy_version,
        "trace_id": row.trace_id,
        "latency_ms": row.latency_ms,
    }


def _serialize_credential(row: CredentialExchangeLog, by_aihub: dict) -> dict:
    hit = by_aihub.get(str(row.subject_id))
    return {
        "id": row.id,
        "created_at": fmt_local_time(row.created_at),
        "subject_type": row.subject_type,
        "subject_id": row.subject_id,
        "user_id": hit[0] if hit else None,
        "subject_name": hit[1] if hit else "",
        "actor_kind": row.actor_kind,
        "target": row.target,
        "provider": row.provider,
        "result": row.result,
        "reason_code": row.reason_code,
        "cached": row.cached,
        "expires_in": row.expires_in,
        "latency_ms": row.latency_ms,
        "trace_id": row.trace_id,
    }
