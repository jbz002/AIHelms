"""MCP 审计视图 API（P2-F7）：按人 / 按 server / 按决策 / 按 trace。

只读接口，全部要求 `mcp:read`。返回体只有标识、判定与结果码——
不含票、不含工具入参、不含业务返回体（`02` §8.3）。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from core.deps import get_db, require_permission
from services import mcp_audit

router = APIRouter(prefix="/mcp/audit", tags=["MCP 审计"])

_HOURS = Query(
    None,
    ge=1,
    le=mcp_audit.WINDOW_MAX_HOURS,
    description="最近 N 小时；缺省 24，最大 90 天",
)


@router.get("/overview", summary="审计概览：决策/换票总量、拒绝率、P95、原因码")
async def get_overview(
    hours: int | None = _HOURS,
    session: AsyncSession = Depends(get_db),
    _: dict = Depends(require_permission("mcp:read")),
):
    return {"code": 200, "message": "ok", "data": await mcp_audit.overview(session, hours=hours)}


@router.get("/people", summary="按人：窗口内的决策与换票汇总")
async def get_people(
    hours: int | None = _HOURS,
    keyword: str = Query("", max_length=100, description="姓名 / AI Hub id / 本地 id"),
    limit: int = Query(100, ge=1, le=500),
    session: AsyncSession = Depends(get_db),
    _: dict = Depends(require_permission("mcp:read")),
):
    return {
        "code": 200,
        "message": "ok",
        "data": await mcp_audit.people_overview(
            session, hours=hours, keyword=keyword, limit=limit
        ),
    }


@router.get("/servers", summary="按 server：窗口内的决策与换票汇总")
async def get_servers(
    hours: int | None = _HOURS,
    session: AsyncSession = Depends(get_db),
    _: dict = Depends(require_permission("mcp:read")),
):
    return {
        "code": 200,
        "message": "ok",
        "data": await mcp_audit.servers_overview(session, hours=hours),
    }


@router.get("/decisions", summary="决策明细（分页）")
async def get_decisions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=mcp_audit.PAGE_SIZE_MAX),
    hours: int | None = _HOURS,
    user_id: int | None = Query(None, ge=1),
    server_name: str = Query("", max_length=128),
    tool_name: str = Query("", max_length=200),
    decision: str = Query("", pattern="^(|allow|deny)$"),
    reason_code: str = Query("", max_length=64),
    trace_id: str = Query("", max_length=64),
    session: AsyncSession = Depends(get_db),
    _: dict = Depends(require_permission("mcp:read")),
):
    return {
        "code": 200,
        "message": "ok",
        "data": await mcp_audit.list_decisions(
            session,
            page=page,
            page_size=page_size,
            hours=hours,
            user_id=user_id,
            server_name=server_name,
            tool_name=tool_name,
            decision=decision,
            reason_code=reason_code,
            trace_id=trace_id,
        ),
    }


@router.get("/credentials", summary="换票明细（分页）")
async def get_credentials(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=mcp_audit.PAGE_SIZE_MAX),
    hours: int | None = _HOURS,
    user_id: int | None = Query(None, ge=1),
    server_name: str = Query("", max_length=64),
    result: str = Query("", pattern="^(|allow|deny)$"),
    reason_code: str = Query("", max_length=64),
    trace_id: str = Query("", max_length=64),
    session: AsyncSession = Depends(get_db),
    _: dict = Depends(require_permission("mcp:read")),
):
    return {
        "code": 200,
        "message": "ok",
        "data": await mcp_audit.list_credentials(
            session,
            page=page,
            page_size=page_size,
            hours=hours,
            user_id=user_id,
            server_name=server_name,
            result=result,
            reason_code=reason_code,
            trace_id=trace_id,
        ),
    }


@router.get("/trace/{trace_id}", summary="按 trace id 串起决策与换票")
async def get_trace(
    trace_id: str,
    session: AsyncSession = Depends(get_db),
    _: dict = Depends(require_permission("mcp:read")),
):
    return {
        "code": 200,
        "message": "ok",
        "data": await mcp_audit.trace_detail(session, trace_id),
    }
