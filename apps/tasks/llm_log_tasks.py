"""LLM 调用日志同步与清理。

从 LiteLLM 的 `public.LiteLLM_SpendLogs` 表增量拉取调用记录，
关联反查（user / ai_key / deployment），算 internal_cost，
落表到 `aihelms.llm_call_logs`，按 request_id 去重。
"""

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from celery_app import celery_app
from core.config import settings
from core.database import get_worker_session_factory
from models.db import (
    AiKey,
    Credential,
    LlmCallLog,
    LlmCallSummary,
    Model,
    ModelDeployment,
    Provider,
    SyncState,
    User,
)
from services.model_service import ANTHROPIC_MODEL_SUFFIX

logger = logging.getLogger(__name__)

SPEND_LOG_BATCH_SIZE = 1000
SPEND_LOG_MAX_BATCHES_PER_RUN = 50
LOG_CLEANUP_BATCH_SIZE = 200
LOG_DELETE_BATCH_SIZE = 2000


def _run_async(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@celery_app.task(name="llm_log.sync")
def sync_llm_logs() -> None:
    _run_async(_sync())


@celery_app.task(name="llm_log.cleanup")
def cleanup_llm_logs() -> None:
    _run_async(_cleanup())


@celery_app.task(name="llm_log.recalc_cost")
def recalc_llm_cost(batch_size: int = 1000) -> dict[str, int]:
    return _run_async(_recalc_cost(batch_size))


@celery_app.task(name="llm_log.reconcile")
def reconcile_llm_logs() -> None:
    _run_async(_reconcile())


def _safe_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _parse_cache_tokens(metadata: dict) -> tuple[int, int]:
    usage_obj = metadata.get("usage_object") or {}
    if not isinstance(usage_obj, dict):
        return 0, 0

    details = usage_obj.get("prompt_tokens_details") or {}
    cache_read = 0
    if isinstance(details, dict):
        cache_read = _safe_int(details.get("cached_tokens"))
    if cache_read == 0:
        cache_read = _safe_int(usage_obj.get("cache_read_input_tokens"))
    cache_creation = _safe_int(usage_obj.get("cache_creation_input_tokens"))
    return cache_read, cache_creation


def _billable_prompt_tokens(
    prompt_tokens: int, cache_read: int, cache_creation: int
) -> int:
    return max(prompt_tokens - cache_read - cache_creation, 0)


def _parse_reasoning_tokens(metadata: dict) -> int:
    """解析推理 token（completion_tokens 的推理子集）。

    OpenAI o 系列 / DeepSeek-R1 / Qwen-QwQ 等推理模型在
    usage.completion_tokens_details.reasoning_tokens 返回推理 token；
    provider 对其按 output_cost_per_reasoning_token 单独计价。
    """
    usage_obj = metadata.get("usage_object") or {}
    if not isinstance(usage_obj, dict):
        return 0
    details = usage_obj.get("completion_tokens_details") or {}
    if isinstance(details, dict):
        return _safe_int(details.get("reasoning_tokens"))
    return 0


def _to_utc_naive(value: datetime) -> datetime:
    if value.tzinfo:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _as_utc_datetime(value: datetime | None) -> datetime | None:
    if value and not value.tzinfo:
        return value.replace(tzinfo=timezone.utc)
    return value


def _parse_json_object(raw: object) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw:
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _json_payload_or_none(raw: object) -> dict | list | None:
    return raw if isinstance(raw, (dict, list)) else None


def _messages_from_payload(
    messages_raw: object, proxy_request_raw: object
) -> dict | list | None:
    if isinstance(messages_raw, (dict, list)) and messages_raw:
        return messages_raw
    proxy_request = _parse_json_object(proxy_request_raw)
    proxy_messages = proxy_request.get("messages")
    if isinstance(proxy_messages, list) and proxy_messages:
        return proxy_messages
    # /v1/responses 的请求体用 input 承载对话内容，没有 messages
    proxy_input = proxy_request.get("input")
    if isinstance(proxy_input, list) and proxy_input:
        return proxy_input
    if isinstance(proxy_input, str) and proxy_input:
        return [{"role": "user", "content": proxy_input}]
    return None


def _content_text(content: object) -> str:
    """提取文本块，忽略工具调用、工具结果和图片。"""
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, str):
            if block.strip():
                parts.append(block.strip())
            continue
        if not isinstance(block, dict):
            continue
        if block.get("type") in {"tool_use", "tool_result", "image", "input_image"}:
            continue
        text = block.get("text")
        if isinstance(text, str) and text.strip():
            parts.append(text.strip())
    return "\n".join(parts)


def _iter_message_items(messages: object) -> list[dict]:
    if isinstance(messages, dict):
        for key in ("messages", "input"):
            value = messages.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return [messages]
    if isinstance(messages, list):
        return [item for item in messages if isinstance(item, dict)]
    return []


def _extract_user_messages(messages: object) -> list[str]:
    """提取用户原话（含过程中每轮说的话），保持顺序并去重。"""
    texts: list[str] = []
    seen: set[str] = set()
    for item in _iter_message_items(messages):
        if item.get("role") not in ("user", "human"):
            continue
        text = _content_text(item.get("content"))
        if text and text not in seen:
            seen.add(text)
            texts.append(text)
    return texts


def _extract_assistant_text(response: object) -> str | None:
    """从 OpenAI / Anthropic / Responses 响应格式中提取最终助手文本。"""
    if isinstance(response, str):
        text = response.strip()
        return text if text and text != "{}" else None
    if not isinstance(response, dict):
        return None
    choices = response.get("choices")
    if isinstance(choices, list):
        for choice in reversed(choices):
            if not isinstance(choice, dict):
                continue
            message = choice.get("message")
            if isinstance(message, dict):
                text = _content_text(message.get("content"))
                if text:
                    return text
            text = _content_text(choice.get("text"))
            if text:
                return text
    text = _content_text(response.get("content"))
    if text:
        return text
    output = response.get("output")
    if isinstance(output, list):
        for item in reversed(output):
            if isinstance(item, dict):
                text = _content_text(item.get("content"))
                if text:
                    return text
    for key in ("output_text", "text"):
        value = response.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _summary_values(
    first_row,
    last_row,
    session_id: str | None,
    user_messages: list[str],
    final_response: str | None,
    request_count: int,
) -> dict | None:
    if not user_messages and not final_response:
        return None
    return {
        "last_request_id": last_row[1],
        "session_id": session_id,
        "user_id": last_row[2],
        "ai_key_id": last_row[3],
        "model": last_row[4],
        "model_group": last_row[5],
        "provider": last_row[6],
        "started_at": first_row[7],
        "ended_at": last_row[8] or last_row[7],
        "request_count": request_count,
        "user_messages": user_messages,
        "final_response": final_response,
    }


async def _save_summary(session: AsyncSession, values: dict) -> None:
    await session.execute(
        insert(LlmCallSummary)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["last_request_id"])
    )
    await session.commit()


def _max_spend_cursor(rows) -> tuple[datetime, str] | None:
    """取本批最大的 (cursor_time, request_id) 复合游标。

    行按 (cursor_time, request_id) 升序返回，但仍显式取最大值，
    不依赖调用方保证顺序。
    """
    max_cursor = None
    for row in rows:
        cursor_time = _as_utc_datetime(row[11]) or _as_utc_datetime(row[10])
        request_id = row[0]
        if not cursor_time or not request_id:
            continue
        candidate = (cursor_time, request_id)
        if max_cursor is None or candidate > max_cursor:
            max_cursor = candidate
    return max_cursor


async def _ensure_spend_logs_cursor_index(session: AsyncSession) -> None:
    await session.execute(
        text(
            'CREATE INDEX IF NOT EXISTS "LiteLLM_SpendLogs_cursorTime_request_id_idx" '
            'ON public."LiteLLM_SpendLogs" '
            '(COALESCE("endTime", "startTime"), request_id)'
        )
    )


async def _spend_log_model_id_select(
    session: AsyncSession, table_alias: str = ""
) -> str:
    prefix = f"{table_alias}." if table_alias else ""
    if await _spend_logs_has_column(session, "model_id"):
        return f"{prefix}model_id AS spend_log_model_id"
    return "NULL AS spend_log_model_id"


async def _spend_log_model_group_select(
    session: AsyncSession, table_alias: str = ""
) -> str:
    prefix = f"{table_alias}." if table_alias else ""
    if await _spend_logs_has_column(session, "model_group"):
        return f"{prefix}model_group AS spend_log_model_group"
    return "NULL AS spend_log_model_group"


async def _spend_logs_has_column(session: AsyncSession, column_name: str) -> bool:
    result = await session.execute(
        text(
            "SELECT 1 "
            "FROM information_schema.columns "
            "WHERE table_schema = 'public' "
            "  AND table_name = 'LiteLLM_SpendLogs' "
            "  AND column_name = :column_name "
            "LIMIT 1"
        ),
        {"column_name": column_name},
    )
    return result.scalar_one_or_none() is not None


async def _sync() -> None:
    """从 LiteLLM SpendLogs 增量拉取 LLM 调用记录。"""
    try:
        async with get_worker_session_factory()() as session:
            await _ensure_spend_logs_cursor_index(session)
            await session.commit()

            now = datetime.now(timezone.utc)
            sync_state = await session.get(SyncState, "llm_logs")
            if sync_state is None:
                sync_state = SyncState(
                    key="llm_logs",
                    last_sync_at=now - timedelta(hours=1),
                )
                session.add(sync_state)
                await session.flush()

            spend_log_model_id_select = await _spend_log_model_id_select(session)
            spend_log_model_group_select = await _spend_log_model_group_select(session)
            cursor_condition = (
                'AND (COALESCE("endTime", "startTime"), request_id) '
                "> (:last_time, :last_request_id) "
                if sync_state.last_request_id
                else 'AND COALESCE("endTime", "startTime") > :last_time '
            )
            query = text(
                'SELECT request_id, api_key, "user", model, custom_llm_provider, '
                "call_type, spend, total_tokens, prompt_tokens, completion_tokens, "
                '"startTime", "endTime", "completionStartTime", '
                "session_id, status, metadata, mcp_namespaced_tool_name, "
                "messages, response, proxy_server_request, "
                f"{spend_log_model_id_select}, "
                f"{spend_log_model_group_select} "
                'FROM public."LiteLLM_SpendLogs" '
                "WHERE (mcp_namespaced_tool_name IS NULL "
                "       OR mcp_namespaced_tool_name = '') "
                "  AND COALESCE(call_type, '') NOT IN ("
                "       'list_mcp_tools', 'list_mcp_tool', "
                "       'mcp_list_tools', 'mcp_list_tool') "
                f"  {cursor_condition}"
                'ORDER BY COALESCE("endTime", "startTime") ASC, request_id ASC '
                "LIMIT :batch_size"
            )

            total_inserted = 0
            total_scanned = 0
            for _ in range(SPEND_LOG_MAX_BATCHES_PER_RUN):
                params = {
                    "last_time": _to_utc_naive(sync_state.last_sync_at),
                    "batch_size": SPEND_LOG_BATCH_SIZE,
                }
                if sync_state.last_request_id:
                    params["last_request_id"] = sync_state.last_request_id
                result = await session.execute(query, params)
                rows = result.fetchall()
                if not rows:
                    break

                previous_cursor = (
                    sync_state.last_sync_at,
                    sync_state.last_request_id or "",
                )
                next_cursor = _max_spend_cursor(rows)
                if next_cursor is None or next_cursor <= previous_cursor:
                    logger.error(
                        "llm log sync cursor did not advance, aborting run: "
                        "cursor=%s scanned=%d",
                        previous_cursor[0].isoformat(),
                        len(rows),
                    )
                    break

                total_inserted += await _upsert_spend_log_rows(session, rows)
                total_scanned += len(rows)
                sync_state.last_sync_at, sync_state.last_request_id = next_cursor
                await session.commit()

                if len(rows) < SPEND_LOG_BATCH_SIZE:
                    break

            if total_scanned:
                logger.info(
                    "synced %d llm call logs (scanned %d)",
                    total_inserted,
                    total_scanned,
                )
    except Exception:  # noqa: BLE001
        logger.error("failed to sync llm call logs", exc_info=True)


async def _reconcile() -> None:
    """对账兜底同步近 30 天漏掉的日志（实际受 LiteLLM SpendLogs 保留窗口限制）。"""
    try:
        async with get_worker_session_factory()() as session:
            await _ensure_spend_logs_cursor_index(session)
            await session.commit()

            start_time = datetime.now(timezone.utc) - timedelta(days=30)
            spend_log_model_id_select = await _spend_log_model_id_select(session, "s")
            spend_log_model_group_select = await _spend_log_model_group_select(
                session, "s"
            )
            result = await session.execute(
                text(
                    'SELECT s.request_id, s.api_key, s."user", s.model, '
                    "s.custom_llm_provider, s.call_type, s.spend, s.total_tokens, "
                    's.prompt_tokens, s.completion_tokens, s."startTime", '
                    's."endTime", s."completionStartTime", s.session_id, '
                    "s.status, s.metadata, s.mcp_namespaced_tool_name, "
                    "s.messages, s.response, s.proxy_server_request, "
                    f"{spend_log_model_id_select}, "
                    f"{spend_log_model_group_select} "
                    'FROM public."LiteLLM_SpendLogs" s '
                    'WHERE s."startTime" >= :start_time '
                    "  AND (s.mcp_namespaced_tool_name IS NULL "
                    "       OR s.mcp_namespaced_tool_name = '') "
                    "  AND COALESCE(s.call_type, '') NOT IN ("
                    "       'list_mcp_tools', 'list_mcp_tool', "
                    "       'mcp_list_tools', 'mcp_list_tool') "
                    "  AND NOT EXISTS ("
                    "       SELECT 1 FROM aihelms.llm_call_logs l "
                    "       WHERE l.request_id = s.request_id) "
                    'ORDER BY s."endTime" DESC, s.request_id DESC '
                    "LIMIT :batch_size"
                ),
                {
                    "start_time": _to_utc_naive(start_time),
                    "batch_size": SPEND_LOG_BATCH_SIZE,
                },
            )
            rows = result.fetchall()
            if not rows:
                return

            inserted = await _upsert_spend_log_rows(session, rows)
            await session.commit()
            logger.info("reconciled %d llm call logs (scanned %d)", inserted, len(rows))
    except Exception:  # noqa: BLE001
        logger.error("failed to reconcile llm call logs", exc_info=True)


async def _upsert_spend_log_rows(session: AsyncSession, rows) -> int:
    ai_key_cache: dict[str, AiKey | None] = {}
    user_cache: dict[str, User | None] = {}
    deployment_cache: dict[str, tuple[ModelDeployment, Model] | None] = {}
    provider_cache: dict[int, Provider | None] = {}
    inserted = 0

    for row in rows:
        request_id = row[0]
        if not request_id:
            continue

        api_key_token = row[1] or ""
        user_field = row[2] or ""
        model_name = row[3] or ""
        provider = row[4] or ""
        call_type = row[5] or ""
        total_tokens = int(row[7] or 0)
        prompt_tokens = int(row[8] or 0)
        completion_tokens = int(row[9] or 0)
        start = _as_utc_datetime(row[10])
        end = _as_utc_datetime(row[11])
        ttft_at = _as_utc_datetime(row[12])
        session_id = row[13] or ""
        status = row[14] or "success"
        metadata = _parse_json_object(row[15])
        messages_raw = row[17]
        response_raw = row[18]
        proxy_request_raw = row[19]
        spend_log_model_id = str(row[20]) if row[20] else ""
        model_group = row[21] or ""

        cache_read, cache_creation = _parse_cache_tokens(metadata)
        reasoning_tokens = _parse_reasoning_tokens(metadata)
        billable_prompt_tokens = _billable_prompt_tokens(
            prompt_tokens, cache_read, cache_creation
        )

        is_platform_call = api_key_token == "litellm_proxy_master_key"

        ai_key_id: int | None = None
        if api_key_token and api_key_token != "litellm_proxy_master_key":
            key_alias = metadata.get("user_api_key_alias") or ""
            cache_key = key_alias or api_key_token
            if cache_key not in ai_key_cache:
                if key_alias:
                    result = await session.execute(
                        select(AiKey).where(AiKey.litellm_key_alias == key_alias)
                    )
                else:
                    result = await session.execute(
                        select(AiKey).where(AiKey.litellm_key_id == api_key_token)
                    )
                ai_key_cache[cache_key] = result.scalar_one_or_none()
            ai_key = ai_key_cache[cache_key]
            if ai_key:
                ai_key_id = ai_key.id

        user_id: int | None = None
        user_api_key_user_id = ""
        if isinstance(metadata.get("user_api_key_user_id"), str):
            user_api_key_user_id = metadata["user_api_key_user_id"]
        user_lookup = user_api_key_user_id or user_field
        if user_lookup and user_lookup != "default_user_id":
            if user_lookup not in user_cache:
                result = await session.execute(
                    select(User).where(User.litellm_user_id == user_lookup)
                )
                user_cache[user_lookup] = result.scalar_one_or_none()
            user = user_cache[user_lookup]
            if user:
                user_id = user.id

        deployment_id: int | None = None
        provider_id: int | None = None
        provider_name: str | None = None
        internal_cost = Decimal("0")
        external_cost = Decimal("0")
        litellm_model_id = spend_log_model_id or metadata.get("model_id") or ""
        dep_cache_key = litellm_model_id or model_name
        if dep_cache_key and dep_cache_key not in deployment_cache:
            pair = None
            if litellm_model_id:
                result = await session.execute(
                    select(ModelDeployment, Model)
                    .join(Model, Model.id == ModelDeployment.model_id)
                    .where(ModelDeployment.litellm_model_id == litellm_model_id)
                    .limit(1)
                )
                pair = result.first()
            if not pair and model_name:
                lookup_name = model_name
                if lookup_name.endswith(ANTHROPIC_MODEL_SUFFIX):
                    lookup_name = lookup_name[: -len(ANTHROPIC_MODEL_SUFFIX)]
                result = await session.execute(
                    select(ModelDeployment, Model)
                    .join(Model, Model.id == ModelDeployment.model_id)
                    .where(Model.model_id == lookup_name)
                    .limit(1)
                )
                pair = result.first()
                if not pair and "/" in lookup_name:
                    bare = lookup_name.split("/", 1)[1]
                    result = await session.execute(
                        select(ModelDeployment, Model)
                        .join(Model, Model.id == ModelDeployment.model_id)
                        .where(Model.model_id == bare)
                        .limit(1)
                    )
                    pair = result.first()
            deployment_cache[dep_cache_key] = pair
        deployment_pair = deployment_cache.get(dep_cache_key)
        if deployment_pair:
            deployment, _ = deployment_pair
            deployment_id = deployment.id
            if deployment.credential_id:
                if deployment.credential_id not in provider_cache:
                    result = await session.execute(
                        select(Provider)
                        .join(Credential, Credential.provider_id == Provider.id)
                        .where(Credential.id == deployment.credential_id)
                    )
                    provider_cache[deployment.credential_id] = (
                        result.scalar_one_or_none()
                    )
                provider_row = provider_cache[deployment.credential_id]
                if provider_row:
                    provider_id = provider_row.id
                    provider_name = provider_row.name
            internal_cost = _calc_internal_cost(
                deployment,
                billable_prompt_tokens,
                completion_tokens,
                cache_read,
                cache_creation,
                reasoning_tokens,
            )
            external_cost = _calc_external_cost(
                deployment,
                billable_prompt_tokens,
                completion_tokens,
                cache_read,
                cache_creation,
                reasoning_tokens,
            )

        duration_ms = None
        if start and end:
            try:
                duration_ms = int((end - start).total_seconds() * 1000)
            except (TypeError, AttributeError):
                pass

        ttft_ms = None
        if start and ttft_at:
            try:
                ttft_ms = int((ttft_at - start).total_seconds() * 1000)
            except (TypeError, AttributeError):
                pass

        error_message = None
        error_info = metadata.get("error_information")
        if isinstance(error_info, dict):
            error_message = error_info.get("error_message") or json.dumps(
                error_info, ensure_ascii=False
            )
        elif isinstance(error_info, str):
            error_message = error_info

        statement = (
            insert(LlmCallLog)
            .values(
                request_id=request_id,
                user_id=user_id,
                ai_key_id=ai_key_id,
                deployment_id=deployment_id,
                model=model_name,
                model_group=model_group or None,
                provider=provider,
                provider_id=provider_id,
                provider_name=provider_name,
                call_type=call_type,
                status=status,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cache_read_tokens=cache_read,
                cache_creation_tokens=cache_creation,
                reasoning_tokens=reasoning_tokens,
                external_cost=external_cost,
                internal_cost=internal_cost,
                duration_ms=duration_ms,
                ttft_ms=ttft_ms,
                started_at=start,
                ended_at=end,
                session_id=session_id,
                error_message=error_message,
                messages=_messages_from_payload(messages_raw, proxy_request_raw),
                response=_json_payload_or_none(response_raw),
                metadata_=metadata,
                is_platform_call=is_platform_call,
            )
            .on_conflict_do_nothing(index_elements=["request_id"])
        )
        result = await session.execute(statement)
        inserted += result.rowcount or 0

    return inserted


def _calc_internal_cost(
    deployment: ModelDeployment,
    prompt_tokens: int,
    completion_tokens: int,
    cache_read: int,
    cache_creation: int,
    reasoning_tokens: int = 0,
) -> Decimal:
    """根据 deployment.model_info 中的内部定价算成本（单位 ¥/百万 token）。"""
    info = deployment.model_info or {}
    billing_type = deployment.billing_type or "token"

    if billing_type == "per_call":
        per_call = info.get("internal_cost_per_call")
        return Decimal(str(per_call)) if per_call else Decimal("0")

    # token 计费
    input_price = Decimal(str(info.get("internal_input_cost") or 0))
    output_price = Decimal(str(info.get("internal_output_cost") or 0))
    cache_read_price = Decimal(str(info.get("internal_cache_read_cost") or 0))
    cache_creation_price = Decimal(str(info.get("internal_cache_creation_cost") or 0))
    reasoning_price = Decimal(str(info.get("internal_output_reasoning_cost") or 0))

    # reasoning token 是 completion 子集，单独计价；剩余按 output 价
    reasoning = min(reasoning_tokens, completion_tokens)
    non_reasoning_output = completion_tokens - reasoning

    million = Decimal("1000000")
    cost = (
        input_price * prompt_tokens / million
        + output_price * non_reasoning_output / million
        + reasoning_price * reasoning / million
        + cache_read_price * cache_read / million
        + cache_creation_price * cache_creation / million
    )
    return cost.quantize(Decimal("0.000001"))


def _calc_external_cost(
    deployment: ModelDeployment,
    prompt_tokens: int,
    completion_tokens: int,
    cache_read: int,
    cache_creation: int,
    reasoning_tokens: int = 0,
) -> Decimal:
    """根据 deployment.model_info 中的外部定价算成本（单位 ¥/百万 token）。"""
    info = deployment.model_info or {}
    billing_type = deployment.billing_type or "token"

    if billing_type == "per_call":
        per_call = info.get("cost_per_call") or deployment.cost_per_call
        return Decimal(str(per_call)) if per_call else Decimal("0")

    # token 计费
    input_price = Decimal(str(info.get("input_cost") or 0))
    output_price = Decimal(str(info.get("output_cost") or 0))
    cache_read_price = Decimal(str(info.get("cache_read_cost") or 0))
    cache_creation_price = Decimal(str(info.get("cache_creation_cost") or 0))
    reasoning_price = Decimal(str(info.get("output_reasoning_cost") or 0))

    # reasoning token 是 completion 子集，单独计价；剩余按 output 价
    reasoning = min(reasoning_tokens, completion_tokens)
    non_reasoning_output = completion_tokens - reasoning

    million = Decimal("1000000")
    cost = (
        input_price * prompt_tokens / million
        + output_price * non_reasoning_output / million
        + reasoning_price * reasoning / million
        + cache_read_price * cache_read / million
        + cache_creation_price * cache_creation / million
    )
    return cost.quantize(Decimal("0.000001"))


async def _recalc_cost(batch_size: int) -> dict[str, int]:
    processed = 0
    updated = 0
    last_id = 0
    async with get_worker_session_factory()() as session:
        while True:
            result = await session.execute(
                select(LlmCallLog, ModelDeployment)
                .outerjoin(
                    ModelDeployment, ModelDeployment.id == LlmCallLog.deployment_id
                )
                .where(LlmCallLog.id > last_id)
                .order_by(LlmCallLog.id)
                .limit(batch_size)
            )
            rows = result.all()
            if not rows:
                break

            for log, deployment in rows:
                last_id = log.id
                cache_read, cache_creation = _parse_cache_tokens(log.metadata_ or {})
                reasoning_tokens = _parse_reasoning_tokens(log.metadata_ or {})
                billable_prompt_tokens = _billable_prompt_tokens(
                    log.prompt_tokens, cache_read, cache_creation
                )
                internal_cost = Decimal("0")
                external_cost = Decimal("0")
                if deployment:
                    internal_cost = _calc_internal_cost(
                        deployment,
                        billable_prompt_tokens,
                        log.completion_tokens,
                        cache_read,
                        cache_creation,
                        reasoning_tokens,
                    )
                    external_cost = _calc_external_cost(
                        deployment,
                        billable_prompt_tokens,
                        log.completion_tokens,
                        cache_read,
                        cache_creation,
                        reasoning_tokens,
                    )

                log.cache_read_tokens = cache_read
                log.cache_creation_tokens = cache_creation
                log.reasoning_tokens = reasoning_tokens
                log.internal_cost = internal_cost
                log.external_cost = external_cost
                processed += 1
                updated += 1

            await session.commit()
    logger.info("recalculated %d llm costs", updated)
    return {"processed": processed, "updated": updated}


_SESSION_LOGS_SQL = text(
    "SELECT id, request_id, user_id, ai_key_id, model, model_group, provider, "
    "started_at, ended_at, messages, response "
    "FROM aihelms.llm_call_logs "
    "WHERE session_id = :session_id AND started_at < :cutoff "
    "  AND (started_at, id) > (:cursor_started, :cursor_id) "
    "ORDER BY started_at ASC, id ASC LIMIT :batch_size"
)

_ORPHAN_LOGS_SQL = text(
    "SELECT id, request_id, user_id, ai_key_id, model, model_group, provider, "
    "started_at, ended_at, messages, response "
    "FROM aihelms.llm_call_logs "
    "WHERE session_id IS NULL AND started_at < :cutoff AND id > :last_id "
    "ORDER BY id ASC LIMIT :batch_size"
)


async def _summarize_session(
    session: AsyncSession, session_id: str, cutoff: datetime
) -> None:
    """按会话聚合超期日志：用户原话去重 + 最后一次模型输出。"""
    user_messages: list[str] = []
    seen: set[str] = set()
    final_response: str | None = None
    first_row = None
    last_row = None
    request_count = 0
    cursor_started = datetime(1970, 1, 1, tzinfo=timezone.utc)
    cursor_id = 0
    while True:
        result = await session.execute(
            _SESSION_LOGS_SQL,
            {
                "session_id": session_id,
                "cutoff": cutoff,
                "cursor_started": cursor_started,
                "cursor_id": cursor_id,
                "batch_size": LOG_CLEANUP_BATCH_SIZE,
            },
        )
        rows = result.fetchall()
        if not rows:
            break
        for row in rows:
            first_row = first_row or row
            last_row = row
            request_count += 1
            for user_text in _extract_user_messages(row[9]):
                if user_text not in seen:
                    seen.add(user_text)
                    user_messages.append(user_text)
            response_text = _extract_assistant_text(row[10])
            if response_text:
                final_response = response_text
            cursor_started, cursor_id = row[7], row[0]
        if len(rows) < LOG_CLEANUP_BATCH_SIZE:
            break

    if first_row is None or last_row is None:
        return
    values = _summary_values(
        first_row, last_row, session_id, user_messages, final_response, request_count
    )
    if values is not None:
        await _save_summary(session, values)


async def _summarize_orphan_logs(session: AsyncSession, cutoff: datetime) -> None:
    """没有 session_id 的调用逐条生成摘要。"""
    last_id = 0
    while True:
        result = await session.execute(
            _ORPHAN_LOGS_SQL,
            {
                "cutoff": cutoff,
                "last_id": last_id,
                "batch_size": LOG_CLEANUP_BATCH_SIZE,
            },
        )
        rows = result.fetchall()
        if not rows:
            break
        for row in rows:
            last_id = row[0]
            user_messages = _extract_user_messages(row[9])
            final_response = _extract_assistant_text(row[10])
            values = _summary_values(row, row, None, user_messages, final_response, 1)
            if values is not None:
                await _save_summary(session, values)
        if len(rows) < LOG_CLEANUP_BATCH_SIZE:
            break


async def _summarize_expired_logs(session: AsyncSession, cutoff: datetime) -> None:
    result = await session.execute(
        text(
            "SELECT DISTINCT session_id FROM aihelms.llm_call_logs "
            "WHERE session_id IS NOT NULL AND started_at < :cutoff"
        ),
        {"cutoff": cutoff},
    )
    for (session_id,) in result.fetchall():
        await _summarize_session(session, session_id, cutoff)
    await _summarize_orphan_logs(session, cutoff)


async def _delete_expired_logs(session: AsyncSession, cutoff: datetime) -> int:
    total = 0
    while True:
        result = await session.execute(
            text(
                "DELETE FROM aihelms.llm_call_logs WHERE id IN ("
                "  SELECT id FROM aihelms.llm_call_logs "
                "  WHERE started_at < :cutoff ORDER BY id LIMIT :batch_size"
                ")"
            ),
            {"cutoff": cutoff, "batch_size": LOG_DELETE_BATCH_SIZE},
        )
        deleted = result.rowcount or 0
        total += deleted
        await session.commit()
        if deleted < LOG_DELETE_BATCH_SIZE:
            break
    return total


async def _cleanup_litellm_spend_logs(session: AsyncSession) -> None:
    """清理 LiteLLM 侧冗余 SpendLogs，平台已同步故只留短期窗口。"""
    retention_days = settings.litellm_spend_log_retention_days
    if retention_days <= 0:
        return
    cutoff = _to_utc_naive(datetime.now(timezone.utc) - timedelta(days=retention_days))
    total = 0
    while True:
        result = await session.execute(
            text(
                'DELETE FROM public."LiteLLM_SpendLogs" WHERE request_id IN ('
                '  SELECT request_id FROM public."LiteLLM_SpendLogs" '
                '  WHERE COALESCE("endTime", "startTime") < :cutoff '
                '  ORDER BY COALESCE("endTime", "startTime") LIMIT :batch_size'
                ")"
            ),
            {"cutoff": cutoff, "batch_size": LOG_DELETE_BATCH_SIZE},
        )
        deleted = result.rowcount or 0
        total += deleted
        await session.commit()
        if deleted < LOG_DELETE_BATCH_SIZE:
            break
    if total:
        logger.info("cleaned %d LiteLLM spend logs before %s", total, cutoff)


async def _cleanup() -> None:
    """超期日志先提炼摘要再删除；LiteLLM 冗余 SpendLogs 只留短期窗口。"""
    try:
        async with get_worker_session_factory()() as session:
            await _cleanup_litellm_spend_logs(session)
            retention_days = settings.llm_log_retention_days
            if retention_days <= 0:
                logger.info("llm log retention disabled, skip cleanup")
                return
            cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
            await _summarize_expired_logs(session, cutoff)
            deleted = await _delete_expired_logs(session, cutoff)
        logger.info(
            "cleaned llm call logs before %s, deleted=%s",
            cutoff.isoformat(),
            deleted,
        )
    except Exception:  # noqa: BLE001
        logger.error("failed to cleanup llm call logs", exc_info=True)
