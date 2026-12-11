from pydantic import model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # 数据库连接（可直接设置 DATABASE_URL，或由下面的变量拼接）
    database_url: str = ""
    postgres_user: str = "aihelms"
    postgres_password: str = "aihelms"
    postgres_db: str = "aihelms"
    db_host: str = "localhost"
    db_port: int = 5432

    # Redis 连接（可直接设置 REDIS_URL，或由下面的变量拼接）
    redis_url: str = ""
    redis_password: str = "aihelms"
    redis_host: str = "localhost"
    redis_port: int = 6379

    # LiteLLM（可直接设置 LITELLM_URL，或由下面的变量拼接）
    litellm_url: str = ""
    litellm_host: str = "localhost"
    litellm_port: int = 4000
    # LiteLLM 全权 key：兼作管理 API 鉴权与平台业务 LLM 调用 key。
    # 管理员发起的平台运维调用（接口提取 / 安全审查 / 模型连通性测试）统一走此 key，
    # 对管理员无感，无需配置个人 AI 身份。见 services/platform_llm.py。
    litellm_master_key: str = ""
    # 平台 LLM 调用在 LiteLLM 的 user 字段归属标识（发起人无 litellm_user_id 时兜底）
    platform_llm_user: str = "aihelms_platform"
    # 平台默认模型 ID（aihelms.models.id）：平台级 LLM 调用（如文档搜索 AI 总结）的默认模型。
    # env 仅作 bootstrap；运行时被 platform_settings 单例覆盖。
    # 见 services/platform_settings_service.py。
    platform_default_model_id: int | None = None
    # MCP 授权中心（P1）编译器开关：关闭时授权变更只记策略版本、不下发（观察模式）；
    # 打开后 mcp_grants 变更即重编译受影响 key 并下发网关。
    mcp_authz_compile_enabled: bool = False

    # 对外暴露给用户客户端的 LiteLLM 地址
    # （自动由 NGINX_SERVER_NAME + LITELLM_PORT 拼接）
    litellm_public_url: str = ""
    nginx_server_name: str = "localhost"
    web_port: int = 80
    # 平台对外访问地址（自动由 NGINX_SERVER_NAME + WEB_PORT 拼接），
    # 用于生成 skill 下载链接等
    platform_public_url: str = ""

    # 日志
    log_level: str = "INFO"
    log_dir: str = "/logs"

    # 应用
    secret_key: str = ""
    access_token_expire_minutes: int = 60 * 24

    # AI Hub 统一鉴权(SSO)
    ai_hub_url: str = (
        ""  # AI Hub 地址，按环境切换（测试服 http://111.229.103.94:30080）
    )
    ai_hub_app_code: str = ""  # 应用管理里注册的 app_code（= aihelms）
    ai_hub_admin_role: str = "aihelms-admin"  # 拥有此 app_roles 标签 = AIHelms 管理员
    # 服务级 API Key（ak- 前缀，AI Hub「服务级 API Key」页创建），调 /api/v1/common/*。
    # 部门读取接口不限绑定 app_code，可与 ai-assistant 等其他子应用共用一把 key
    ai_hub_app_key: str = ""

    # OpenID Connect 统一登录（第二身份源，与 AI Hub 并存）
    # issuer + client_id 都配置时该登录方式才出现在登录页。
    oidc_display_name: str = "企业统一登录"
    oidc_issuer: str = ""  # 如 https://idp.example.com，用于 discovery 与 iss 校验
    oidc_discovery_url: str = ""  # 可选；默认 {issuer}/.well-known/openid-configuration
    oidc_client_id: str = ""
    oidc_client_secret: str = ""  # 与密钥同级保管，绝不落日志
    oidc_scopes: str = "openid profile email"
    # 管理员映射：角色 claim 命中任一值 = AIHelms 管理员（逗号分隔）
    oidc_admin_roles: str = ""
    oidc_roles_claim: str = "roles"  # 部分 IdP 用 groups
    oidc_username_claim: str = "preferred_username"
    oidc_email_claim: str = "email"
    oidc_name_claim: str = "name"
    oidc_timeout_seconds: float = 10.0
    oidc_state_ttl_seconds: int = 600  # 授权 state + PKCE verifier 存活时间

    # 集成信任方（不走 AI Hub 的外部平台）：对方用户登录后由其服务端签发短时
    # 用户 JWT，AIHelms 用对方 JWKS 本地验签，按 (provider, sub) 映射本地用户，
    # 经 /integration/identity 返回该用户 AI 身份。issuer + jwks_url 都配置才启用。
    integration_trust_provider: str = "partner"  # 外部身份表里的 provider 标识
    integration_trust_issuer: str = ""
    integration_trust_audience: str = "aihelms"
    integration_trust_jwks_url: str = ""
    integration_trust_email_claim: str = "email"
    # 令牌最长有效期：超过即拒，避免长期令牌让「本地验签代替自省」失去吊销能力
    integration_trust_max_ttl_seconds: int = 300

    @property
    def oidc_enabled(self) -> bool:
        return bool(self.oidc_issuer and self.oidc_client_id)

    @property
    def integration_trust_enabled(self) -> bool:
        return bool(self.integration_trust_issuer and self.integration_trust_jwks_url)

    # P2-F4 Token Broker：把「钉钉身份 → 全域委托票」的换票从 ai-assistant 收归到这里。
    # 凭据提供方是抽象接口（CredentialProvider），首个实现 quanyu。
    mcp_credential_broker_enabled: bool = False
    quanyu_auth_url: str = ""  # 全域认证中心（.../aiIdentity/exchange 所在服务）
    quanyu_app_id: str = ""  # 本应用在全域注册的 appId
    quanyu_app_secret: str = ""  # 与密钥同级保管：只进请求体，绝不落日志
    quanyu_target_app_id: str = ""  # 单目标形态（target_app_ids 为空时使用）
    # "server_name:appId,..." 按 MCP server 分目标；配置后按白名单严格匹配，
    # 未命中的 server 视为 target_unknown（docs 检索这类不需要全域身份）
    quanyu_target_app_ids: str = ""
    quanyu_bind_url: str = ""  # 未绑定全域账号时给用户看的扫码地址
    # 第二个提供方（AI Hub 原生应用）的目标映射："server_name:ai-hub 应用编码,..."
    # 这类应用的用户就在 AI Hub 里，不经全域；Token Broker 直接向 ai-hub 换一张
    # 「受众 = 该应用」的短时委托票（/api/v1/auth/delegation/exchange）。
    # 复用 ai_hub_url / ai_hub_app_key，不新增密钥；ai-hub 侧另有调用方/目标应用两道名单。
    aihub_delegation_targets: str = ""
    quanyu_timeout_seconds: float = 5.0
    quanyu_token_refresh_margin_seconds: int = 60  # 缓存 TTL = expires_in − margin

    # 成本计算
    usd_to_cny_rate: float = 7.0  # LiteLLM spend(美元) → 人民币汇率

    # 模型注册表自动更新（启动时从官方 LiteLLM cost map 拉取最新快照）
    model_registry_auto_update: bool = True
    model_registry_url: str = (
        "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json,"
        "https://cdn.jsdelivr.net/gh/BerriAI/litellm@main/model_prices_and_context_window.json"
    )
    model_registry_fetch_timeout: int = 10  # 拉取超时秒数，国内访问 GitHub raw 易超时
    model_registry_refresh_min_age_hours: int = (
        24  # 本地快照新于该时长则跳过，0 = 每次启动都拉
    )

    # Gunicorn
    gunicorn_workers: int = 0
    gunicorn_timeout: int = 120
    gunicorn_keepalive: int = 5
    gunicorn_max_requests: int = 1000
    gunicorn_max_requests_jitter: int = 50
    gunicorn_loglevel: str = "info"

    # Celery
    celery_worker_concurrency: int = 0
    celery_loglevel: str = "info"
    celery_prefetch_multiplier: int = 1

    # 文件存储（开发：项目根 ../data；生产容器内：/data）
    data_dir: str = "../data"
    skills_storage_dir: str = ""
    uploads_storage_dir: str = ""
    exports_storage_dir: str = ""

    # 时区（LiteLLM 容器时区，用于日志同步时区转换）
    timezone: str = "Asia/Shanghai"

    # 管理员日志保留天数
    audit_log_retention_days: int = 180

    # 一致性保障（S6）
    idempotency_ttl_hours: int = 24  # 幂等键保留时长（小时）
    idempotency_path_prefixes: str = (
        "/api/v1/resource-applications"  # 启用幂等的路径前缀（逗号分隔，仅 JSON 写接口）
    )
    storage_compensation_max_retries: int = 5  # 孤儿文件删除补偿最大重试次数
    distributed_lock_default_ttl: int = 30  # 分布式锁默认 TTL（秒）

    # Skill 包物理校验（S5）
    skills_package_max_file_size_mb: int = 10  # 单文件解压后上限（MB）
    skills_package_max_total_size_mb: int = 100  # 总包上限（MB，压缩与解压均校验）
    skills_package_max_file_count: int = 500  # 包内文件数上限
    # 扩展名白名单：留空走模块默认；非空则整体替换（逗号分隔）
    skills_package_allowed_extensions: str = ""

    # AI Policies
    ai_policies_scanner_url: str = "http://127.0.0.1:8010"
    ai_policies_timeout_seconds: int = 600

    # 文档接口提取（AI）
    api_extract_timeout_seconds: int = 300
    # 文档接口 AI 分类（库级统一归类，独立于提取）
    api_classify_timeout_seconds: int = 300
    # 文档接口调试代理（Try-it-out 后端转发，规避浏览器 CORS）
    document_proxy_timeout_seconds: int = 15
    document_proxy_max_bytes: int = 1024 * 1024  # 响应体上限 1 MB，超则截断
    # AI Policies S2（多 analyzer + 策略 + Verdict）
    ai_policies_signatures_path: str = "security_rules/signatures.yaml"
    ai_policies_default_policy: str = "balanced"  # strict | balanced | permissive
    ai_policies_regex_enabled: bool = True
    ai_policies_llm_consensus_runs: int = 1  # 全局兜底，被 settings 表 / preset 覆盖
    ai_policies_llm_consensus_timeout_seconds: int = 180

    # SSRF 校验
    ssrf_allowed_hosts: str = ""  # MCP 内网白名单域名（逗号分隔）
    ssrf_allowed_cidrs: str = ""  # MCP 内网白名单 CIDR（逗号分隔）
    ssrf_skill_url_domains: str = ""  # Skill URL 注册允许的仓库域名白名单

    # Crawl4AI 网页抓取
    crawl4ai_enabled: bool = True
    crawl_timeout: int = 30  # 单页抓取超时（秒）

    # docs-mcp-server（API文档管理）
    # REST API + SSE 事件流均在 worker 容器
    docs_mcp_server_url: str = "http://localhost:8080"

    # docling-serve（文档格式转换：PDF/DOCX/PPTX 等 → Markdown）
    docling_serve_url: str = "http://localhost:5001"
    docling_serve_port: int = 5001
    # 单文件转换超时（秒）。开了图片描述后每张图都要过一次视觉模型（推理模型，
    # 单图可达数十秒），60s 连一页扫描件都翻不完，对齐 ai-assistant 用 600。
    docling_convert_timeout: int = 600
    # OCR 引擎与语言（**必须显式传**）。serve 默认 preset=auto、语言为空，实际落到
    # 纯英文模型，中文截图/扫描件整片成噪声（实测同一张中文截图：不传 → "2 y /
    # Iu litellm POST"，传 → "浏览 API 接口 / 登录获取访问令牌"）。
    # 语言用逗号分隔（pydantic list 字段只认 JSON 字面量，逗号串会解析失败）。
    docling_ocr_preset: str = "easyocr"
    docling_ocr_lang: str = "ch_sim,en"

    # 图片描述（docling 原生 picture description）：PDF/图片里的位图交视觉模型逐字
    # 转写后并入正文——OCR 只认字形，图里的排版/图标/表格关系会丢，VLM 能连结构一起
    # 还原。预设定义在 docling 实例侧（aihelms-docling 的 docling-serve.yaml，见
    # dev/resource/aihelms-docling-docsmcp-deploy.md），指向本机 AIHelms 网关的
    # deepseek-v4.1-flash；预设改名要两处同步。
    # ⚠️ 预设名必须显式传：serve 的 "default" 别名只认 docling 内置预设名，
    # 指向自定义预设会报 Preset 'xxx' not found。
    # ⚠️ 只对 PDF / 图片输入生效：docling-serve 只给这两种格式挂 pipeline options，
    # docx/pptx/xlsx 走 SimplePipeline，图片描述不参与（上游能力缺口）。
    # ⚠️ 位图小于页面面积阈值的会被跳过，而阈值只认**请求字段**
    # picture_description_area_threshold（jobkit 用它无条件覆盖预设里的
    # picture_area_threshold，预设写 0.02 不生效），所以要在这里显式给。
    docling_picture_description: bool = True
    docling_picture_description_preset: str = "aihelms-vl"
    docling_picture_description_area_threshold: float = 0.02

    # LLM 调用日志同步与清理
    llm_log_sync_interval_minutes: int = 5

    # 效能聚合（含预算硬阻断判定）间隔秒数。与日志同步间隔共同决定
    # 预算拦截的穿透窗口（最坏 ≈ 两者之和）
    efficiency_aggregate_interval_seconds: int = 300
    # LLM 日志保留天数：超期日志先提炼成摘要（用户原话 + 最后一次模型输出）
    # 写入 llm_call_summaries，再删除原始日志；0 = 不清理
    llm_log_retention_days: int = 40
    # LiteLLM SpendLogs 冗余副本保留天数。平台已同步落库，原表只留短期窗口兜底
    litellm_spend_log_retention_days: int = 3

    # 导出任务记录保留天数（0 = 不清理）
    export_task_retention_days: int = 7

    # 普通管理员能否查看日志详情中的请求/返回/metadata（超级管理员始终可见）
    log_detail_content_visible_to_admin: bool = True

    @model_validator(mode="after")
    def build_urls(self) -> "Settings":
        if not self.database_url:
            self.database_url = (
                f"postgresql+asyncpg://{self.postgres_user}:{self.postgres_password}"
                f"@{self.db_host}:{self.db_port}/{self.postgres_db}"
            )
        if not self.redis_url:
            self.redis_url = (
                f"redis://:{self.redis_password}@{self.redis_host}:{self.redis_port}/0"
            )
        if not self.litellm_url:
            self.litellm_url = f"http://{self.litellm_host}:{self.litellm_port}"
        if not self.litellm_public_url:
            # 用 NGINX_SERVER_NAME + LITELLM_PORT 拼接对外 LiteLLM 地址
            host = (
                self.nginx_server_name.split()[0]
                if self.nginx_server_name
                else "localhost"
            )
            self.litellm_public_url = f"http://{host}:{self.litellm_port}"
        if not self.platform_public_url:
            host = (
                self.nginx_server_name.split()[0]
                if self.nginx_server_name
                else "localhost"
            )
            port_suffix = "" if self.web_port == 80 else f":{self.web_port}"
            self.platform_public_url = f"http://{host}{port_suffix}"
        if not self.skills_storage_dir:
            self.skills_storage_dir = f"{self.data_dir}/skills"
        if not self.uploads_storage_dir:
            self.uploads_storage_dir = f"{self.data_dir}/uploads"
        if not self.exports_storage_dir:
            self.exports_storage_dir = f"{self.data_dir}/exports"
        return self

    class Config:
        env_file = str(
            __import__("pathlib").Path(__file__).resolve().parent.parent.parent / ".env"
        )
        extra = "ignore"


settings = Settings()
