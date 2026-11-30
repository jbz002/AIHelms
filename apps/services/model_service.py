import hashlib
import logging
from datetime import date, datetime, timezone
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.time_utils import fmt_local_time
from exceptions import ConflictError, NotFoundError, ValidationError
from models.db import (
    Model,
    ModelAccessGroup,
    ModelDeployment,
    Provider,
    ProviderPrefixMap,
    RouterSettings,
)
from repositories import ai_key_repo, credential_repo, model_repo
from services import litellm_client, model_registry
from services.icon_url import resolve_provider_icon_url
from services.litellm_credential_payload import (
    build_litellm_credential_values_for_credential,
    impersonation_headers,
)

logger = logging.getLogger(__name__)


# --- Models ---


async def list_models(
    session: AsyncSession,
    page: int = 1,
    page_size: int = 50,
    category: str | None = None,
) -> dict:
    total = await model_repo.count_all(session, category, is_active=True)
    items = await model_repo.find_all(
        session, page, page_size, category, is_active=True
    )
    return {
        "items": [_serialize_model(m) for m in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


async def get_model_by_id(session: AsyncSession, model_id: int) -> dict:
    model = await model_repo.find_by_id(session, model_id)
    if not model:
        raise NotFoundError("model", model_id)
    data = _serialize_model(model)
    deployments = await model_repo.find_deployments_by_model(session, model_id)
    data["deployments"] = [_serialize_deployment(d) for d in deployments]
    return data


async def get_all_active_models(session: AsyncSession) -> list[dict]:
    models = await model_repo.find_all_active(session, published_only=True)
    model_ids = [m.model_id for m in models]
    anthropic_set = await model_repo.find_model_ids_with_anthropic_deployments(
        session, model_ids
    )
    openai_set = await model_repo.find_model_ids_with_openai_deployments(
        session, model_ids
    )
    return [
        {
            "id": m.id,
            "name": m.name,
            "model_id": m.model_id,
            "category": m.category,
            "mode": m.mode,
            "capabilities": m.capabilities,
            "description": m.description,
            "logo_provider_type": m.logo_provider_type,
            "icon_url": resolve_provider_icon_url(m.logo_provider_type),
            "is_active": m.is_active,
            "is_published": m.is_published,
            "requires_approval": m.requires_approval,
            "deprecation_date": (
                m.deprecation_date.isoformat() if m.deprecation_date else None
            ),
            "registry_rpm": m.registry_rpm,
            "registry_tpm": m.registry_tpm,
            "has_anthropic_deployment": m.model_id in anthropic_set,
            "has_openai_deployment": m.model_id in openai_set,
        }
        for m in models
    ]


async def get_model_ids_by_credential_ids(
    session: AsyncSession, credential_ids: list[int]
) -> list[str]:
    """Return model_id strings for models deployed with given credentials."""
    if not credential_ids:
        return []
    return await model_repo.find_model_ids_by_credential_ids(session, credential_ids)


async def create_model(
    session: AsyncSession,
    name: str,
    model_id: str = "",
    category: str = "chat",
    capabilities: list[str] | None = None,
    description: str = "",
    logo_provider_type: str | None = None,
    max_input_tokens: int | None = None,
    max_output_tokens: int | None = None,
    supports_vision: bool | None = None,
    supports_function_calling: bool | None = None,
    supports_reasoning: bool | None = None,
    supports_response_schema: bool | None = None,
    supports_parallel_function_calling: bool | None = None,
    supports_tool_choice: bool | None = None,
    litellm_provider: str | None = None,
    mode: str | None = None,
    deprecation_date: date | None = None,
    registry_rpm: int | None = None,
    registry_tpm: int | None = None,
) -> dict:
    effective_model_id = model_id.strip() or None
    if effective_model_id:
        existing = await model_repo.find_by_model_id(session, effective_model_id)
        if existing:
            raise ConflictError(f"模型 ID '{effective_model_id}' 已存在")

    effective_mode = _validate_mode_category(mode, category)
    model = Model(
        name=name,
        model_id=effective_model_id,
        category=category,
        mode=effective_mode,
        capabilities=capabilities or [],
        description=description,
        logo_provider_type=logo_provider_type or "",
        max_input_tokens=max_input_tokens,
        max_output_tokens=max_output_tokens,
        supports_vision=supports_vision or False,
        supports_function_calling=supports_function_calling or False,
        supports_reasoning=supports_reasoning or False,
        supports_response_schema=supports_response_schema or False,
        supports_parallel_function_calling=supports_parallel_function_calling or False,
        supports_tool_choice=supports_tool_choice or False,
        litellm_provider=litellm_provider or "",
        deprecation_date=deprecation_date,
        registry_rpm=registry_rpm,
        registry_tpm=registry_tpm,
    )
    model = await model_repo.create(session, model)
    await session.commit()
    await session.refresh(model)
    return _serialize_model(model)


async def update_model(
    session: AsyncSession,
    model_id: int,
    name: str | None = None,
    model_id_str: str | None = None,
    category: str | None = None,
    capabilities: list[str] | None = None,
    description: str | None = None,
    logo_provider_type: str | None = None,
    is_active: bool | None = None,
    max_input_tokens: int | None = None,
    max_output_tokens: int | None = None,
    supports_vision: bool | None = None,
    supports_function_calling: bool | None = None,
    supports_reasoning: bool | None = None,
    supports_response_schema: bool | None = None,
    supports_parallel_function_calling: bool | None = None,
    supports_tool_choice: bool | None = None,
    litellm_provider: str | None = None,
    mode: str | None = None,
    deprecation_date: date | None = None,
    registry_rpm: int | None = None,
    registry_tpm: int | None = None,
) -> dict:
    model = await model_repo.find_by_id(session, model_id)
    if not model:
        raise NotFoundError("model", model_id)

    old_model_id = model.model_id
    old_active = model.is_active
    renamed = False
    if model_id_str is not None and model_id_str != model.model_id:
        if model_id_str:
            existing = await model_repo.find_by_model_id(session, model_id_str)
            if existing and existing.id != model.id:
                raise ConflictError(f"模型 ID '{model_id_str}' 已被其他模型使用")
        model.model_id = model_id_str
        renamed = bool(old_model_id)
    if name is not None:
        model.name = name
    if category is not None:
        model.category = category
    if mode is not None:
        model.mode = _validate_mode_category(mode, model.category)
    if capabilities is not None:
        model.capabilities = capabilities
    if description is not None:
        model.description = description
    if logo_provider_type is not None:
        model.logo_provider_type = logo_provider_type
    if is_active is not None:
        model.is_active = is_active
    if max_input_tokens is not None:
        model.max_input_tokens = max_input_tokens
    if max_output_tokens is not None:
        model.max_output_tokens = max_output_tokens
    if supports_vision is not None:
        model.supports_vision = supports_vision
    if supports_function_calling is not None:
        model.supports_function_calling = supports_function_calling
    if supports_reasoning is not None:
        model.supports_reasoning = supports_reasoning
    if supports_response_schema is not None:
        model.supports_response_schema = supports_response_schema
    if supports_parallel_function_calling is not None:
        model.supports_parallel_function_calling = supports_parallel_function_calling
    if supports_tool_choice is not None:
        model.supports_tool_choice = supports_tool_choice
    if litellm_provider is not None:
        model.litellm_provider = litellm_provider
    if deprecation_date is not None:
        model.deprecation_date = deprecation_date
    if registry_rpm is not None:
        model.registry_rpm = registry_rpm
    if registry_tpm is not None:
        model.registry_tpm = registry_tpm

    if renamed:
        await _sync_model_rename(session, model, old_model_id)
    # is_active 变更须重新同步主 Key：禁用已发布的公开模型要从主 Key 移除，
    # 否则 model_id 残留导致「可用资源」计数偏多。仅对自动授权类（已发布且免审批）
    # 模型触发，避免误清未发布/需审批模型在 Key 上的手动授权。
    if (
        is_active is not None
        and is_active != old_active
        and model.is_published
        and not model.requires_approval
    ):
        await _sync_published_model_to_main_keys(session, model)

    await session.commit()
    await session.refresh(model)
    return _serialize_model(model)


async def _sync_model_rename(
    session: AsyncSession, model: Model, old_model_id: str
) -> None:
    """模型 model_id 改名后，级联同步 LiteLLM 部署 model_name 与引用旧名的 Key 授权。"""
    deployments = await model_repo.find_deployments_by_model(session, model.id)
    for deployment in deployments:
        if not deployment.litellm_model_id:
            continue
        credential = deployment.credential
        routable = _deployment_routable(deployment, credential)
        sync_params = await _build_litellm_params_for_sync(
            deployment.litellm_params or {}, model, credential, session
        )
        deployment.litellm_params = sync_params
        sync_params = _convert_cost_for_litellm(sync_params)
        try:
            await litellm_client.update_model(
                litellm_model_id=deployment.litellm_model_id,
                model_name=_get_litellm_model_name(
                    model, credential, routable=routable
                ),
                litellm_params=sync_params,
                model_info=_build_sync_model_info(deployment, model, active=routable),
            )
        except litellm_client.LiteLLMError:
            logger.warning(
                "model rename: litellm model sync failed for deployment %s",
                deployment.id,
            )

    await _sync_keys_after_model_rename(session, old_model_id, model.model_id)


async def _sync_keys_after_model_rename(
    session: AsyncSession, old_model_id: str, new_model_id: str
) -> None:
    """把引用旧 model_id 的 Key 的 models 与 model_budgets 键改为新名并推 LiteLLM。"""
    from sqlalchemy.orm.attributes import flag_modified

    from services import ai_key_service

    keys = await ai_key_repo.find_keys_referencing_model(session, old_model_id)
    for key in keys:
        models_changed = False
        if key.models and old_model_id in key.models:
            key.models = [new_model_id if m == old_model_id else m for m in key.models]
            flag_modified(key, "models")
            models_changed = True

        budgets_changed = False
        if key.model_budgets and old_model_id in key.model_budgets:
            budgets = dict(key.model_budgets)
            budgets[new_model_id] = budgets.pop(old_model_id)
            key.model_budgets = budgets
            flag_modified(key, "model_budgets")
            budgets_changed = True

        if models_changed or budgets_changed:
            await ai_key_service._sync_key_to_litellm(
                key,
                models_changed=models_changed,
                mcps_changed=False,
                budget_changed=False,
                model_budgets_changed=budgets_changed,
                rate_limits_changed=key.rate_limit_mode
                == ai_key_service.RATE_LIMIT_MODE_PER_MODEL,
                session=session,
            )
    await session.flush()


async def _remove_model_from_all_keys(session: AsyncSession, model_id: str) -> None:
    """删除模型时，从所有引用该模型的 Key（含场景 Key）的 models 与 model_budgets 中移除并推 LiteLLM。"""
    from sqlalchemy.orm.attributes import flag_modified

    from services import ai_key_service

    keys = await ai_key_repo.find_keys_referencing_model(session, model_id)
    logger.info(
        "delete_model cleanup: model_id=%s referenced by %d keys", model_id, len(keys)
    )
    for key in keys:
        models_changed = False
        if key.models and model_id in key.models:
            logger.info(
                "delete_model cleanup: key=%s models_before=%s", key.id, key.models
            )
            key.models = [m for m in key.models if m != model_id]
            flag_modified(key, "models")
            models_changed = True
            logger.info(
                "delete_model cleanup: key=%s models_after=%s", key.id, key.models
            )

        budgets_changed = False
        if key.model_budgets and model_id in key.model_budgets:
            budgets = dict(key.model_budgets)
            budgets.pop(model_id, None)
            key.model_budgets = budgets
            flag_modified(key, "model_budgets")
            budgets_changed = True

        if models_changed or budgets_changed:
            try:
                await ai_key_service._sync_key_to_litellm(
                    key,
                    models_changed=models_changed,
                    mcps_changed=False,
                    budget_changed=False,
                    model_budgets_changed=budgets_changed,
                    rate_limits_changed=key.rate_limit_mode
                    == ai_key_service.RATE_LIMIT_MODE_PER_MODEL,
                    session=session,
                )
            except litellm_client.LiteLLMError:
                logger.warning("remove model sync to litellm failed for key %s", key.id)
    await session.flush()


async def _remove_model_from_access_groups(
    session: AsyncSession, model_id: str
) -> None:
    """删除模型时，从所有引用该模型的访问组 model_ids 中移除。"""
    from sqlalchemy.orm.attributes import flag_modified

    groups = await model_repo.find_access_groups_referencing_model(session, model_id)
    for g in groups:
        if g.model_ids and model_id in g.model_ids:
            g.model_ids = [m for m in g.model_ids if m != model_id]
            flag_modified(g, "model_ids")
    if groups:
        await session.flush()


async def delete_model(session: AsyncSession, model_id: int) -> None:
    model = await model_repo.find_by_id(session, model_id)
    if not model:
        raise NotFoundError("model", model_id)

    # 在级联删除前，先在 LiteLLM 侧物理删除所有部署
    deployments = await model_repo.find_deployments_by_model(session, model_id)
    for d in deployments:
        if d.litellm_model_id:
            try:
                await litellm_client.delete_model(d.litellm_model_id)
            except litellm_client.LiteLLMError as e:
                if "404" in str(e):
                    logger.warning(
                        "litellm model already gone during delete_model, deployment %s: %s",
                        d.id,
                        e,
                    )
                else:
                    logger.error(
                        "litellm delete model failed for deployment %s: %s", d.id, e
                    )
                    raise ConflictError("LiteLLM 侧删除失败，请稍后重试")

    # 从所有 Key（含场景 Key）与访问组中移除该模型
    if model.model_id:
        await _remove_model_from_all_keys(session, model.model_id)
        await _remove_model_from_access_groups(session, model.model_id)

    # 硬删除 — 用 Core-level DELETE 绕过 ORM 关系处理，
    # 避免 selectin 加载的 deployments 被 SQLAlchemy 尝试 SET NULL FK
    from sqlalchemy import delete as sa_delete

    mid = model.model_id
    session.expunge(model)
    await session.execute(sa_delete(Model).where(Model.id == model_id))
    await session.commit()

    # 观测:commit 后重查 DB 真值,捕获"UPDATE 写旧值"偶发现场
    if mid:
        leaked_keys = await ai_key_repo.find_keys_referencing_model(session, mid)
        leaked_groups = await model_repo.find_access_groups_referencing_model(
            session, mid
        )
        if leaked_keys or leaked_groups:
            logger.warning(
                "delete_model cleanup LEAK: model_id=%s still in %d keys / %d access_groups after commit: keys=%s groups=%s",
                mid,
                len(leaked_keys),
                len(leaked_groups),
                [(k.id, k.models) for k in leaked_keys],
                [(g.id, g.group_name) for g in leaked_groups],
            )
        else:
            logger.info(
                "delete_model cleanup verified: model_id=%s removed from all keys and access_groups",
                mid,
            )

    # best-effort: 反向对账清理 LiteLLM 侧该模型的历史孤儿残留
    try:
        await reconcile_litellm_deployments(session)
    except Exception:
        logger.error("post-delete litellm reconcile failed", exc_info=True)

    await _safe_sync_router_fallbacks(session)


async def reconcile_litellm_deployments(session: AsyncSession) -> dict:
    """反向对账清理 LiteLLM 孤儿 deployment。

    拉 LiteLLM 全量 deployment(L)与 aihelms 追踪的 litellm_model_id 集合(A),
    差集 L−A 即 aihelms 不再追踪的孤儿,逐个删除。best-effort,失败只记录不抛出。
    """
    litellm_models = await litellm_client.list_models()
    tracked = await model_repo.find_all_litellm_model_ids(session)
    litellm_ids = {
        (m.get("model_info") or {}).get("id")
        for m in litellm_models
        if (m.get("model_info") or {}).get("id")
    }
    orphans = litellm_ids - tracked

    deleted = 0
    failed = 0
    for oid in orphans:
        try:
            await litellm_client.delete_model(oid)
            deleted += 1
        except litellm_client.LiteLLMError as e:
            if "404" in str(e):
                logger.warning("orphan litellm model already gone: %s", oid)
                deleted += 1
            else:
                logger.error("failed to delete orphan litellm model %s: %s", oid, e)
                failed += 1
    logger.info(
        "litellm deployment reconcile done: checked=%d tracked=%d orphan=%d deleted=%d failed=%d",
        len(litellm_ids),
        len(tracked),
        len(orphans),
        deleted,
        failed,
    )
    return {
        "checked": len(litellm_ids),
        "tracked": len(tracked),
        "orphan": len(orphans),
        "deleted": deleted,
        "failed": failed,
    }


# --- Deployment helpers ---


def _merge_external_cost_to_model_info(model_info: dict, litellm_params: dict) -> dict:
    """把 litellm_params 中的外部定价复制到 model_info，供平台成本计算使用。"""
    result = dict(model_info)
    cost_fields = {
        "input_cost_per_token": "input_cost",
        "output_cost_per_token": "output_cost",
        "cache_read_input_token_cost": "cache_read_cost",
        "cache_creation_input_token_cost": "cache_creation_cost",
        "output_cost_per_image": "output_cost_per_image",
        "output_cost_per_reasoning_token": "output_reasoning_cost",
    }
    for param_key, info_key in cost_fields.items():
        if param_key in litellm_params:
            result[info_key] = litellm_params[param_key]
        elif info_key in result and param_key not in litellm_params:
            del result[info_key]
    return result


def _convert_cost_for_litellm(litellm_params: dict) -> dict:
    """将 litellm_params 中的定价从 ¥/百万token 转换为 USD/token（LiteLLM 原生单位）。"""
    result = dict(litellm_params)
    rate = settings.usd_to_cny_rate
    million = 1_000_000
    cost_keys = [
        "input_cost_per_token",
        "output_cost_per_token",
        "cache_read_input_token_cost",
        "cache_creation_input_token_cost",
        "output_cost_per_reasoning_token",
    ]
    for key in cost_keys:
        if key in result and result[key]:
            result[key] = float(result[key]) / rate / million
    return result


# --- Deployments ---


async def create_deployment(
    session: AsyncSession,
    model_id: int,
    litellm_params: dict,
    credential_id: int | None = None,
    deploy_name: str = "",
    billing_type: str = "token",
    cost_per_call: float | None = None,
    monthly_call_quota: int | None = None,
    model_info: dict | None = None,
    model_id_str: str | None = None,
) -> dict:
    model = await model_repo.find_by_id(session, model_id)
    if not model:
        raise NotFoundError("model", model_id)

    # 设置或更新模型的 model_id
    if model_id_str:
        if model.model_id != model_id_str:
            existing = await model_repo.find_by_model_id(session, model_id_str)
            if existing and existing.id != model.id:
                raise ConflictError(f"模型 ID '{model_id_str}' 已被其他模型使用")
            model.model_id = model_id_str

    if not model.model_id:
        raise ConflictError("请先设置模型 ID（在部署表单中填写）")

    credential = None
    if credential_id:
        credential = await credential_repo.find_by_id(session, credential_id)
        if not credential:
            raise NotFoundError("credential", credential_id)

    deployment = ModelDeployment(
        model_id=model_id,
        credential_id=credential_id,
        litellm_params=litellm_params,
        model_info=_merge_external_cost_to_model_info(model_info or {}, litellm_params),
        deploy_name=deploy_name,
        billing_type=billing_type,
        cost_per_call=cost_per_call,
        monthly_call_quota=monthly_call_quota,
    )
    deployment = await model_repo.create_deployment(session, deployment)

    # Sync to LiteLLM
    await _sync_deployment_to_litellm(deployment, model, credential, session)
    await _sync_model_key_access_after_deployment(session, model, credential)
    await _safe_sync_router_fallbacks(session)

    await session.commit()
    await session.refresh(deployment)
    return _serialize_deployment(deployment)


async def update_deployment(
    session: AsyncSession,
    deployment_id: int,
    litellm_params: dict | None = None,
    credential_id: int | None = None,
    deploy_name: str | None = None,
    billing_type: str | None = None,
    cost_per_call: float | None = None,
    monthly_call_quota: int | None = None,
    model_info: dict | None = None,
    is_active: bool | None = None,
    model_id_str: str | None = None,
) -> dict:
    deployment = await model_repo.find_deployment_by_id(session, deployment_id)
    if not deployment:
        raise NotFoundError("deployment", deployment_id)

    # 更新模型的 model_id
    renamed_from: str | None = None
    if model_id_str:
        model = await model_repo.find_by_id(session, deployment.model_id)
        if model and model.model_id != model_id_str:
            existing = await model_repo.find_by_model_id(session, model_id_str)
            if existing and existing.id != model.id:
                raise ConflictError(f"模型 ID '{model_id_str}' 已被其他模型使用")
            if model.model_id:
                renamed_from = model.model_id
            model.model_id = model_id_str

    # 首次同步到 LiteLLM 等价于新建部署，需按发布规则建立授权；
    # 编辑既有部署（价格、计费、启停、凭证等）不得改动已发出的用户 Key。
    first_litellm_sync = not deployment.litellm_model_id

    if litellm_params is not None:
        deployment.litellm_params = litellm_params
    if credential_id is not None:
        deployment.credential_id = credential_id
    if deploy_name is not None:
        deployment.deploy_name = deploy_name
    if billing_type is not None:
        deployment.billing_type = billing_type
    if cost_per_call is not None:
        deployment.cost_per_call = cost_per_call
    if monthly_call_quota is not None:
        deployment.monthly_call_quota = monthly_call_quota
    if model_info is not None:
        deployment.model_info = _merge_external_cost_to_model_info(
            model_info, deployment.litellm_params
        )
    elif litellm_params is not None:
        deployment.model_info = _merge_external_cost_to_model_info(
            deployment.model_info or {}, litellm_params
        )
    if is_active is not None:
        deployment.is_active = is_active

    # Re-sync to LiteLLM
    model = await model_repo.find_by_id(session, deployment.model_id)
    credential = None
    if deployment.credential_id:
        credential = await credential_repo.find_by_id(session, deployment.credential_id)

    synced_to_litellm = False
    if model and deployment.litellm_model_id:
        if credential:
            await _ensure_litellm_credential_synced(session, credential)
        sync_params = await _build_litellm_params_for_sync(
            deployment.litellm_params or {}, model, credential, session
        )
        deployment.litellm_params = sync_params
        sync_params = _convert_cost_for_litellm(sync_params)
        routable = _deployment_routable(deployment, credential)
        sync_params = _convert_modal_cost_for_litellm(
            sync_params, _resolve_litellm_mode(model), deployment.cost_per_call
        )
        sync_model_info = _build_sync_model_info(deployment, model, active=routable)
        litellm_model_name = _get_litellm_model_name(
            model, credential, routable=routable
        )
        await litellm_client.update_model(
            litellm_model_id=deployment.litellm_model_id,
            model_name=litellm_model_name,
            litellm_params=sync_params,
            model_info=sync_model_info,
        )
        synced_to_litellm = True
    elif model and not deployment.litellm_model_id and deployment.is_active:
        await _sync_deployment_to_litellm(deployment, model, credential, session)
        synced_to_litellm = True

    if synced_to_litellm and model and first_litellm_sync:
        await _sync_model_key_access_after_deployment(session, model, credential)
    if synced_to_litellm:
        await _safe_sync_router_fallbacks(session)

    if renamed_from and model:
        await _sync_keys_after_model_rename(session, renamed_from, model.model_id)

    await session.commit()
    await session.refresh(deployment)
    return _serialize_deployment(deployment)


async def delete_deployment(session: AsyncSession, deployment_id: int) -> None:
    deployment = await model_repo.find_deployment_by_id(session, deployment_id)
    if not deployment:
        raise NotFoundError("deployment", deployment_id)

    if deployment.litellm_model_id:
        try:
            await litellm_client.delete_model(deployment.litellm_model_id)
        except litellm_client.LiteLLMError as e:
            if "404" in str(e):
                logger.warning(
                    "litellm model already gone during delete_deployment %s: %s",
                    deployment_id,
                    e,
                )
            else:
                logger.error(
                    "litellm delete model failed for deployment %s: %s",
                    deployment_id,
                    e,
                )
                raise ConflictError("LiteLLM 侧删除失败，请稍后重试")

    await session.delete(deployment)
    await _safe_sync_router_fallbacks(session)
    await session.commit()


# --- Deployment Health ---

_HEALTH_ERROR_MAX_LEN = 500


def _health_error_text(raw: object) -> str:
    text = raw.strip() if isinstance(raw, str) else ""
    text = text.split("\nstack trace", 1)[0].strip()
    return (text or "上游健康检测失败")[:_HEALTH_ERROR_MAX_LEN]


def _health_group_names(model: Model, deployments: list[ModelDeployment]) -> list[str]:
    group_names: list[str] = []
    for deployment in deployments:
        if not _deployment_routable(deployment, deployment.credential):
            continue
        group_name = _get_litellm_model_name(model, deployment.credential)
        if group_name not in group_names:
            group_names.append(group_name)
    return group_names


async def _collect_group_health(
    group_names: list[str],
) -> tuple[dict[str, dict], list[dict]]:
    health_by_litellm_id: dict[str, dict] = {}
    groups: list[dict] = []
    for group_name in group_names:
        detail = await litellm_client.check_health(group_name)
        healthy = detail.get("healthy_endpoints") or []
        unhealthy = detail.get("unhealthy_endpoints") or []
        for endpoint in healthy:
            if endpoint.get("model_id"):
                health_by_litellm_id[endpoint["model_id"]] = {
                    "healthy": True,
                    "error": None,
                }
        for endpoint in unhealthy:
            if endpoint.get("model_id"):
                health_by_litellm_id[endpoint["model_id"]] = {
                    "healthy": False,
                    "error": _health_error_text(endpoint.get("error")),
                }
        groups.append(
            {
                "group_name": group_name,
                "healthy": len([e for e in healthy if e.get("model_id")]),
                "unhealthy": len([e for e in unhealthy if e.get("model_id")]),
            }
        )
    return health_by_litellm_id, groups


def _serialize_deployment_health(
    deployment: ModelDeployment, health_by_litellm_id: dict[str, dict]
) -> dict:
    health = health_by_litellm_id.get(deployment.litellm_model_id or "")
    return {
        "deployment_id": deployment.id,
        "litellm_model_id": deployment.litellm_model_id,
        "credential_id": deployment.credential_id,
        "credential_name": (
            deployment.credential.credential_name if deployment.credential else None
        ),
        "deploy_name": deployment.deploy_name,
        "is_active": deployment.is_active,
        "synced": bool(deployment.litellm_model_id),
        "healthy": health["healthy"] if health else None,
        "error": health["error"] if health else None,
    }


async def check_deployments_health(session: AsyncSession, model_id: int) -> dict:
    """Actively probe each dialect group and map results back to platform deployments."""
    model = await model_repo.find_by_id(session, model_id)
    if not model:
        raise NotFoundError("model", model_id)
    deployments = await model_repo.find_deployments_by_model(session, model_id)
    group_names = _health_group_names(model, deployments)
    health_by_litellm_id, groups = await _collect_group_health(group_names)
    return {
        "model_id": model.model_id,
        "checked_at": fmt_local_time(datetime.now(timezone.utc)),
        "groups": groups,
        "deployments": [
            _serialize_deployment_health(deployment, health_by_litellm_id)
            for deployment in deployments
        ],
    }


# --- Access Groups ---


async def list_access_groups(session: AsyncSession) -> list[dict]:
    groups = await model_repo.find_all_access_groups(session)
    return [_serialize_access_group(g) for g in groups]


async def create_access_group(
    session: AsyncSession,
    group_name: str,
    description: str = "",
    model_ids: list[str] | None = None,
) -> dict:
    existing = await model_repo.find_access_group_by_name(session, group_name)
    if existing:
        raise ConflictError(f"访问组 '{group_name}' 已存在")

    group = ModelAccessGroup(
        group_name=group_name,
        description=description,
        model_ids=model_ids or [],
    )
    group = await model_repo.create_access_group(session, group)
    await session.commit()
    await session.refresh(group)
    return _serialize_access_group(group)


async def update_access_group(
    session: AsyncSession,
    group_id: int,
    group_name: str | None = None,
    description: str | None = None,
    model_ids: list[str] | None = None,
    is_active: bool | None = None,
) -> dict:
    group = await model_repo.find_access_group_by_id(session, group_id)
    if not group:
        raise NotFoundError("access_group", group_id)

    if group_name is not None:
        group.group_name = group_name
    if description is not None:
        group.description = description
    if model_ids is not None:
        group.model_ids = model_ids
    if is_active is not None:
        group.is_active = is_active

    await session.commit()
    await session.refresh(group)
    return _serialize_access_group(group)


async def delete_access_group(session: AsyncSession, group_id: int) -> None:
    group = await model_repo.find_access_group_by_id(session, group_id)
    if not group:
        raise NotFoundError("access_group", group_id)
    await session.delete(group)
    await session.commit()


# --- Router Settings ---


async def get_router_settings(session: AsyncSession) -> dict:
    settings = await model_repo.get_router_settings(session)
    if not settings:
        return {
            "routing_strategy": "simple-shuffle",
            "fallbacks": [],
            "allowed_fails": 3,
            "cooldown_time": 60,
            "num_retries": 2,
            "timeout": 600,
            "stream_timeout": 1800,
            "config": {},
        }
    return _serialize_router_settings(settings)


async def update_router_settings(
    session: AsyncSession,
    routing_strategy: str | None = None,
    fallbacks: list | None = None,
    allowed_fails: int | None = None,
    cooldown_time: int | None = None,
    num_retries: int | None = None,
    timeout: int | None = None,
    stream_timeout: int | None = None,
    config: dict | None = None,
) -> dict:
    settings = await model_repo.get_router_settings(session)
    if not settings:
        settings = RouterSettings()

    if routing_strategy is not None:
        settings.routing_strategy = routing_strategy
    if fallbacks is not None:
        settings.fallbacks = fallbacks
    if allowed_fails is not None:
        settings.allowed_fails = allowed_fails
    if cooldown_time is not None:
        settings.cooldown_time = cooldown_time
    if num_retries is not None:
        settings.num_retries = num_retries
    if timeout is not None:
        settings.timeout = timeout
    if stream_timeout is not None:
        settings.stream_timeout = stream_timeout
    if config is not None:
        settings.config = config

    settings = await model_repo.upsert_router_settings(session, settings)

    desired_fallbacks = await _compute_desired_fallbacks(session, settings)
    router_payload = _build_router_settings_payload(settings, desired_fallbacks)

    # 顺序很重要：/fallback 会热更新 LiteLLM 内存并写库；/config/update 只写配置库。
    # 若先写配置库，再读 /router/settings 做 diff 会拿到“已写入”的假象而跳过热更新。
    await _push_router_fallbacks(desired_fallbacks, strict=True, force_desired=True)
    await litellm_client.update_router_config(router_payload)

    await session.commit()
    await session.refresh(settings)
    return _serialize_router_settings(settings)


_AUTO_DIALECT_FALLBACK_KEY = "auto_dialect_fallback"
_FALLBACK_TYPES = ("general", "context_window")


def _normalize_fallback_map(entries: object) -> dict[str, list[str]]:
    """Normalize ``[{"source": ["target", ...]}, ...]`` into a deduped map."""
    result: dict[str, list[str]] = {}
    if not isinstance(entries, list):
        return result
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        for source, targets in entry.items():
            if (
                not isinstance(source, str)
                or not source
                or not isinstance(targets, list)
            ):
                continue
            bucket = result.setdefault(source, [])
            for target in targets:
                if (
                    isinstance(target, str)
                    and target
                    and target != source
                    and target not in bucket
                ):
                    bucket.append(target)
    return {source: targets for source, targets in result.items() if targets}


def _append_fallback(desired: dict[str, list[str]], source: str, target: str) -> None:
    if source == target:
        return
    bucket = desired.setdefault(source, [])
    if target not in bucket:
        bucket.append(target)


def _auto_dialect_fallback_enabled(settings: RouterSettings) -> bool:
    value = (settings.config or {}).get(_AUTO_DIALECT_FALLBACK_KEY, True)
    if isinstance(value, str):
        return value.strip().lower() not in {"", "0", "false", "off", "no"}
    return bool(value)


async def _compute_desired_fallbacks(
    session: AsyncSession, settings: RouterSettings
) -> dict[str, dict[str, list[str]]]:
    """Merge admin fallbacks with auto dialect rescue (X <-> X(Anthropic)).

    Manual entries only drive the general chain; auto entries drive both general and
    context-window chains so a switch between dialects can also rescue oversized
    contexts when the other provider accepts a larger window.
    """
    desired: dict[str, dict[str, list[str]]] = {
        "general": _normalize_fallback_map(settings.fallbacks),
        "context_window": {},
    }
    if not _auto_dialect_fallback_enabled(settings):
        return desired

    models = await model_repo.find_all_active(session)
    model_ids = [m.model_id for m in models if m.model_id]
    if not model_ids:
        return desired
    anthropic_ids = await model_repo.find_model_ids_with_anthropic_deployments(
        session, model_ids
    )
    openai_ids = await model_repo.find_model_ids_with_openai_deployments(
        session, model_ids
    )
    for mid in model_ids:
        if mid not in anthropic_ids or mid not in openai_ids:
            continue
        dialect_group = f"{mid}{ANTHROPIC_MODEL_SUFFIX}"
        for chain in (desired["general"], desired["context_window"]):
            _append_fallback(chain, mid, dialect_group)
            _append_fallback(chain, dialect_group, mid)
    return desired


def _build_router_settings_payload(
    settings: RouterSettings, desired_fallbacks: dict[str, dict[str, list[str]]]
) -> dict:
    payload: dict = {}
    for extra_key, extra_value in (settings.config or {}).items():
        if extra_key != _AUTO_DIALECT_FALLBACK_KEY:
            payload[extra_key] = extra_value
    payload.update(
        {
            "routing_strategy": settings.routing_strategy,
            "allowed_fails": settings.allowed_fails,
            "cooldown_time": settings.cooldown_time,
            "num_retries": settings.num_retries,
            "timeout": settings.timeout,
            "stream_timeout": settings.stream_timeout,
            "fallbacks": [
                {source: targets}
                for source, targets in desired_fallbacks["general"].items()
            ],
            "context_window_fallbacks": [
                {source: targets}
                for source, targets in desired_fallbacks["context_window"].items()
            ],
        }
    )
    return payload


async def _push_router_fallbacks(
    desired_by_type: dict[str, dict[str, list[str]]],
    *,
    strict: bool,
    force_desired: bool = False,
) -> None:
    for fallback_type in _FALLBACK_TYPES:
        desired = desired_by_type.get(fallback_type) or {}
        try:
            current = await litellm_client.get_fallbacks(fallback_type)
        except litellm_client.LiteLLMError:
            if strict:
                raise
            logger.error(
                "read LiteLLM fallbacks failed: type=%s", fallback_type, exc_info=True
            )
            continue

        for source, targets in desired.items():
            if not force_desired and current.get(source) == targets:
                continue
            try:
                await litellm_client.create_fallback(source, targets, fallback_type)
            except litellm_client.LiteLLMError as e:
                if strict:
                    raise ValidationError(
                        f"Fallback 配置无效：{source} → {', '.join(targets)}（{e}）"
                    ) from e
                logger.error(
                    "create LiteLLM fallback failed: %s -> %s (%s): %s",
                    source,
                    targets,
                    fallback_type,
                    e,
                )

        for source in set(current) - set(desired):
            try:
                await litellm_client.delete_fallback(source, fallback_type)
            except litellm_client.LiteLLMError as e:
                if "404" in str(e):
                    continue
                if strict:
                    raise
                logger.error(
                    "delete LiteLLM fallback failed: %s (%s): %s",
                    source,
                    fallback_type,
                    e,
                )


async def sync_router_fallbacks(session: AsyncSession) -> None:
    """Best-effort fallback resync after deployment/credential changes."""
    settings = await model_repo.get_router_settings(session)
    if not settings:
        return
    desired = await _compute_desired_fallbacks(session, settings)
    await _push_router_fallbacks(desired, strict=False)


async def _safe_sync_router_fallbacks(session: AsyncSession) -> None:
    try:
        await sync_router_fallbacks(session)
    except Exception:
        logger.error("router fallback sync failed", exc_info=True)


# --- Model Publish / Visibility ---


async def get_model_visibility(session: AsyncSession, model_id: int) -> dict:
    model = await model_repo.find_by_id(session, model_id)
    if not model:
        raise NotFoundError("model", model_id)

    dept_records = await model_repo.find_visibility_by_model(session, model_id)
    user_records = await model_repo.find_user_visibility_by_model(session, model_id)

    return {
        "is_published": model.is_published,
        "visibility_type": model.visibility_type,
        "requires_approval": model.requires_approval,
        "department_ids": [r.department_id for r in dept_records],
        "departments": [
            {"id": r.department_id, "name": r.department.name if r.department else ""}
            for r in dept_records
        ],
        "user_ids": [r.user_id for r in user_records],
        "user_count": len(user_records),
    }


async def update_model_publish(
    session: AsyncSession,
    model_id: int,
    is_published: bool | None = None,
    visibility_type: str | None = None,
    department_ids: list[int] | None = None,
    requires_approval: bool | None = None,
) -> dict:
    from repositories import department_repo

    model = await model_repo.find_by_id(session, model_id)
    if not model:
        raise NotFoundError("model", model_id)

    if is_published is not None:
        if is_published:
            deployments = await model_repo.find_deployments_by_model(session, model_id)
            if not deployments:
                raise ValidationError("模型尚未配置部署，请先添加凭证创建部署后再发布")
        model.is_published = is_published
    if visibility_type is not None:
        model.visibility_type = visibility_type
    if requires_approval is not None:
        model.requires_approval = requires_approval

    if department_ids is not None:
        await model_repo.set_visibility_departments(session, model_id, department_ids)
    elif model.is_published and model.visibility_type == "selected":
        saved = await model_repo.find_visibility_by_model(session, model_id)
        department_ids = [item.department_id for item in saved]
    if department_ids is not None:
        # Resolve department members to user-level visibility
        # (republishing saved configuration also refreshes members)
        user_ids: set[int] = set()
        for dept_id in department_ids:
            members = await department_repo.find_members(session, dept_id)
            for user, _ in members:
                user_ids.add(user.id)
        await model_repo.set_visibility_users(session, model_id, list(user_ids))

    if is_published is False:
        from repositories import resource_application_repo

        await resource_application_repo.invalidate_approved_for_resource(
            session,
            "model",
            model_id,
            datetime.now(timezone.utc),
            "模型取消发布，原审批授权失效",
        )

    # 发布且不需要审批时，自动同步到所有主 Key
    await _sync_published_model_to_main_keys(session, model)

    await session.commit()
    await session.refresh(model)
    return await get_model_visibility(session, model_id)


# --- Private helpers ---


def _get_credential_format(credential) -> str:
    """Return the credential format ('openai' or 'anthropic')."""
    if not credential:
        return "openai"
    return (credential.credential_info or {}).get("format") or "openai"


ANTHROPIC_MODEL_SUFFIX = "(Anthropic)"

# 禁用标记后缀：把 deployment 在 LiteLLM 侧的 model_name 改成带此后缀，
# 使其脱离原 model group 的路由池（真禁用），且不改动 litellm_model_id（保数据关联）。
DISABLED_MODEL_SUFFIX = "__disabled__"


def _deployment_routable(deployment: ModelDeployment, credential=None) -> bool:
    """deployment 是否应参与 LiteLLM 路由：部署自身启用 且 关联凭证启用。"""
    if not deployment.is_active:
        return False
    if credential is not None and not credential.is_active:
        return False
    return True


def _get_litellm_model_name(
    model: Model, credential=None, routable: bool = True
) -> str:
    """Determine the LiteLLM model_name based on credential format and routability.

    Anthropic-format credentials get an '(Anthropic)' suffix to form an independent model group.
    Non-routable deployments get a '__disabled__' suffix so they leave the active routing pool.
    """
    cred_format = _get_credential_format(credential)
    if cred_format == "anthropic":
        name = f"{model.model_id}{ANTHROPIC_MODEL_SUFFIX}"
    else:
        name = model.model_id
    if not routable:
        name = f"{name}{DISABLED_MODEL_SUFFIX}"
    return name


def _apply_credential_to_litellm_params(litellm_params: dict, credential) -> dict:
    """Keep credential-managed deployments aligned with the selected credential."""
    if not credential:
        return litellm_params
    litellm_params = dict(litellm_params or {})
    # 部署已绑定平台凭证时，LiteLLM 路由必须引用平台凭证，避免历史 inline key/base 覆盖编辑后的凭证。
    litellm_params.pop("api_key", None)
    litellm_params["litellm_credential_name"] = credential.credential_name
    cred_values = credential.credential_values or {}
    cred_info = credential.credential_info or {}
    cred_api_base = cred_values.get("api_base") or cred_info.get("api_base")
    if cred_api_base:
        litellm_params["api_base"] = cred_api_base
    else:
        litellm_params.pop("api_base", None)
    # 上游端点认证风格差异（如 ollama.com anthropic 端点只认 Bearer 不认 x-api-key，
    # opencode zen 强制 x-opencode-session）通过凭证级 extra_headers 透传。
    # 三态语义：非空 dict 覆盖部署行副本；显式空 dict（UI 清空）移除部署行副本；
    # 凭证无该 key（编辑未涉及）保留部署行已有副本，避免静默丢认证头。
    extra_headers = cred_values.get("extra_headers")
    if isinstance(extra_headers, dict):
        if extra_headers:
            litellm_params["extra_headers"] = dict(extra_headers)
        else:
            litellm_params.pop("extra_headers", None)
    _apply_credential_generated_headers(litellm_params, credential)
    return litellm_params


def _apply_credential_generated_headers(litellm_params: dict, credential) -> None:
    """部署级注入凭证派生请求头（litellm 出站侧，实测可达上游）。

    认证风格 auth_style=bearer：anthropic 方言上游只认 Authorization Bearer 时注入
    （2026-08-26 ollama.com 事故曾手工注入部署行，此处固化为凭证字段自动注入）。
    client_identity=claude_code：注入 Claude Code 指纹头过「Claude Code only」上游闸。
    凭证派生头不覆盖用户显式 extra_headers 已有同名头。
    """
    cred_info = credential.credential_info or {}
    if (cred_info.get("format") or "openai") != "anthropic":
        return
    headers = dict(litellm_params.get("extra_headers") or {})
    if cred_info.get("auth_style") == "bearer":
        has_authorization = any(
            str(name).lower() == "authorization" for name in headers
        )
        api_key = (credential.credential_values or {}).get("api_key")
        if not has_authorization and api_key:
            headers["authorization"] = f"Bearer {api_key}"
    headers = impersonation_headers(cred_info, headers)
    if headers:
        litellm_params["extra_headers"] = headers


async def _sync_published_model_to_main_keys(
    session: AsyncSession, model: Model
) -> int:
    """Align model access for eligible personal main keys."""
    if not model or not model.model_id:
        return 0
    from repositories import resource_application_repo
    from services import ai_key_service

    target_user_ids: list[int] | None = None
    # is_active 显式 False（本地语义：禁用模型从 Key 撤销，防「可用资源」计数虚高）；
    # None/缺省视为未知，跳过该判定（与上游合成测试口径一致）
    if not model.is_published or model.is_active is False:
        target_user_ids = []
    elif model.requires_approval:
        target_user_ids = (
            await resource_application_repo.find_approved_user_ids_for_resource(
                session, "model", model.id
            )
        )
    elif model.visibility_type == "selected":
        visibility = await model_repo.find_user_visibility_by_model(session, model.id)
        target_user_ids = [item.user_id for item in visibility]
    return await ai_key_service.sync_model_access_to_personal_main_keys(
        session, model.model_id, target_user_ids
    )


async def _sync_model_key_access_after_deployment(
    session: AsyncSession,
    model: Model,
    credential=None,
) -> None:
    """Keep main-key model grants aligned after a deployment route changes."""
    await _sync_published_model_to_main_keys(session, model)
    if credential and _get_credential_format(credential) == "anthropic":
        await _sync_keys_anthropic_access(session)


async def _ensure_litellm_credential_synced(
    session: AsyncSession | None,
    credential,
) -> None:
    if not credential:
        return
    if session:
        credential_values = await build_litellm_credential_values_for_credential(
            session, credential
        )
    else:
        credential_values = credential.credential_values or {}
    db_values = credential.credential_values or {}
    should_sync = not credential.litellm_synced or credential_values != db_values
    if not should_sync:
        return
    try:
        if credential.litellm_synced:
            await litellm_client.update_credential(
                credential_name=credential.credential_name,
                credential_values=credential_values,
                credential_info=credential.credential_info or {},
            )
        else:
            await litellm_client.create_credential(
                credential_name=credential.credential_name,
                credential_values=credential_values,
                credential_info=credential.credential_info or {},
            )
            credential.litellm_synced = True
    except litellm_client.LiteLLMError as e:
        logger.error("credential sync failed before deployment: %s", e)
        raise ConflictError("凭证同步失败，请检查凭证配置（API Key、API Base）是否正确")


async def _sync_deployment_to_litellm(
    deployment: ModelDeployment,
    model: Model,
    credential=None,
    session=None,
) -> None:
    litellm_params = dict(deployment.litellm_params)

    if credential:
        await _ensure_litellm_credential_synced(session, credential)
    litellm_params = await _build_litellm_params_for_sync(
        litellm_params, model, credential, session
    )

    sync_litellm_params = _convert_cost_for_litellm(litellm_params)
    sync_litellm_params = _convert_modal_cost_for_litellm(
        sync_litellm_params, _resolve_litellm_mode(model), deployment.cost_per_call
    )
    litellm_model_name = _get_litellm_model_name(model, credential)
    result = await litellm_client.add_model(
        model_name=litellm_model_name,
        litellm_params=sync_litellm_params,
        model_info=_build_sync_model_info(deployment, model, active=True),
    )
    litellm_id = result.get("model_info", {}).get("id")
    if litellm_id:
        deployment.litellm_model_id = litellm_id
    # 写回处理后的 litellm_params（含前缀、api_base、credential_name）
    deployment.litellm_params = litellm_params


def _serialize_model(model: Model) -> dict:
    return {
        "id": model.id,
        "name": model.name,
        "model_id": model.model_id,
        "category": model.category,
        "mode": model.mode,
        "capabilities": model.capabilities,
        "description": model.description,
        "logo_provider_type": model.logo_provider_type,
        "icon_url": resolve_provider_icon_url(model.logo_provider_type),
        "is_active": model.is_active,
        "is_published": model.is_published,
        "visibility_type": model.visibility_type,
        "max_input_tokens": model.max_input_tokens,
        "max_output_tokens": model.max_output_tokens,
        "deprecation_date": (
            model.deprecation_date.isoformat() if model.deprecation_date else None
        ),
        "registry_rpm": model.registry_rpm,
        "registry_tpm": model.registry_tpm,
        "supports_vision": model.supports_vision,
        "supports_function_calling": model.supports_function_calling,
        "supports_reasoning": model.supports_reasoning,
        "supports_response_schema": model.supports_response_schema,
        "supports_parallel_function_calling": model.supports_parallel_function_calling,
        "supports_tool_choice": model.supports_tool_choice,
        "litellm_provider": model.litellm_provider,
        "registry_synced_at": (fmt_local_time(model.registry_synced_at)),
        "deployment_count": len(model.deployments) if model.deployments else 0,
        "created_at": fmt_local_time(model.created_at),
        "updated_at": fmt_local_time(model.updated_at),
    }


def _serialize_deployment(deployment: ModelDeployment) -> dict:
    credential_name = None
    if deployment.credential:
        credential_name = deployment.credential.credential_name
    return {
        "id": deployment.id,
        "model_id": deployment.model_id,
        "credential_id": deployment.credential_id,
        "credential_name": credential_name,
        "litellm_model_id": deployment.litellm_model_id,
        "litellm_params": deployment.litellm_params,
        "model_info": deployment.model_info,
        "deploy_name": deployment.deploy_name,
        "billing_type": deployment.billing_type,
        "cost_per_call": (
            str(deployment.cost_per_call) if deployment.cost_per_call else None
        ),
        "monthly_call_quota": deployment.monthly_call_quota,
        "monthly_call_used": deployment.monthly_call_used,
        "is_active": deployment.is_active,
        "created_at": (fmt_local_time(deployment.created_at)),
    }


def _serialize_access_group(group: ModelAccessGroup) -> dict:
    return {
        "id": group.id,
        "group_name": group.group_name,
        "description": group.description,
        "model_ids": group.model_ids,
        "is_active": group.is_active,
        "created_at": fmt_local_time(group.created_at),
    }


def _serialize_router_settings(settings: RouterSettings) -> dict:
    return {
        "id": settings.id,
        "routing_strategy": settings.routing_strategy,
        "fallbacks": settings.fallbacks,
        "allowed_fails": settings.allowed_fails,
        "cooldown_time": settings.cooldown_time,
        "num_retries": settings.num_retries,
        "timeout": settings.timeout,
        "stream_timeout": settings.stream_timeout,
        "config": settings.config,
        "updated_at": fmt_local_time(settings.updated_at),
    }


# category → LiteLLM mode 兜底映射（model.mode 缺省时用）
_CATEGORY_MODE_FALLBACK = {
    "chat": "chat",
    "embedding": "embedding",
    "rerank": "rerank",
    "completion": "completion",
    "image": "image_generation",
    "audio": "audio_speech",
    "video": "video_generation",
}


def _validate_mode_category(mode: str | None, category: str) -> str | None:
    """校验 mode 与 category 一致性，返回应入库的 mode（空则按 category 兜底）。

    - audio 分类必须显式指定 audio_speech / audio_transcription（无合理默认值）
    - image/video 的 mode 固定，缺省时兜底
    - 其它分类缺省时兜底为同名 mode
    """
    if mode:
        mode = mode.strip() or None
    if category == "audio":
        if mode not in ("audio_speech", "audio_transcription"):
            raise ValidationError(
                "语音模型必须指定 mode：audio_speech（语音合成）或 audio_transcription（语音识别）"
            )
        return mode
    return mode or _CATEGORY_MODE_FALLBACK.get(category)


def _resolve_litellm_mode(model: Model) -> str | None:
    """决定推给 LiteLLM 的 model_info.mode：优先 model.mode，否则按 category 兜底。"""
    if model.mode:
        return model.mode
    return _CATEGORY_MODE_FALLBACK.get(model.category)


def _convert_modal_cost_for_litellm(
    litellm_params: dict, mode: str | None, cost_per_call: float | None
) -> dict:
    """多模态按次计费：image_generation 时把平台 cost_per_call（¥/张）折算为 LiteLLM
    output_cost_per_image（USD/张）。其余模态（audio/video）细粒度键与平台 per_call
    粒度不一致，保持平台侧结算，不自动伪造 LiteLLM 键。
    """
    result = dict(litellm_params)
    if mode == "image_generation" and cost_per_call:
        result["output_cost_per_image"] = (
            float(cost_per_call) / settings.usd_to_cny_rate
        )
    return result


# 平台 models 表 → LiteLLM deployment model_info 的能力字段
# （litellm ModelInfo 官方字段名，与平台列名一字不差）
_MODEL_CAPABILITY_FIELDS = (
    "max_input_tokens",
    "max_output_tokens",
    "supports_vision",
    "supports_function_calling",
    "supports_reasoning",
    "supports_response_schema",
    "supports_parallel_function_calling",
    "supports_tool_choice",
)


def _build_sync_model_info(
    deployment: ModelDeployment, model: Model, active: bool
) -> dict:
    """构造推给 LiteLLM 的 model_info：部署扩展信息 + active + mode + 能力字段。

    能力字段以平台 models 表为准写入后，litellm /v1/models 的
    max_input_tokens/max_output_tokens、router 溢出保护均用平台配置，
    覆盖内置价目表的按名兜底匹配（自定义名匹配不上、或匹配到过时数据）。
    """
    info = dict(deployment.model_info or {})
    info["active"] = active
    mode = _resolve_litellm_mode(model)
    if mode:
        info["mode"] = mode
    for field in _MODEL_CAPABILITY_FIELDS:
        value = getattr(model, field)
        if value is not None:
            info[field] = value
    return info


async def _build_litellm_params_for_sync(
    litellm_params: dict,
    model: Model,
    credential,
    session: AsyncSession | None,
) -> dict:
    """Build LiteLLM params with credential and provider prefix normalization."""
    params = _apply_credential_to_litellm_params(litellm_params, credential)
    prefix = None
    needs_v1 = False

    if session and credential:
        prefix_info = await _resolve_prefix(session, credential, model.category)
        if prefix_info:
            prefix = prefix_info.prefix
            needs_v1 = prefix_info.needs_v1
        elif (
            _get_credential_format(credential) == "anthropic"
            and model.category == "chat"
        ):
            prefix = "anthropic"

    if prefix:
        raw_model = params.get("model", "")
        if "/" in raw_model:
            first_segment, remainder = raw_model.split("/", 1)
            # 首段 == 解析前缀 → 用户手写/存量数据里的 LiteLLM provider 前缀，剥掉重拼；
            # 否则首段是上游模型名的一部分（聚合网关 vendor/model 命名空间，如
            # commandcode.ai 要求 deepseek/deepseek-v4.1-flash），整串原样保留，
            # 仅在外层加 provider 前缀（2026-09-11 prod 事故：split("/")[-1] 把
            # 上游命名空间剥成裸名，上游 400 not supported on this endpoint）。
            if first_segment == prefix:
                raw_model = remainder
        params["model"] = f"{prefix}/{raw_model or model.model_id}"
        if needs_v1 and params.get("api_base"):
            params["api_base"] = _ensure_v1_suffix(params["api_base"])
    return params


async def _resolve_prefix(
    session: AsyncSession,
    credential,
    category: str,
) -> ProviderPrefixMap | SimpleNamespace | None:
    """Resolve LiteLLM routing prefix.

    三层兜底（保证向后兼容）：
    1. 覆盖表 provider_prefix_map（特殊供应商如 google→gemini / vllm→hosted_vllm）；
    2. registry normalize 派生（仅 registry 原生 provider，legacy 抽象返回 None）；
    3. _build_litellm_params_for_sync 内的 anthropic 硬编码兜底。
    """
    if not credential or not credential.provider_id:
        return None
    provider_type = await session.scalar(
        select(Provider.provider_type).where(Provider.id == credential.provider_id)
    )
    if not provider_type:
        return None
    cred_format = (credential.credential_info or {}).get("format") or "openai"
    result = await session.execute(
        select(ProviderPrefixMap).where(
            ProviderPrefixMap.provider_type == provider_type,
            ProviderPrefixMap.format == cred_format,
            ProviderPrefixMap.category == category,
        )
    )
    override = result.scalar_one_or_none()
    if override:
        return override
    # 覆盖表未命中：对 registry 原生 provider 派生前缀（needs_v1 默认 False）
    derived = model_registry.normalize_litellm_prefix(provider_type)
    if derived:
        # registry 派生不看凭证方言。anthropic 方言 chat 凭证的端点只说 anthropic 协议，
        # 非 anthropic 前缀会让 litellm 走翻译路径丢工具调用（2026-08-26 生产事故，
        # 见 dev/roadmap/模型接入去Anthropic后缀整改.md §八），一律交还硬编码兜底直传
        if cred_format == "anthropic" and category == "chat" and derived != "anthropic":
            return None
        return SimpleNamespace(prefix=derived, needs_v1=False)
    return None


async def resolve_prefix_for_preview(
    session: AsyncSession,
    provider_id: int,
    fmt: str,
    category: str,
) -> dict:
    """供 GET /providers/{id}/resolved-prefix 展示用：返回最终前缀及来源。

    source: override（覆盖表）/ derived（registry 派生）/ none。
    """
    provider_type = await session.scalar(
        select(Provider.provider_type).where(Provider.id == provider_id)
    )
    if not provider_type:
        return {"prefix": None, "needs_v1": False, "source": "none"}
    result = await session.execute(
        select(ProviderPrefixMap).where(
            ProviderPrefixMap.provider_type == provider_type,
            ProviderPrefixMap.format == (fmt or "openai"),
            ProviderPrefixMap.category == category,
        )
    )
    override = result.scalar_one_or_none()
    if override:
        return {
            "prefix": override.prefix,
            "needs_v1": override.needs_v1,
            "source": "override",
        }
    derived = model_registry.normalize_litellm_prefix(provider_type)
    if derived:
        return {"prefix": derived, "needs_v1": False, "source": "derived"}
    return {"prefix": None, "needs_v1": False, "source": "none"}


def _ensure_v1_suffix(api_base: str) -> str:
    """Ensure api_base ends with /v1 for providers that need it.

    Skip if the URL already contains /v1 anywhere in the path
    (e.g. .../v1/messages for anthropic endpoints).
    """
    api_base = api_base.rstrip("/")
    if "/v1" in api_base:
        return api_base
    return f"{api_base}/v1"


# --- Resync ---


async def _sync_keys_anthropic_access(session: AsyncSession) -> int:
    """Expand Anthropic model variants into active main keys' LiteLLM grants."""
    all_main_keys = [
        key
        for key in await ai_key_repo.find_all_main_keys(session)
        if key.litellm_key_id and key.models
    ]
    all_model_ids = list({mid for key in all_main_keys for mid in key.models})
    anthropic_models = await model_repo.find_model_ids_with_anthropic_deployments(
        session, all_model_ids
    )
    # 直写 LiteLLM 表并随平台事务提交；走 /key/update 会被本事务持有的行锁卡住
    models_by_token_hash: dict[str, list[str]] = {}
    for key in all_main_keys:
        litellm_models = list(key.models)
        for mid in key.models:
            if mid in anthropic_models:
                litellm_models.append(f"{mid}{ANTHROPIC_MODEL_SUFFIX}")
        token_hash = hashlib.sha256(key.litellm_key_id.encode()).hexdigest()
        models_by_token_hash[token_hash] = litellm_client.normalize_models_for_litellm(
            litellm_models
        )
    return await ai_key_repo.set_litellm_models(session, models_by_token_hash)


async def resync_anthropic_deployments(session: AsyncSession) -> dict:
    """重新同步所有 anthropic 格式部署到 LiteLLM，使用 (Anthropic) model_name。

    同时更新所有相关 Key 的 LiteLLM models 列表。
    """
    all_deployments = await model_repo.find_all_active_deployments(session)
    synced = 0
    errors = 0

    for deployment in all_deployments:
        credential = deployment.credential
        if not credential:
            continue
        cred_format = _get_credential_format(credential)
        if cred_format != "anthropic":
            continue

        model = deployment.model
        if not model or not deployment.litellm_model_id:
            continue

        try:
            await _ensure_litellm_credential_synced(session, credential)
            routable = _deployment_routable(deployment, credential)
            sync_params = await _build_litellm_params_for_sync(
                deployment.litellm_params or {}, model, credential, session
            )
            deployment.litellm_params = sync_params
            sync_params = _convert_cost_for_litellm(sync_params)
            await litellm_client.update_model(
                litellm_model_id=deployment.litellm_model_id,
                model_name=_get_litellm_model_name(
                    model, credential, routable=routable
                ),
                litellm_params=sync_params,
                model_info=_build_sync_model_info(deployment, model, active=routable),
            )
            synced += 1
        except litellm_client.LiteLLMError:
            logger.warning("resync failed for deployment %s", deployment.id)
            errors += 1

    keys_updated = await _sync_keys_anthropic_access(session)

    await _safe_sync_router_fallbacks(session)
    await session.commit()
    return {
        "deployments_synced": synced,
        "deployment_errors": errors,
        "keys_updated": keys_updated,
    }


async def sync_credential_routing(session: AsyncSession, credential) -> dict:
    """根据凭证的 is_active 状态，同步其关联 deployments 在 LiteLLM 侧的路由可用性。

    禁用凭证 -> 关联 deployment 的 LiteLLM model_name 加 __disabled__ 后缀，脱离路由组；
    启用凭证 -> 去掉后缀，重新加入路由组。litellm_model_id 不变，历史成本/日志关联完整。
    不提交事务，由调用方统一 commit。
    """
    synced = 0
    errors = 0
    for deployment in credential.deployments or []:
        if not deployment.litellm_model_id:
            continue
        model = await model_repo.find_by_id(session, deployment.model_id)
        if not model:
            continue
        routable = _deployment_routable(deployment, credential)
        sync_params = await _build_litellm_params_for_sync(
            deployment.litellm_params or {}, model, credential, session
        )
        deployment.litellm_params = sync_params
        sync_params = _convert_cost_for_litellm(sync_params)
        try:
            await litellm_client.update_model(
                litellm_model_id=deployment.litellm_model_id,
                model_name=_get_litellm_model_name(
                    model, credential, routable=routable
                ),
                litellm_params=sync_params,
                model_info=_build_sync_model_info(deployment, model, active=routable),
            )
            synced += 1
        except litellm_client.LiteLLMError as e:
            logger.error(
                "credential routing sync failed for deployment %s: %s", deployment.id, e
            )
            errors += 1
    await _safe_sync_router_fallbacks(session)
    return {"deployments_synced": synced, "deployment_errors": errors}
