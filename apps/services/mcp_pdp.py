"""P2 PDP：MCP 工具调用的差量策略决策。

**为什么需要它**：网关（LiteLLM `object_permission`）已经强制了「用户 × server × tool」的
静态授权，但那套权限表达不了三类东西：

1. **机器代人类**——服务账号代表某员工调用，必须有一条未过期的委托，
   且该 server 显式允许机器委托；
2. **写/敏感工具需要显式授权**——公共 server 在 P1 已被禁止包含非只读工具，
   所以这里的「显式」就是授权矩阵里的 server 级或工具束授权；
3. **下线 / 未过审的工具**——网关侧没有审核状态，只能在这里兜。

**只对差量策略调用**：只读工具 + 人类 actor 时，网关权限已是完整判定，mcp_proxy 不调本接口。
**fail-closed**：本服务不可用时，mcp_proxy 对差量策略对象一律拒绝；只读工具不受影响。

决策结果会落 `authz_decision_logs`（allow 与 deny 都记），不记工具入参与业务返回体。
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from sqlalchemy.ext.asyncio import AsyncSession

from core.redis_client import get_redis
from models.db import AuthzDecisionLog
from repositories import mcp_authz_repo, mcp_repo, service_account_repo
from services import mcp_authz_service, service_account_service

logger = logging.getLogger(__name__)

# ─── 原因码（稳定码，文案由调用方本地化）────────────────────────────────────

R_GRANTED = "granted"
R_PUBLIC_SERVER = "public_server"
R_NO_GRANT = "no_grant"
R_SERVER_OFFLINE = "server_offline"
R_TOOL_NOT_FOUND = "tool_not_found"
R_TOOL_NOT_APPROVED = "tool_not_approved"
R_MACHINE_SELF = "machine_self_no_grant"
R_MACHINE_NOT_ALLOWED = "machine_delegation_disabled"
R_DELEGATION_MISSING = "delegation_missing"
R_DELEGATION_EXPIRED = "delegation_expired"
R_DELEGATION_REVOKED = "delegation_revoked"

ACTOR_HUMAN = "human"
ACTOR_SERVICE = "service"

CACHE_TTL_SECONDS = 30


@dataclass
class Decision:
    decision: str
    reason_code: str
    policy_version: int | None = None
    obligations: dict = field(default_factory=dict)
    decision_id: str = ""
    cached: bool = False
    latency_ms: int = 0
    server_id: int | None = None
    tool_key: str | None = None
    tool_risk: str | None = None

    def to_dict(self) -> dict:
        return {
            "decision": self.decision,
            "reason_code": self.reason_code,
            "policy_version": self.policy_version,
            "obligations": self.obligations,
            "decision_id": self.decision_id,
            "cached": self.cached,
            "latency_ms": self.latency_ms,
            # 供 mcp_proxy 在 PDP 不可用时判断「已知只读 → 放行」
            "tool_risk": self.tool_risk,
        }


# 进程内 LRU（这里用带过期的 dict 即可：key 里带 policy_version，撤销即自然失效）
_CACHE: dict[tuple, tuple[float, Decision]] = {}


def _cache_get(key: tuple) -> Decision | None:
    hit = _CACHE.get(key)
    if hit is None:
        return None
    expires_at, decision = hit
    if expires_at < time.monotonic():
        _CACHE.pop(key, None)
        return None
    return decision


def _cache_put(key: tuple, decision: Decision) -> None:
    if len(_CACHE) > 5000:  # 兜底清理，避免长跑进程无限增长
        now = time.monotonic()
        for k in [k for k, (exp, _) in _CACHE.items() if exp < now]:
            _CACHE.pop(k, None)
    _CACHE[key] = (time.monotonic() + CACHE_TTL_SECONDS, decision)


# 元数据与授权集也按 policy_version 缓存：这两段才是 miss 路径的大头
# （prod 实测：元数据 4.4ms + 授权编译 8.8ms，占 miss 路径的九成）。
# 撤销/发布/审核态变更都会 bump policy_version，键一变自然失效；
# TTL 只用于兜住「没 bump 版本的改动」与内存回收。
_META_CACHE: dict[tuple[str, int], tuple] = {}
_AUTHZ_CACHE: dict[tuple[int, int], tuple] = {}

# Redis 是 L2：进程重启或长时间没调用时，进程内缓存是空的，冷启动仍要 14ms。
# L2 的键同样带 policy_version，任何授权/元数据变更 bump 版本即自然失效；
# 600s TTL 只负责回收。Redis 不可用时静默降级到 DB（缓存故障不影响判定）。
_L2_PREFIX = "aihelms:pdp:"
_L2_TTL_SECONDS = 600
# 单测里关掉，避免依赖本机是否恰好跑着 Redis（生产保持开启）
L2_ENABLED = True

_MISSING = object()


def _ttl_get(store: dict, key: tuple):
    hit = store.get(key)
    if hit is None:
        return _MISSING
    expires_at, value = hit
    if expires_at < time.monotonic():
        store.pop(key, None)
        return _MISSING
    return value


def _ttl_put(store: dict, key: tuple, value) -> None:
    if len(store) > 5000:  # 兜底清理，避免长跑进程无限增长
        now = time.monotonic()
        for k in [k for k, (exp, _) in store.items() if exp < now]:
            store.pop(k, None)
        if len(store) > 5000:
            store.clear()  # 全是新鲜条目：宁可重算，也不无限涨
    store[key] = (time.monotonic() + CACHE_TTL_SECONDS, value)


def clear_cache() -> None:
    _CACHE.clear()
    _META_CACHE.clear()
    _AUTHZ_CACHE.clear()


# ─── 判定 ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ToolMeta:
    tool_name: str
    tool_key: str | None
    is_active: bool
    review_status: str
    risk_level: str


@dataclass(frozen=True)
class ServerMeta:
    """一次判定需要的全部静态信息（不持有 ORM 对象，跨 session 缓存安全）。"""

    id: int
    server_name: str
    online: bool
    is_public: bool
    allow_machine_delegation: bool
    tools: dict[str, ToolMeta]

# server 不存在时缓存这个占位（而不是 None）——None 在 _decide 里表示「没传」，
# 两者混用会让「下线 server」每次都重新查一遍元数据。
_OFFLINE_META = ServerMeta(
    id=0,
    server_name="",
    online=False,
    is_public=False,
    allow_machine_delegation=False,
    tools={},
)


def _l2_key(kind: str, ident: str, policy_version: int | None) -> str:
    return f"{_L2_PREFIX}{kind}:{ident}:{policy_version or 0}"


async def _l2_get(key: str):
    if not L2_ENABLED:
        return None
    try:
        raw = await get_redis().get(key)
    except Exception as exc:  # noqa: BLE001 —— 缓存故障不能影响判定
        logger.debug("[pdp] Redis 读取失败（%s），按未命中处理", type(exc).__name__)
        return None
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


async def _l2_put(key: str, value: dict) -> None:
    if not L2_ENABLED:
        return
    try:
        await get_redis().set(
            key, json.dumps(value, ensure_ascii=False), ex=_L2_TTL_SECONDS
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("[pdp] Redis 写入失败（%s）", type(exc).__name__)


def _meta_to_dict(meta: ServerMeta) -> dict:
    return {
        "id": meta.id,
        "server_name": meta.server_name,
        "online": meta.online,
        "is_public": meta.is_public,
        "allow_machine_delegation": meta.allow_machine_delegation,
        "tools": {
            name: {
                "tool_key": tool.tool_key,
                "is_active": tool.is_active,
                "review_status": tool.review_status,
                "risk_level": tool.risk_level,
            }
            for name, tool in meta.tools.items()
        },
    }


def _meta_from_dict(data: dict) -> ServerMeta:
    return ServerMeta(
        id=int(data.get("id") or 0),
        server_name=str(data.get("server_name") or ""),
        online=bool(data.get("online")),
        is_public=bool(data.get("is_public")),
        allow_machine_delegation=bool(data.get("allow_machine_delegation")),
        tools={
            str(name): ToolMeta(
                tool_name=str(name),
                tool_key=item.get("tool_key"),
                is_active=bool(item.get("is_active")),
                review_status=str(item.get("review_status") or "approved"),
                risk_level=str(item.get("risk_level") or "read"),
            )
            for name, item in (data.get("tools") or {}).items()
        },
    )


def _authz_to_dict(value: tuple[set[int], dict[int, set[str]]]) -> dict:
    servers, limits = value
    return {
        "servers": sorted(int(item) for item in servers),
        "limits": {str(k): sorted(v) for k, v in limits.items()},
    }


def _authz_from_dict(data: dict) -> tuple[set[int], dict[int, set[str]]]:
    servers = {int(item) for item in (data.get("servers") or [])}
    limits = {
        int(k): set(v) for k, v in (data.get("limits") or {}).items()
    }
    return servers, limits


async def _load_meta(session: AsyncSession, server_name: str) -> ServerMeta | None:
    server = await mcp_repo.find_server_by_name(session, server_name)
    if server is None:
        return None
    tools = {
        item.tool_name: ToolMeta(
            tool_name=item.tool_name,
            tool_key=item.tool_key,
            is_active=bool(item.is_active),
            review_status=item.review_status or "approved",
            risk_level=item.risk_level or "read",
        )
        for item in await mcp_repo.find_tools_by_server(session, server.id)
    }
    return ServerMeta(
        id=server.id,
        server_name=server.server_name,
        online=bool(
            server.is_published
            and not server.requires_approval
            and server.sync_to_litellm
        ),
        is_public=bool(server.is_public),
        allow_machine_delegation=bool(server.allow_machine_delegation),
        tools=tools,
    )


async def _meta_for(
    session: AsyncSession, server_name: str, policy_version: int | None
) -> ServerMeta | None:
    key = (server_name, policy_version or 0)
    hit = _ttl_get(_META_CACHE, key)
    if hit is not _MISSING:
        return hit
    l2_key = _l2_key("meta", server_name, policy_version)
    payload = await _l2_get(l2_key)
    if payload is not None:
        meta = _meta_from_dict(payload)
        _ttl_put(_META_CACHE, key, meta)
        return meta
    meta = await _load_meta(session, server_name)
    cached = _OFFLINE_META if meta is None else meta
    _ttl_put(_META_CACHE, key, cached)
    await _l2_put(l2_key, _meta_to_dict(cached))
    return cached


async def _authorization_for(
    session: AsyncSession, user_id: int, policy_version: int | None
) -> tuple[set[int], dict[int, set[str]]]:
    key = (user_id, policy_version or 0)
    hit = _ttl_get(_AUTHZ_CACHE, key)
    if hit is not _MISSING:
        return hit
    l2_key = _l2_key("authz", str(user_id), policy_version)
    payload = await _l2_get(l2_key)
    if payload is not None:
        value = _authz_from_dict(payload)
        _ttl_put(_AUTHZ_CACHE, key, value)
        return value
    value = await _user_authorization(session, user_id)
    _ttl_put(_AUTHZ_CACHE, key, value)
    await _l2_put(l2_key, _authz_to_dict(value))
    return value


async def _user_authorization(
    session: AsyncSession, user_id: int
) -> tuple[set[int], dict[int, set[str]]]:
    """该用户此刻「按授权矩阵」能用的 server 与工具级限制（与编译产物同源）。"""
    context = await mcp_authz_service.load_context(session)
    subjects = await mcp_authz_service.subjects_for_user(session, user_id)
    grants = await mcp_authz_repo.find_grants_for_subjects(
        session, sorted(subjects, key=lambda s: (s[0], s[1] or 0))
    )
    views = [
        mcp_authz_service.GrantView(
            subject_type=g.subject_type,
            subject_id=g.subject_id,
            target_type=g.target_type,
            target_id=g.target_id,
            effect=g.effect,
        )
        for g in grants
    ]
    compiled = mcp_authz_service.compile_grants(
        views,
        subjects,
        server_names=context.server_names,
        published_ids=context.published_ids,
        public_ids=context.public_ids,
        approved_tools=context.approved_tools,
        toolset_items=context.toolset_items,
        toolset_names=context.toolset_names,
    )
    tools: dict[int, set[str]] = {}
    for name, names in (compiled.tool_permissions or {}).items():
        for server_id, server_name in context.server_names.items():
            if server_name == name:
                tools[server_id] = set(names)
    return set(compiled.server_ids), tools


async def _decide(
    session: AsyncSession,
    *,
    subject_type: str,
    subject_id: int | None,
    actor_kind: str,
    actor_service_account_id: int | None,
    server_name: str,
    tool_name: str | None,
    policy_version: int | None,
    meta: ServerMeta | None = None,
) -> Decision:
    tool_risk: str | None = None

    def deny(reason: str, **kw) -> Decision:
        kw.setdefault("tool_risk", tool_risk)
        return Decision(
            decision="deny",
            reason_code=reason,
            policy_version=policy_version,
            decision_id=str(uuid.uuid4()),
            **kw,
        )

    if meta is None:
        meta = await _load_meta(session, server_name)
    if meta is None or not meta.online:
        return deny(R_SERVER_OFFLINE)

    tool = meta.tools.get(tool_name) if tool_name else None
    if tool_name:
        if tool is None or not tool.is_active:
            return deny(R_TOOL_NOT_FOUND, server_id=meta.id)
        if tool.review_status != "approved":
            return deny(R_TOOL_NOT_APPROVED, server_id=meta.id, tool_key=tool.tool_key)

    tool_key = tool.tool_key if tool is not None else None
    if tool is not None:
        tool_risk = tool.risk_level or "read"

    # 没有数据主体：机器自身（P2 v1 没有服务账号自有授权的模型，一律拒）或匿名人类
    if subject_id is None:
        reason = R_MACHINE_SELF if actor_kind == ACTOR_SERVICE else R_NO_GRANT
        return deny(reason, server_id=meta.id, tool_key=tool_key)

    if subject_type != "user":
        return deny(R_NO_GRANT, server_id=meta.id, tool_key=tool_key)

    authorized_servers, tool_limits = await _authorization_for(
        session, subject_id, policy_version
    )
    if meta.id not in authorized_servers:
        return deny(R_NO_GRANT, server_id=meta.id, tool_key=tool_key)
    limited = tool_limits.get(meta.id)
    if limited is not None and tool_name is not None and tool_name not in limited:
        return deny(R_NO_GRANT, server_id=meta.id, tool_key=tool_key)

    if actor_kind == ACTOR_SERVICE:
        if not meta.allow_machine_delegation:
            return deny(R_MACHINE_NOT_ALLOWED, server_id=meta.id, tool_key=tool_key)
        if actor_service_account_id is None:
            return deny(R_MACHINE_SELF, server_id=meta.id, tool_key=tool_key)
        if not await service_account_service.delegation_allows(
            session, actor_service_account_id, subject_id, meta.id, tool_name
        ):
            stale = await service_account_repo.find_any_delegation(
                session,
                actor_service_account_id,
                subject_id,
                server_id=meta.id,
                tool_name=tool_name,
            )
            if stale is None:
                reason = R_DELEGATION_MISSING
            elif stale.revoked_at is not None:
                reason = R_DELEGATION_REVOKED
            else:
                reason = R_DELEGATION_EXPIRED
            return deny(reason, server_id=meta.id, tool_key=tool_key)

    reason = R_PUBLIC_SERVER if meta.is_public else R_GRANTED
    return Decision(
        decision="allow",
        reason_code=reason,
        policy_version=policy_version,
        obligations={"requires_approval": False},
        decision_id=str(uuid.uuid4()),
        server_id=meta.id,
        tool_key=tool_key,
        tool_risk=tool_risk,
    )


async def authorize(
    session: AsyncSession,
    *,
    subject_type: str,
    subject_id: int | None,
    actor_kind: str,
    actor_service_account_id: int | None = None,
    server_name: str,
    tool_name: str | None = None,
    trace_id: str | None = None,
    log: bool = True,
) -> Decision:
    """决定一次调用是否放行，并落决策日志。"""
    started = time.perf_counter()
    policy_version = await mcp_authz_repo.current_policy_version(session)
    cache_key = (
        subject_type,
        subject_id,
        actor_kind,
        actor_service_account_id,
        server_name,
        tool_name,
        policy_version,
    )
    decision = _cache_get(cache_key)
    if decision is not None:
        decision = Decision(**{**decision.__dict__, "cached": True})
    else:
        meta = await _meta_for(session, server_name, policy_version)
        decision = await _decide(
            session,
            subject_type=subject_type,
            subject_id=subject_id,
            actor_kind=actor_kind,
            actor_service_account_id=actor_service_account_id,
            server_name=server_name,
            tool_name=tool_name,
            policy_version=policy_version,
            meta=meta,
        )
        _cache_put(cache_key, decision)
    decision.latency_ms = int((time.perf_counter() - started) * 1000)

    if log:
        await log_decision(
            session,
            subject_type=subject_type,
            subject_id=subject_id,
            actor_kind=actor_kind,
            actor_service_account_id=actor_service_account_id,
            server_name=server_name,
            tool_name=tool_name,
            tool_key=decision.tool_key,
            decision=decision,
            trace_id=trace_id,
        )
        await session.commit()
    return decision


async def log_decision(
    session: AsyncSession,
    *,
    subject_type: str,
    subject_id: int | None,
    actor_kind: str,
    actor_service_account_id: int | None,
    server_name: str,
    tool_name: str | None,
    tool_key: str | None,
    decision: Decision,
    trace_id: str | None,
) -> None:
    session.add(
        AuthzDecisionLog(
            subject_type=subject_type,
            subject_id=subject_id,
            actor_kind=actor_kind,
            actor_service_account_id=actor_service_account_id,
            server_name=server_name,
            tool_name=tool_name,
            tool_key=tool_key,
            decision=decision.decision,
            reason_code=decision.reason_code,
            policy_version=decision.policy_version,
            trace_id=trace_id,
            latency_ms=decision.latency_ms,
        )
    )
