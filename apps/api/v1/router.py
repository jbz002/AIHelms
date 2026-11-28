from fastapi import APIRouter, Request

from api.v1.access_test import router as access_test_router
from api.v1.admin_mcp import router as admin_mcp_router
from api.v1.agents import router as agents_router
from api.v1.ai_keys import router as ai_keys_router
from api.v1.ai_policies import router as ai_policies_router
from api.v1.api_keys import router as api_keys_router
from api.v1.audit_logs import router as audit_logs_router
from api.v1.auth import router as auth_router
from api.v1.business_scenarios import router as business_scenarios_router
from api.v1.cli import router as cli_router
from api.v1.cli_tokens import router as cli_tokens_router
from api.v1.contributor_agents import router as contributor_agents_router
from api.v1.contributor_mcps import router as contributor_mcps_router
from api.v1.contributor_skills import router as contributor_skills_router
from api.v1.crawl import router as crawl_router
from api.v1.credentials import router as credentials_router
from api.v1.custom_entities import router as custom_entities_router
from api.v1.dashboard import router as dashboard_router
from api.v1.departments import router as departments_router
from api.v1.docs_mcp import router as docs_mcp_router
from api.v1.documents import document_router as document_crud_router
from api.v1.documents import library_router as document_library_router
from api.v1.efficiency import router as efficiency_router
from api.v1.export_tasks import router as export_tasks_router
from api.v1.integration import router as integration_router
from api.v1.internal import router as internal_router
from api.v1.key_scenarios import router as key_scenarios_router
from api.v1.mcp import router as mcp_router
from api.v1.mcp_audit import router as mcp_audit_router
from api.v1.mcp_authz import router as mcp_authz_router
from api.v1.mcp_credentials import router as mcp_credentials_router
from api.v1.mcp_pdp import router as mcp_pdp_router
from api.v1.service_accounts import delegation_router as delegation_router
from api.v1.service_accounts import router as service_accounts_router
from api.v1.models import router as models_router
from api.v1.platform_settings import router as platform_settings_router
from api.v1.projects import router as projects_router
from api.v1.providers import router as providers_router
from api.v1.publish_requests import router as publish_requests_router
from api.v1.publish_settings import router as publish_settings_router
from api.v1.resource_applications import router as resource_applications_router
from api.v1.roles import router as roles_router
from api.v1.search import router as search_router
from api.v1.skills import router as skills_router
from api.v1.storage_compensations import router as storage_compensations_router
from api.v1.usage_logs import router as usage_logs_router
from api.v1.usage_stats import router as usage_stats_router
from api.v1.users import router as users_router
from api.v1.web_mcp import router as web_mcp_router
from core.public_urls import resolve_litellm_public_url

# 接入文档板块暂搁置（详见 dev/roadmap/web.md），保留代码不接入路由
# from api.v1.docs import router as docs_router

router = APIRouter()

router.include_router(auth_router, tags=["认证"])
router.include_router(users_router, tags=["AI 身份"])
router.include_router(departments_router, tags=["AI 身份"])
router.include_router(projects_router, tags=["AI 身份"])
router.include_router(roles_router, tags=["AI 身份"])
router.include_router(ai_keys_router, tags=["AI 身份"])
router.include_router(key_scenarios_router, tags=["AI 身份"])
router.include_router(providers_router, tags=["模型纳管"])
router.include_router(credentials_router, tags=["模型纳管"])
router.include_router(models_router, tags=["模型纳管"])
router.include_router(access_test_router, tags=["模型纳管"])
router.include_router(mcp_router, tags=["AI 市场"])
router.include_router(mcp_authz_router, tags=["AI 市场"])
router.include_router(mcp_audit_router)
router.include_router(mcp_pdp_router)
router.include_router(mcp_credentials_router)
router.include_router(service_accounts_router)
router.include_router(delegation_router)
router.include_router(skills_router, tags=["AI 市场"])
router.include_router(contributor_skills_router, tags=["AI 市场"])
router.include_router(contributor_mcps_router, tags=["AI 市场"])
router.include_router(contributor_agents_router, tags=["AI 市场"])
router.include_router(search_router, prefix="/search", tags=["AI 市场"])
router.include_router(cli_router, tags=["AI 市场"])
router.include_router(custom_entities_router, tags=["AI 市场"])
router.include_router(usage_stats_router, tags=["使用统计"])
router.include_router(agents_router, tags=["智能体中心"])
router.include_router(resource_applications_router, tags=["资源审计"])
router.include_router(publish_requests_router, tags=["发布门控"])
router.include_router(publish_settings_router, tags=["发布门控"])
router.include_router(platform_settings_router, tags=["平台设置"])
router.include_router(audit_logs_router, tags=["安全"])
router.include_router(api_keys_router, tags=["安全"])
router.include_router(cli_tokens_router, tags=["安全"])
router.include_router(ai_policies_router, tags=["安全"])
router.include_router(usage_logs_router, tags=["资源审计"])
router.include_router(export_tasks_router, tags=["资源审计"])
router.include_router(storage_compensations_router, tags=["资源审计"])
router.include_router(business_scenarios_router, tags=["AI 身份"])
router.include_router(efficiency_router, tags=["AI 效能"])
router.include_router(crawl_router, tags=["系统"])
router.include_router(docs_mcp_router, tags=["AI实验室"])
router.include_router(document_library_router, tags=["AI实验室"])
router.include_router(document_crud_router, tags=["AI实验室"])
router.include_router(admin_mcp_router, tags=["系统"])
router.include_router(web_mcp_router, tags=["系统"])
router.include_router(dashboard_router, tags=["系统"])
router.include_router(integration_router, tags=["服务集成"])
router.include_router(internal_router, prefix="/internal", tags=["内部"])


@router.get("/ping", tags=["系统"])
async def ping():
    return {"message": "pong"}


@router.get("/config/public", tags=["系统"])
async def get_public_config(request: Request):
    return {
        "code": 200,
        "message": "ok",
        "data": {
            "litellm_base_url": resolve_litellm_public_url(request),
        },
    }
