from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(20), default="")
    display_name: Mapped[str] = mapped_column(String(100), default="")
    avatar: Mapped[str] = mapped_column(String(500), default="")
    position: Mapped[str] = mapped_column(String(100), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_super_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    model_departments_initialized: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    litellm_user_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    aihub_user_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    aihub_department_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    # 关联行随用户删除：passive_deletes=True 只对未加载的子对象生效，
    # lazy="selectin" 已把关联行加载进 Session，缺 delete 级联时 ORM 会把
    # user_id 置 NULL，撞 NOT NULL 约束导致删用户 500
    roles: Mapped[list["UserRole"]] = relationship(
        back_populates="user",
        lazy="selectin",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    departments: Mapped[list["UserDepartment"]] = relationship(
        back_populates="user",
        lazy="selectin",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    projects: Mapped[list["UserProject"]] = relationship(
        back_populates="user",
        lazy="selectin",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )


class UserExternalIdentity(Base):
    """外部身份源绑定：一个本地用户可绑定多个 provider（AI Hub / OIDC ...）。"""

    __tablename__ = "user_external_identities"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class Department(Base):
    __tablename__ = "departments"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.departments.id"), nullable=True
    )
    description: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    litellm_team_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    aihub_department_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    members: Mapped[list["UserDepartment"]] = relationship(
        back_populates="department", lazy="selectin", passive_deletes=True
    )


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    litellm_team_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    members: Mapped[list["UserProject"]] = relationship(
        back_populates="project", lazy="selectin", passive_deletes=True
    )


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    permissions: Mapped[list["RolePermission"]] = relationship(
        back_populates="role", lazy="selectin"
    )


class Permission(Base):
    __tablename__ = "permissions"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    resource: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")


class UserRole(Base):
    __tablename__ = "user_roles"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="CASCADE")
    )
    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.roles.id", ondelete="CASCADE")
    )

    user: Mapped["User"] = relationship(back_populates="roles")
    role: Mapped["Role"] = relationship(lazy="selectin")


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    role_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.roles.id", ondelete="CASCADE")
    )
    permission_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.permissions.id", ondelete="CASCADE")
    )

    role: Mapped["Role"] = relationship(back_populates="permissions")
    permission: Mapped["Permission"] = relationship(lazy="selectin")


class UserDepartment(Base):
    __tablename__ = "user_departments"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="CASCADE")
    )
    department_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.departments.id", ondelete="CASCADE")
    )
    is_manager: Mapped[bool] = mapped_column(Boolean, default=False)
    joined_at: Mapped[datetime] = mapped_column(server_default=func.now())

    user: Mapped["User"] = relationship(back_populates="departments")
    department: Mapped["Department"] = relationship(
        back_populates="members", lazy="selectin"
    )


class UserProject(Base):
    __tablename__ = "user_projects"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="CASCADE")
    )
    project_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.projects.id", ondelete="CASCADE")
    )
    joined_at: Mapped[datetime] = mapped_column(server_default=func.now())

    user: Mapped["User"] = relationship(back_populates="projects")
    project: Mapped["Project"] = relationship(back_populates="members", lazy="selectin")


class AiKey(Base):
    __tablename__ = "ai_keys"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    key_type: Mapped[str] = mapped_column(String(20), nullable=False)
    owner_type: Mapped[str] = mapped_column(String(20), nullable=False)
    owner_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    litellm_key_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    litellm_key_alias: Mapped[str | None] = mapped_column(String(200), nullable=True)
    models: Mapped[list] = mapped_column(JSONB, default=list)
    mcps: Mapped[list] = mapped_column(JSONB, default=list)
    skills: Mapped[list] = mapped_column(JSONB, default=list)
    agents: Mapped[list] = mapped_column(JSONB, default=list)
    budget_limit: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), nullable=True)
    budget_used: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=0)
    budget_hard_limit: Mapped[bool] = mapped_column(Boolean, default=False)
    budget_blocked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    budget_duration: Mapped[str | None] = mapped_column(String(10), default="30d")
    budget_scope: Mapped[str] = mapped_column(String(20), default="unified")
    budget_models_total: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 4), nullable=True
    )
    budget_mcps_total: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 4), nullable=True
    )
    budget_models_per: Mapped[str] = mapped_column(String(10), default="unified")
    budget_mcps_per: Mapped[str] = mapped_column(String(10), default="unified")
    model_budgets: Mapped[dict] = mapped_column(JSONB, default=dict)
    mcp_budgets: Mapped[dict] = mapped_column(JSONB, default=dict)
    rate_limit_mode: Mapped[str] = mapped_column(String(20), default="none")
    tpm_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rpm_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_parallel_requests: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scenario_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.key_scenarios.id"), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )
    expires_at: Mapped[datetime | None] = mapped_column(nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(nullable=True)
    token_kind: Mapped[str] = mapped_column(String(20), default="llm")
    token_hash: Mapped[str] = mapped_column(String(64), default="")
    token_prefix: Mapped[str] = mapped_column(String(16), default="")
    scope_json: Mapped[list] = mapped_column(JSONB, default=list)
    # ── P1 授权中心：编译产物（事实源是 mcp_grants，这里是物化结果）──
    # mcp_tools: {server_name: [tool_name, ...]}；缺该 server = 不做工具级限制
    mcp_tools: Mapped[dict] = mapped_column(JSONB, default=dict)
    # mcp_toolsets: [toolset_name, ...]（审计/UI 用，下发仍走 mcp_tools）
    mcp_toolsets: Mapped[list] = mapped_column(JSONB, default=list)
    # 最近一次编译输入的摘要，用于幂等
    mcp_policy_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)


class Provider(Base):
    __tablename__ = "providers"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(50), nullable=False)
    billing_type: Mapped[str] = mapped_column(String(20), default="token")
    monthly_budget: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 4), nullable=True
    )
    monthly_used: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str] = mapped_column(Text, default="")
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    credentials: Mapped[list["Credential"]] = relationship(
        back_populates="provider", lazy="selectin", passive_deletes=True
    )


class ProviderPrefixMap(Base):
    __tablename__ = "provider_prefix_map"
    __table_args__ = (
        UniqueConstraint("provider_type", "format", "category"),
        {"schema": "aihelms"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    provider_type: Mapped[str] = mapped_column(String(50), nullable=False)
    format: Mapped[str] = mapped_column(String(20), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    prefix: Mapped[str] = mapped_column(String(50), nullable=False)
    needs_v1: Mapped[bool] = mapped_column(Boolean, default=False)


class Credential(Base):
    __tablename__ = "credentials"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    credential_name: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False
    )
    provider_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.providers.id", ondelete="SET NULL"),
        nullable=True,
    )
    credential_values: Mapped[dict] = mapped_column(JSONB, default=dict)
    credential_info: Mapped[dict] = mapped_column(JSONB, default=dict)
    litellm_synced: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    provider: Mapped["Provider | None"] = relationship(back_populates="credentials")
    deployments: Mapped[list["ModelDeployment"]] = relationship(
        back_populates="credential", lazy="selectin", passive_deletes=True
    )


class Model(Base):
    __tablename__ = "models"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    model_id: Mapped[str | None] = mapped_column(
        String(128), unique=True, nullable=True
    )
    category: Mapped[str] = mapped_column(String(50), default="chat")
    mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    capabilities: Mapped[list] = mapped_column(JSONB, default=list)
    description: Mapped[str] = mapped_column(Text, default="")
    logo_provider_type: Mapped[str] = mapped_column(String(50), default="")
    business_scenario_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.business_scenarios.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    visibility_type: Mapped[str] = mapped_column(String(20), default="all")
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    max_input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    supports_vision: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_function_calling: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_reasoning: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_response_schema: Mapped[bool] = mapped_column(Boolean, default=False)
    supports_parallel_function_calling: Mapped[bool] = mapped_column(
        Boolean, default=False
    )
    supports_tool_choice: Mapped[bool] = mapped_column(Boolean, default=False)
    litellm_provider: Mapped[str] = mapped_column(String(64), default="")
    deprecation_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    registry_rpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    registry_tpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    registry_synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    deployments: Mapped[list["ModelDeployment"]] = relationship(
        back_populates="model", lazy="selectin", passive_deletes=True
    )
    department_visibility: Mapped[list["ModelDepartmentVisibility"]] = relationship(
        back_populates="model", lazy="selectin", passive_deletes=True
    )
    user_visibility: Mapped[list["ModelUserVisibility"]] = relationship(
        back_populates="model", lazy="selectin", passive_deletes=True
    )


class ModelDeployment(Base):
    __tablename__ = "model_deployments"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    model_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.models.id", ondelete="CASCADE")
    )
    credential_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.credentials.id", ondelete="SET NULL"),
        nullable=True,
    )
    litellm_model_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    litellm_params: Mapped[dict] = mapped_column(JSONB, default=dict)
    model_info: Mapped[dict] = mapped_column(JSONB, default=dict)
    deploy_name: Mapped[str] = mapped_column(String(128), default="")
    billing_type: Mapped[str] = mapped_column(String(20), default="token")
    cost_per_call: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    monthly_call_quota: Mapped[int | None] = mapped_column(Integer, nullable=True)
    monthly_call_used: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    model: Mapped["Model"] = relationship(
        back_populates="deployments", passive_deletes=True
    )
    credential: Mapped["Credential | None"] = relationship(
        back_populates="deployments", lazy="selectin", passive_deletes=True
    )


class ModelAccessGroup(Base):
    __tablename__ = "model_access_groups"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    group_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    model_ids: Mapped[list] = mapped_column(JSONB, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class RouterSettings(Base):
    __tablename__ = "router_settings"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    routing_strategy: Mapped[str] = mapped_column(String(50), default="simple-shuffle")
    fallbacks: Mapped[list] = mapped_column(JSONB, default=list)
    allowed_fails: Mapped[int] = mapped_column(Integer, default=3)
    cooldown_time: Mapped[int] = mapped_column(Integer, default=60)
    num_retries: Mapped[int] = mapped_column(Integer, default=2)
    timeout: Mapped[int] = mapped_column(Integer, default=600)
    stream_timeout: Mapped[int] = mapped_column(Integer, default=1800)
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class AiKeyModelLimit(Base):
    __tablename__ = "ai_key_model_limits"
    __table_args__ = ({"schema": "aihelms"},)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ai_key_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.ai_keys.id", ondelete="CASCADE")
    )
    model_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.models.id", ondelete="CASCADE")
    )
    tpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_calls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class KeyScenario(Base):
    __tablename__ = "key_scenarios"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class ModelDepartmentVisibility(Base):
    __tablename__ = "model_department_visibility"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    model_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.models.id", ondelete="CASCADE")
    )
    department_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.departments.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    model: Mapped["Model"] = relationship(back_populates="department_visibility")
    department: Mapped["Department"] = relationship(lazy="selectin")


class ModelUserVisibility(Base):
    __tablename__ = "model_user_visibility"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    model_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.models.id", ondelete="CASCADE")
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    model: Mapped["Model"] = relationship(back_populates="user_visibility")
    user: Mapped["User"] = relationship(lazy="selectin")


class McpCategory(Base):
    __tablename__ = "mcp_categories"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class McpServer(Base):
    __tablename__ = "mcp_servers"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    server_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    server_name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text, nullable=False)
    transport: Mapped[str] = mapped_column(String(10), default="sse")
    auth_type: Mapped[str] = mapped_column(String(30), default="none")
    credentials: Mapped[dict] = mapped_column(JSONB, default=dict)
    instructions: Mapped[str] = mapped_column(Text, default="")
    mcp_info: Mapped[dict] = mapped_column(JSONB, default=dict)
    extra_headers: Mapped[list] = mapped_column(ARRAY(String), default=list)
    allowed_tools: Mapped[list] = mapped_column(JSONB, default=list)
    authorization_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    token_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    registration_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(50), default="general")
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    business_scenario_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.business_scenarios.id", ondelete="SET NULL"),
        nullable=True,
    )
    author: Mapped[str] = mapped_column(String(128), default="")
    icon_url: Mapped[str] = mapped_column(String(500), default="")
    documentation_url: Mapped[str] = mapped_column(String(500), default="")
    source_url: Mapped[str] = mapped_column(String(500), default="")
    billing_type: Mapped[str] = mapped_column(String(20), default="per_call")
    internal_cost_per_call: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=0)
    external_cost_per_call: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    visibility_type: Mapped[str] = mapped_column(String(20), default="all")
    visible_department_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.departments.id", ondelete="SET NULL"),
        nullable=True,
    )
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="unknown")
    call_count: Mapped[int] = mapped_column(Integer, default=0)
    last_health_check: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    health_check_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    litellm_synced: Mapped[bool] = mapped_column(Boolean, default=False)
    litellm_sync_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    litellm_synced_at: Mapped[datetime | None] = mapped_column(nullable=True)
    # 目录登记开关：False = 仅目录登记（市场可见、可管理），数据面不经 LiteLLM
    # 网关（钉钉 OAuth 类按人授权的 MCP，token 在消费端，网关委托不了）。
    # 生命周期内保持 FALSE 的 server 从不写 LiteLLM；存量默认 TRUE 行为不变。
    sync_to_litellm: Mapped[bool] = mapped_column(Boolean, default=True)
    # 公共授权开关：TRUE = LiteLLM allow_all_keys（全员可用），仅限只读目录类
    # server；FALSE（默认）= 只给 object_permission 里显式授权的 key 用。
    # 置 TRUE 必须填 public_reason（进策略变更审计）。
    is_public: Mapped[bool] = mapped_column(Boolean, default=False)
    allow_machine_delegation: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    public_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    current_version_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.mcp_server_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    security_status: Mapped[str] = mapped_column(String(32), default="not_scanned")
    security_decision: Mapped[str] = mapped_column(String(32), default="")
    security_severity: Mapped[str] = mapped_column(String(32), default="")
    security_risk_score: Mapped[int] = mapped_column(Integer, default=0)
    latest_ai_policies_audit_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.ai_policies_audits.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    tools: Mapped[list["McpTool"]] = relationship(
        back_populates="server", lazy="selectin", passive_deletes=True
    )
    versions: Mapped[list["McpServerVersion"]] = relationship(
        back_populates="server",
        foreign_keys="McpServerVersion.server_id",
        lazy="selectin",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )


class McpTool(Base):
    __tablename__ = "mcp_tools"
    __table_args__ = (
        UniqueConstraint("server_id", "tool_name"),
        {"schema": "aihelms"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    server_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.mcp_servers.id", ondelete="CASCADE")
    )
    tool_name: Mapped[str] = mapped_column(String(200), nullable=False)
    namespaced_name: Mapped[str] = mapped_column(String(300), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    input_schema: Mapped[dict] = mapped_column(JSONB, default=dict)
    billing_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    internal_cost_per_call: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 6), nullable=True
    )
    external_cost_per_call: Mapped[Decimal | None] = mapped_column(
        Numeric(10, 6), nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # ── P1 授权中心：工具成为可授权资源 ──
    # tool_key 是跨版本稳定的键（server_name.tool_name），授权矩阵与审计都引用它。
    tool_key: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # read / write / sensitive / destructive —— is_public 的硬校验依赖它
    risk_level: Mapped[str] = mapped_column(String(16), default="read")
    data_classification: Mapped[str] = mapped_column(String(16), default="internal")
    # 申报的业务权限键（仅登记，网关不解释）
    permission_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    annotations: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    output_schema: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    fields_allowlist: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    # 工具定义摘要：刷新工具清单时变化 → 回到 pending（重审）
    schema_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    review_status: Mapped[str] = mapped_column(String(16), default="approved")
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    server: Mapped["McpServer"] = relationship(back_populates="tools")


class McpServerVersion(Base):
    __tablename__ = "mcp_server_versions"
    __table_args__ = (
        UniqueConstraint("server_id", "version"),
        {"schema": "aihelms"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    server_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.mcp_servers.id", ondelete="CASCADE")
    )
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    version_label: Mapped[str] = mapped_column(String(128), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    lifecycle_status: Mapped[str] = mapped_column(String(20), default="inactive")
    sunset_date: Mapped[datetime | None] = mapped_column(nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="manual")
    url: Mapped[str] = mapped_column(Text, nullable=False)
    transport: Mapped[str] = mapped_column(String(20), nullable=False)
    auth_type: Mapped[str] = mapped_column(String(30), default="none")
    credentials: Mapped[dict] = mapped_column(JSONB, default=dict)
    mcp_info: Mapped[dict] = mapped_column(JSONB, default=dict)
    allowed_tools: Mapped[list] = mapped_column(JSONB, default=list)
    extra_headers: Mapped[list] = mapped_column(ARRAY(String), default=list)
    instructions: Mapped[str] = mapped_column(Text, default="")
    auto_discovered_version: Mapped[str] = mapped_column(String(64), default="")
    change_log: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    server: Mapped["McpServer"] = relationship(
        back_populates="versions", foreign_keys=[server_id]
    )


class ResourceApplication(Base):
    __tablename__ = "resource_applications"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL")
    )
    resource_type: Mapped[str] = mapped_column(String(20), nullable=False)
    resource_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="")
    request_config: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    celery_task_id: Mapped[str] = mapped_column(String(100), default="")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    retry_of_task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reviewed_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    review_notes: Mapped[str] = mapped_column(Text, default="")
    approval_config: Mapped[dict] = mapped_column(JSONB, default=dict)
    invalidated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    invalidation_reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )
    lock_version: Mapped[int] = mapped_column(Integer, default=0)

    user: Mapped["User"] = relationship(foreign_keys=[user_id], lazy="selectin")
    reviewer: Mapped["User | None"] = relationship(
        foreign_keys=[reviewed_by], lazy="selectin"
    )


class McpCallLog(Base):
    __tablename__ = "mcp_call_logs"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    server_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    tool_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tool_name: Mapped[str] = mapped_column(String(300), nullable=False)
    namespaced_tool_name: Mapped[str] = mapped_column(String(400), nullable=False)
    arguments: Mapped[dict] = mapped_column(JSONB, default=dict)
    request_args: Mapped[dict] = mapped_column(JSONB, default=dict)
    response_full: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="success")
    response_summary: Mapped[str] = mapped_column(Text, default="")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    internal_cost: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=0)
    external_cost: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=0)
    ai_key_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    litellm_request_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    called_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LlmCallLog(Base):
    __tablename__ = "llm_call_logs"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    request_id: Mapped[str] = mapped_column(String(500), unique=True, nullable=False)
    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ai_key_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    deployment_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    model_group: Mapped[str | None] = mapped_column(String(128), nullable=True)
    provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    provider_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    provider_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    call_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_creation_tokens: Mapped[int] = mapped_column(Integer, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(Integer, default=0)
    external_cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    internal_cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ttft_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    messages: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    response: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    is_platform_call: Mapped[bool] = mapped_column(default=False)
    synced_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LlmCallSummary(Base):
    """超期 LLM 日志的摘要：用户原话 + 最后一次模型输出。"""

    __tablename__ = "llm_call_summaries"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    last_request_id: Mapped[str] = mapped_column(
        String(500), unique=True, nullable=False
    )
    session_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ai_key_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    model_group: Mapped[str | None] = mapped_column(String(128), nullable=True)
    provider: Mapped[str | None] = mapped_column(String(50), nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    request_count: Mapped[int] = mapped_column(Integer, default=0)
    user_messages: Mapped[list] = mapped_column(JSONB, default=list)
    final_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SkillUsageLog(Base):
    __tablename__ = "skill_usage_logs"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    skill_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    ai_key_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SyncState(Base):
    __tablename__ = "sync_state"
    __table_args__ = {"schema": "aihelms"}

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_sync_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    last_request_id: Mapped[str | None] = mapped_column(String(500), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class BusinessScenario(Base):
    __tablename__ = "business_scenarios"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    icon: Mapped[str] = mapped_column(String(50), default="Target")
    icon_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class SkillCategory(Base):
    __tablename__ = "skill_categories"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class AiPoliciesAudit(Base):
    __tablename__ = "ai_policies_audits"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    audit_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    audit_type: Mapped[str] = mapped_column(String(32), default="skill")
    skill_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.skills.id", ondelete="SET NULL"), nullable=True
    )
    skill_version_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.skill_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    skill_name: Mapped[str] = mapped_column(String(128), default="")
    skill_version: Mapped[str] = mapped_column(String(64), default="")
    source_sha256: Mapped[str] = mapped_column(String(64), default="")
    scanner: Mapped[str] = mapped_column(String(64), default="")
    scanner_version: Mapped[str] = mapped_column(String(64), default="")
    mode: Mapped[str] = mapped_column(String(32), default="static")
    status: Mapped[str] = mapped_column(String(32), default="queued")
    decision: Mapped[str] = mapped_column(String(32), default="")
    severity: Mapped[str] = mapped_column(String(32), default="")
    risk_score: Mapped[int] = mapped_column(Integer, default=0)
    findings_count: Mapped[int] = mapped_column(Integer, default=0)
    high_risk_count: Mapped[int] = mapped_column(Integer, default=0)
    must_review_count: Mapped[int] = mapped_column(Integer, default=0)
    llm_review_used: Mapped[bool] = mapped_column(Boolean, default=False)
    llm_review_model: Mapped[str] = mapped_column(String(128), default="")
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    findings: Mapped[list] = mapped_column(JSONB, default=list)
    raw_report: Mapped[dict] = mapped_column(JSONB, default=dict)
    markdown_report: Mapped[str] = mapped_column(Text, default="")
    error_message: Mapped[str] = mapped_column(Text, default="")
    entity_type: Mapped[str] = mapped_column(String(16), default="skill")
    entity_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    entity_name: Mapped[str] = mapped_column(String(128), default="")
    entity_version: Mapped[str] = mapped_column(String(64), default="")
    verdict: Mapped[str] = mapped_column(String(16), default="")
    policy: Mapped[str] = mapped_column(String(32), default="")
    scan_round: Mapped[int] = mapped_column(Integer, default=1)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AiPoliciesRiskCatalog(Base):
    __tablename__ = "ai_policies_risk_catalog"
    __table_args__ = {"schema": "aihelms"}

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name_en: Mapped[str] = mapped_column(String(128), nullable=False)
    name_zh: Mapped[str] = mapped_column(String(128), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False)
    description_zh: Mapped[str] = mapped_column(Text, default="")
    check_points: Mapped[list] = mapped_column(JSONB, default=list)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class AiPoliciesSettings(Base):
    __tablename__ = "ai_policies_settings"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    llm_review_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    llm_review_model_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.models.id", ondelete="SET NULL"), nullable=True
    )
    updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    default_policy: Mapped[str] = mapped_column(String(32), default="balanced")
    policy_overrides: Mapped[dict] = mapped_column(JSONB, default=dict)
    llm_consensus_runs: Mapped[int] = mapped_column(Integer, default=0)
    regex_enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class Skill(Base):
    __tablename__ = "skills"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    skill_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    icon: Mapped[str] = mapped_column(String(20), default="📦")
    icon_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(50), default="通用")
    business_scenario_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.business_scenarios.id", ondelete="SET NULL"),
        nullable=True,
    )
    version: Mapped[str] = mapped_column(String(20), default="1.0.0")
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    author: Mapped[str] = mapped_column(String(128), default="")
    agent_install_prompt: Mapped[str] = mapped_column(Text, default="")
    usage_instructions: Mapped[str] = mapped_column(Text, default="")
    zip_path: Mapped[str] = mapped_column(String(500), default="")
    zip_size: Mapped[int] = mapped_column(BigInteger, default=0)
    zip_filename: Mapped[str] = mapped_column(String(200), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    visibility_type: Mapped[str] = mapped_column(String(20), default="all")
    visible_department_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.departments.id", ondelete="SET NULL"),
        nullable=True,
    )
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    hidden_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    hidden_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id"), nullable=True
    )
    install_count: Mapped[int] = mapped_column(Integer, default=0)
    security_status: Mapped[str] = mapped_column(String(32), default="not_scanned")
    security_decision: Mapped[str] = mapped_column(String(32), default="")
    security_severity: Mapped[str] = mapped_column(String(32), default="")
    security_risk_score: Mapped[int] = mapped_column(Integer, default=0)
    latest_ai_policies_audit_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.ai_policies_audits.id", ondelete="SET NULL"),
        nullable=True,
    )
    frontmatter: Mapped[dict] = mapped_column(JSONB, default=dict)
    summary_text: Mapped[str] = mapped_column(Text, default="")
    current_version_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.skill_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    versions: Mapped[list["SkillVersion"]] = relationship(
        back_populates="skill",
        foreign_keys="SkillVersion.skill_id",
        lazy="selectin",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )


class SkillVersion(Base):
    __tablename__ = "skill_versions"
    __table_args__ = (
        UniqueConstraint("skill_id", "version"),
        {"schema": "aihelms"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    skill_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.skills.id", ondelete="CASCADE")
    )
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    version_label: Mapped[str] = mapped_column(String(128), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    lifecycle_status: Mapped[str] = mapped_column(String(20), default="draft")
    sunset_date: Mapped[datetime | None] = mapped_column(nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="manual")
    content_sha256: Mapped[str] = mapped_column(String(64), default="")
    zip_path: Mapped[str] = mapped_column(String(500), default="")
    zip_size: Mapped[int] = mapped_column(BigInteger, default=0)
    zip_filename: Mapped[str] = mapped_column(String(200), default="")
    agent_install_prompt: Mapped[str] = mapped_column(Text, default="")
    usage_instructions: Mapped[str] = mapped_column(Text, default="")
    change_log: Mapped[str] = mapped_column(Text, default="")
    security_status: Mapped[str] = mapped_column(String(32), default="not_scanned")
    security_decision: Mapped[str] = mapped_column(String(32), default="")
    security_severity: Mapped[str] = mapped_column(String(32), default="")
    security_risk_score: Mapped[int] = mapped_column(Integer, default=0)
    latest_ai_policies_audit_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.ai_policies_audits.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_type: Mapped[str] = mapped_column(String(16), default="zip")
    source_url: Mapped[str] = mapped_column(Text, default="")
    frontmatter: Mapped[dict] = mapped_column(JSONB, default=dict)
    summary_text: Mapped[str] = mapped_column(Text, default="")
    full_content: Mapped[str] = mapped_column(Text, default="")
    composite_hash: Mapped[str] = mapped_column(String(64), default="")
    file_hashes: Mapped[dict] = mapped_column(JSONB, default=dict)
    drift_detected: Mapped[bool] = mapped_column(Boolean, default=False)
    drifted_files: Mapped[list] = mapped_column(JSONB, default=list)
    last_drift_check_at: Mapped[datetime | None] = mapped_column(nullable=True)
    drift_check_error: Mapped[str] = mapped_column(Text, default="")
    protocol_valid: Mapped[bool] = mapped_column(Boolean, default=False)
    protocol_errors: Mapped[list] = mapped_column(JSONB, default=list)
    last_validated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    lock_version: Mapped[int] = mapped_column(Integer, default=0)

    skill: Mapped["Skill"] = relationship(
        back_populates="versions", foreign_keys=[skill_id]
    )


class AgentCategory(Base):
    __tablename__ = "agent_categories"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class AgentPlatform(Base):
    __tablename__ = "agent_platforms"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(64), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class Agent(Base):
    __tablename__ = "agents"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    icon: Mapped[str] = mapped_column(String(20), default="")
    icon_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    platform: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(50), default="general")
    business_scenario_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.business_scenarios.id", ondelete="SET NULL"),
        nullable=True,
    )
    department_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.departments.id", ondelete="SET NULL"),
        nullable=True,
    )
    project_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.projects.id", ondelete="SET NULL"),
        nullable=True,
    )
    cost_attribution: Mapped[str] = mapped_column(String(20), default="owner")
    ai_key_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.ai_keys.id", ondelete="SET NULL"), nullable=True
    )
    chat_url: Mapped[str] = mapped_column(String(500), default="")
    external_id: Mapped[str] = mapped_column(String(100), default="")
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    visibility_type: Mapped[str] = mapped_column(String(20), default="all")
    visible_department_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.departments.id", ondelete="SET NULL"),
        nullable=True,
    )
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(20), default="online")
    user_count: Mapped[int] = mapped_column(Integer, default=0)
    call_count: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class AgentUsageLog(Base):
    __tablename__ = "agent_usage_logs"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    agent_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.agents.id", ondelete="CASCADE")
    )
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL")
    )
    session_id: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AdminAuditLog(Base):
    __tablename__ = "admin_audit_logs"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    username: Mapped[str] = mapped_column(String(64), nullable=False)
    identity_type: Mapped[str] = mapped_column(String(16), default="user")
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    action: Mapped[str] = mapped_column(String(200), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(500), default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    request_summary: Mapped[str] = mapped_column(Text, default="")
    request_id: Mapped[str] = mapped_column(String(64), default="")
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_records"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_code: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    response_body: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class StorageDeletionCompensation(Base):
    __tablename__ = "storage_deletion_compensations"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    retries: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ExportTask(Base):
    __tablename__ = "export_tasks"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    task_name: Mapped[str] = mapped_column(String(200), nullable=False)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    export_type: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    celery_task_id: Mapped[str] = mapped_column(String(100), default="")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    retry_of_task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    params: Mapped[dict] = mapped_column(JSONB, default=dict)
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    file_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_by_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_by_name: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    canceled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ApiKey(Base):
    __tablename__ = "api_keys"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    key_prefix: Mapped[str] = mapped_column(String(12), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    key_encrypted: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )
    expires_at: Mapped[datetime | None] = mapped_column(nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(nullable=True)


class CostSummaryDaily(Base):
    __tablename__ = "cost_summary_daily"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    summary_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    ai_key_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    department_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    project_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    provider_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    server_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cost_type: Mapped[str] = mapped_column(String(20), nullable=False)
    key_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    total_requests: Mapped[int] = mapped_column(Integer, default=0)
    successful_requests: Mapped[int] = mapped_column(Integer, default=0)
    failed_requests: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    cache_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    cache_creation_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    reasoning_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    external_cost: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=0)
    internal_cost: Mapped[Decimal] = mapped_column(Numeric(14, 6), default=0)
    total_duration_ms: Mapped[int] = mapped_column(BigInteger, default=0)
    last_aggregated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class EfficiencyReport(Base):
    __tablename__ = "efficiency_reports"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    report_type: Mapped[str] = mapped_column(String(20), nullable=False)
    period_start: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    filters: Mapped[dict] = mapped_column(JSONB, default=dict)
    model_used: Mapped[str | None] = mapped_column(String(128), nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    content_md: Mapped[str] = mapped_column(Text, default="")
    suggestions: Mapped[list] = mapped_column(JSONB, default=list)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    generation_cost: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0)
    generation_duration_ms: Mapped[int] = mapped_column(Integer, default=0)


class EfficiencySuggestion(Base):
    __tablename__ = "efficiency_suggestions"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    report_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.efficiency_reports.id", ondelete="CASCADE")
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[str] = mapped_column(String(20), nullable=False)
    expected_impact: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    celery_task_id: Mapped[str] = mapped_column(String(100), default="")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    retry_of_task_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status_note: Mapped[str] = mapped_column(Text, default="")
    status_updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id"), nullable=True
    )
    status_updated_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class CustomEntityType(Base):
    """自定义实体类型定义表"""

    __tablename__ = "custom_entity_types"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    type_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    icon: Mapped[str] = mapped_column(String(20), default="🧩")
    schema_definition: Mapped[dict] = mapped_column(JSONB, default=dict)
    searchable_fields: Mapped[list] = mapped_column(JSONB, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    entities: Mapped[list["CustomEntity"]] = relationship(
        back_populates="type_def", lazy="selectin", passive_deletes=True
    )


class CustomEntity(Base):
    """自定义实体实例表"""

    __tablename__ = "custom_entities"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    type_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.custom_entity_types.id", ondelete="CASCADE")
    )
    type_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    data: Mapped[dict] = mapped_column(JSONB, default=dict)
    content_text: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_published: Mapped[bool] = mapped_column(Boolean, default=False)
    visibility_type: Mapped[str] = mapped_column(String(20), default="all")
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )

    type_def: Mapped["CustomEntityType"] = relationship(
        back_populates="entities", lazy="selectin"
    )


class DocUploadRecord(Base):
    __tablename__ = "doc_upload_records"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    library: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[str] = mapped_column(String(200), default="")
    file_name: Mapped[str] = mapped_column(String(500), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, default=0)
    content_type: Mapped[str] = mapped_column(String(100), default="text/plain")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    extracted_content: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CrawlTask(Base):
    __tablename__ = "crawl_tasks"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[str] = mapped_column(String(100), nullable=False)
    library: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[str] = mapped_column(String(200), default="")
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    paused_from: Mapped[str | None] = mapped_column(
        String(20), nullable=True, default=None
    )
    pages_total: Mapped[int] = mapped_column(Integer, default=0)
    pages_crawled: Mapped[int] = mapped_column(Integer, default=0)
    current_url: Mapped[str] = mapped_column(Text, default="")
    pages_ingested: Mapped[int] = mapped_column(Integer, default=0)
    pages_backfilled: Mapped[int] = mapped_column(Integer, default=0)
    pages_empty: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    scraper_options: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    auto_ingest: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    pages: Mapped[list["CrawledPage"]] = relationship(
        back_populates="crawl_task", lazy="selectin", passive_deletes=True
    )


class CrawledPage(Base):
    __tablename__ = "crawled_pages"
    __table_args__ = (
        UniqueConstraint("crawl_task_id", "url"),
        {"schema": "aihelms"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    crawl_task_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("aihelms.crawl_tasks.id", ondelete="CASCADE")
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(String(500), default="")
    source_content_type: Mapped[str] = mapped_column(String(100), default="")
    content_type: Mapped[str] = mapped_column(String(100), default="")
    text_content: Mapped[str] = mapped_column(Text, default="")
    links: Mapped[list] = mapped_column(ARRAY(String), default=list)
    chunks: Mapped[list] = mapped_column(JSONB, default=list)
    depth: Mapped[int] = mapped_column(Integer, default=0)
    etag: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_modified: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ingest_status: Mapped[str] = mapped_column(String(20), default="pending")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    crawl_task: Mapped["CrawlTask"] = relationship(back_populates="pages")


class DocumentLibrary(Base):
    __tablename__ = "document_libraries"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="")
    document_count: Mapped[int] = mapped_column(Integer, default=0)
    total_chunks: Mapped[int] = mapped_column(Integer, default=0)
    source_url: Mapped[str] = mapped_column(Text, default="")
    active_version: Mapped[str] = mapped_column(String(200), default="")
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    title: Mapped[str] = mapped_column(String(500), default="")
    content: Mapped[str] = mapped_column(Text, default="")
    library: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[str] = mapped_column(String(200), default="")
    source_type: Mapped[str] = mapped_column(String(20), nullable=False)
    source_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    ingest_status: Mapped[str] = mapped_column(String(20), default="pending")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    error_message: Mapped[str] = mapped_column(Text, default="")
    ingest_url: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())
    metadata_: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)


class DocumentApiSpec(Base):
    """AI 接口提取任务（异步）：queued/running/completed/failed。"""

    __tablename__ = "document_api_specs"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    spec_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    document_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(32), default="queued")
    model_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.models.id", ondelete="SET NULL"), nullable=True
    )
    model_name: Mapped[str] = mapped_column(String(200), default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    endpoint_count: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    raw_output: Mapped[dict] = mapped_column(JSONB, default=dict)
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DocumentApiEndpoint(Base):
    """结构化接口（source of truth）：method/path 等核心字段独立列。"""

    __tablename__ = "document_api_endpoints"
    __table_args__ = (
        UniqueConstraint(
            "document_id",
            "method",
            "path",
            name="uq_document_api_endpoints_doc_method_path",
        ),
        {"schema": "aihelms"},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    document_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    summary: Mapped[str] = mapped_column(String(500), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    operation_id: Mapped[str] = mapped_column(String(200), default="")
    tags: Mapped[list] = mapped_column(JSONB, default=list)
    category: Mapped[str] = mapped_column(String(200), default="")
    parameters: Mapped[list] = mapped_column(JSONB, default=list)
    request_body: Mapped[dict] = mapped_column(JSONB, default=dict)
    responses: Mapped[dict] = mapped_column(JSONB, default=dict)
    base_url: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DocumentApiBatchJob(Base):
    """库级批量接口提取任务(异步):queued/running/completed/failed。

    顺序处理库内每个 ingested 文档(复用单文档提取逻辑),聚合计数进度。
    library 为弱关联库名(同 Document.library)。
    """

    __tablename__ = "document_api_batch_jobs"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    library: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued")
    model_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.models.id", ondelete="SET NULL"), nullable=True
    )
    model_name: Mapped[str] = mapped_column(String(200), default="")
    total_documents: Mapped[int] = mapped_column(Integer, default=0)
    completed_documents: Mapped[int] = mapped_column(Integer, default=0)
    failed_documents: Mapped[int] = mapped_column(Integer, default=0)
    skipped_documents: Mapped[int] = mapped_column(Integer, default=0)
    total_endpoints: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DocumentApiCategoryJob(Base):
    """库级 AI 接口分类任务(异步):queued/running/completed/failed。

    AI 读库内全部已提取 endpoints,按业务模块/资源域统一归类,回写
    DocumentApiEndpoint.category。categories 为最终产出的分类名清单。
    """

    __tablename__ = "document_api_category_jobs"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    job_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    library: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued")
    model_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.models.id", ondelete="SET NULL"), nullable=True
    )
    model_name: Mapped[str] = mapped_column(String(200), default="")
    endpoint_count: Mapped[int] = mapped_column(Integer, default=0)
    category_count: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    categories: Mapped[list] = mapped_column(JSONB, default=list)
    raw_output: Mapped[dict] = mapped_column(JSONB, default=dict)
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PublishReview(Base):
    __tablename__ = "publish_reviews"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    requested_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), default="pending")
    review_notes: Mapped[str] = mapped_column(Text, default="")
    reviewed_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PublishSettings(Base):
    __tablename__ = "publish_settings"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    publish_review_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class PlatformSettings(Base):
    """平台级设置单例（id 固定为 1）。

    default_model_id：平台 LLM 调用（文档搜索 AI 总结等）默认模型，被
    services/platform_settings_service.resolve_default_model 解析为 LiteLLM 模型名。
    default_key_*：新用户自动创建个人主 Key 时的默认预算/限流，被
    resolve_default_key_config 解析后应用于 create_personal_main_key。
    """

    __tablename__ = "platform_settings"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    default_model_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.models.id", ondelete="SET NULL"),
        nullable=True,
    )
    default_key_budget_limit: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 4), nullable=True
    )
    default_key_budget_hard_limit: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    default_key_budget_duration: Mapped[str | None] = mapped_column(
        String(10), nullable=True
    )
    default_key_rate_limit_mode: Mapped[str] = mapped_column(
        String(10), nullable=False, default="none"
    )
    default_key_tpm_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_key_rpm_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_key_max_parallel_requests: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("aihelms.users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# ─── P1 授权中心 ─────────────────────────────────────────────────────────────


class McpGrant(Base):
    """授权矩阵：主体（人/部门/角色/公共）× 目标（server/toolset）× effect。"""

    __tablename__ = "mcp_grants"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_type: Mapped[str] = mapped_column(String(20), nullable=False)
    subject_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    effect: Mapped[str] = mapped_column(String(10), default="allow")
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    granted_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class McpToolset(Base):
    """跨 server 的工具束（如「采购只读」「仓库只读」）。"""

    __tablename__ = "mcp_toolsets"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    items: Mapped[list] = mapped_column(JSONB, default=list)
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )


class McpSyncState(Base):
    """每把 key 的编译/下发状态：幂等判断 + 漂移可见。"""

    __tablename__ = "mcp_sync_state"
    __table_args__ = {"schema": "aihelms"}

    ai_key_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.ai_keys.id", ondelete="CASCADE"),
        primary_key=True,
    )
    input_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    applied_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class McpPolicyVersion(Base):
    """策略版本：每次授权变更递增，供决策日志与缓存失效比对。"""

    __tablename__ = "mcp_policy_versions"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    version: Mapped[int] = mapped_column(BigInteger, nullable=False)
    changed_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    change_summary: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


# ─── P2 身份与委托 ───────────────────────────────────────────────────────────


class ServiceAccount(Base):
    """机器身份：机器人/任务/智能体自身。令牌只存 sha256，明文仅在签发时返回一次。"""

    __tablename__ = "service_accounts"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), default="bot")
    description: Mapped[str] = mapped_column(Text, default="")
    owner_user_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    token_prefix: Mapped[str] = mapped_column(String(32), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active")
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DelegationGrant(Base):
    """用户授权某个服务账号在目标（server / toolset）上代表自己。"""

    __tablename__ = "delegation_grants"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    service_account_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("aihelms.service_accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    target_type: Mapped[str] = mapped_column(String(20), default="toolset")
    target_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    granted_via: Mapped[str] = mapped_column(String(32), default="manual")
    granted_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AuthzDecisionLog(Base):
    """PDP 决策日志：只记标识与判定，不记工具入参/业务返回体。"""

    __tablename__ = "authz_decision_logs"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_type: Mapped[str] = mapped_column(String(20), nullable=False)
    subject_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    actor_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    actor_service_account_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    server_name: Mapped[str] = mapped_column(String(128), nullable=False)
    tool_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    tool_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    decision: Mapped[str] = mapped_column(String(10), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    policy_version: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class CredentialExchangeLog(Base):
    """Token Broker 换票审计：只记主体/目标/结果码，**不记票**。"""

    __tablename__ = "credential_exchange_logs"
    __table_args__ = {"schema": "aihelms"}

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_type: Mapped[str] = mapped_column(String(20), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    target: Mapped[str] = mapped_column(String(64), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    result: Mapped[str] = mapped_column(String(10), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    cached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    expires_in: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # P2-F7：与 authz_decision_logs 同一个 trace id，供审计视图串链路
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
