---
name: aihub-integration
description: AIHelms 与外部平台的集成对接指南，覆盖两个相反方向。方向一（取身份）：其他子应用或 AI Hub 平台自身持用户维度凭证直连 AIHelms /integration/identity，拉取该用户的 AI 身份（LiteLLM key 明文 + 绑定的模型/MCP/Skill/Agent 资源）。方向二（做登录）：另一个平台作为 OpenID Connect 身份源（IdP），让用户从其平台登录后进入 AIHelms，含双方角色对齐、需提供的注册信息与 claim 契约、回调白名单、配置项与联调验收。当用户需要"登录后自动获取该用户在 AIHelms 的 AI key"、开发 AIHub→AIHelms 身份供给、AI Hub 个人资料页展示 key、排查 identity 401/403、了解凭证续期，或需要"作为身份源接入 AIHelms 登录"、"OIDC 对接 AIHelms"、"多平台登录"、"第二个平台登录 AIHelms"，或外部平台要在**不经 AI Hub** 的情况下按用户获取 AIHelms 的 key（信任方接入）时使用此 skill。
---

# AIHelms AI 身份集成对接（直连 + 自省验证）

> **先确认方向。** 本 skill 覆盖两个相反方向，端点、凭证、责任方完全不同：
>
> | 方向 | 你的角色 | 场景 | 位置 |
> |------|---------|------|------|
> | **方向一：取身份** | 调用方（子应用 / AI Hub 平台自身） | 用户已登录 AI Hub，你来 AIHelms 拉他的 key 与资源 | 下方正文 |
> | **方向二：做登录** | 身份提供方（IdP） | 用户从你的平台登录后进入 AIHelms | 文末「方向二」 |
> | **方向三：信任方取 key** | 外部平台（不走 AI Hub） | 你方签发用户短时 JWT，AIHelms 本地验签后把该用户的 key 给你 | 文末「方向三」 |
>
> 判断口径：**「你们的系统调用 AIHelms 拿用户资源」→ 方向一 / 方向三；「用户从你们平台登录进 AIHelms」→ 方向二。**
> 方向一与方向三的区别只是信任源：前者凭证由 AI Hub 签发并自省验证，后者由你方自己签发、AIHelms 用你的 JWKS 本地验签。

## 适用场景

| 调用方 | 场景 | 凭证 |
|--------|------|------|
| 其他子应用（如ai-assistant） | 用户登录后自动拉取其在 AIHelms 的 AI 身份（key 等），绑定个人模型调用，无需用户手动复制 key | 该用户的 AI Hub access_token（OAuth2 `/token` 换取） |
| AI Hub 平台自身 | 个人资料页等处展示该用户在本系统的 key 与资源绑定 | 用户代理 token（或用户 access_token），见下文专节 |

鉴权采用「直连 + 自省」：调用方持 **AI Hub 签发的用户维度凭证**直连 AIHelms，AIHelms 把凭证原样转发给 AI Hub `/api/v1/auth/introspect` 验证，凭返回的调用方身份放行。无共享密钥，验证与授权（应用间授权、访问白名单、调用日志）全部由 AI Hub 集中完成。

## 环境信息

| 环境 | AIHelms API 地址 | LiteLLM 调用地址（key 的实际使用端点） |
|------|-----------------|--------------------------------------|
| 公司内网（生产） | `http://131.131.2.10:30700/api/v1` | `http://131.131.2.10:30710/v1` |

## 整体流程

```
用户登录 AI Hub
   │
   ▼
调用方（子应用或 AI Hub 平台自身）持有该用户的凭证
   │
   ▼
GET /api/v1/integration/identity        ← 直连 AIHelms
Authorization: Bearer <用户维度凭证>
   │
   ▼
AIHelms：把 Bearer 原样转发 AI Hub 自省
   │  AI Hub 验证凭证 + 应用间授权 + 落调用日志
   ▼
200 {valid, caller_type:"user", user_id, app_roles}
   │  AIHelms 按 user_id（= AI Hub 用户 ID）定位本地用户
   │  用户首次出现自动建档并开通个人主 key
   ▼
返回该用户全量 AI 身份：personal / department / project 三组 key
   │
   ▼
调用方缓存身份，绑定 key；
用户实际调模型 = 拿 key 打 LiteLLM 调用地址
```

## AI Hub 平台自身集成（个人资料页展示场景）

AI Hub 个人资料页要展示"该用户在 AIHelms 的 key"，走**同一端点** `/api/v1/integration/identity`，只是凭证来源不同：

| 凭证 | introspect 结果 | 能否调 identity | 说明 |
|------|----------------|----------------|------|
| **用户代理 token**（AI Hub 为当前登录用户签发的短时 JWT） | `caller_type=user` + `user_id` | ✅ 推荐 | AI Hub 是凭证签发方，服务端渲染资料页时现签现用，无续期问题 |
| 用户 access_token（AI Hub 登录态的） | `caller_type=user` + `user_id` | ✅ 可用 | 30 分钟过期，过期走 `/auth/refresh` 续期后重试 |
| 平台 API Key（AI Hub 服务身份） | `caller_type=app`，`app_code="ai-hub"` | ❌ 403 | 个人数据必须用户维度凭证，服务态一律拒（防查任意用户） |

要点：

- **用户对齐零成本**：introspect 返回的 `user_id` 就是 AI Hub 用户 ID，AIHelms 据此定位本地用户；用户从未进过 AIHelms 也没关系，首次拉取自动建档并开通个人主 key。
- **无需配置应用间授权**：AI Hub 自身登录签发的用户 token 无应用归属，introspect 跳过 `allowed_target_apps` 校验（子应用调用才需要在「应用管理 → 可调用的应用」勾选 aihelms）。
- **资料页渲染建议**：`personal` 组是本人 key（主 key + 场景 key），`department` / `project` 组是部门/项目共享 key，可分组展示；key 明文建议脱敏显示（`sk-****xxxx`）+ 点击复制/揭示。
- **每次拉取双侧落审计**，可对账。资料页属低频访问，直接拉即可；要缓存建议 TTL ≥ 5 分钟。

## 端点详情

### GET /integration/identity — 拉取用户 AI 身份

```
GET /api/v1/integration/identity
Authorization: Bearer <用户维度的 AI Hub 凭证>
```

成功（200），`data` 为三组 key（该用户可用的全部身份）：

```json
{
  "code": 200,
  "message": "ok",
  "data": {
    "personal":    [ { "…": "个人主 key + 个人场景 key" } ],
    "department":  [ { "…": "所属部门 key（部门主/场景）" } ],
    "project":     [ { "…": "所属项目 key（项目主/场景）" } ]
  }
}
```

每个 key 对象的完整字段：

**key 本体**

| 字段 | 说明 |
|------|------|
| `id` | AIHelms 平台 key 记录 id（仅标识用，不是调 LiteLLM 的 key） |
| `litellm_key_id` | **可用的 key 明文**（`sk-` 开头），调 LiteLLM 时作 Bearer/Authorization。注意字段名带 `_id`，但值就是明文 key |
| `litellm_key_alias` | LiteLLM 侧别名（如 `user:zhangsan/main`） |
| `name` / `description` | key 的显示名与描述（展示用） |
| `key_type` | `personal_main` / `personal_scene` / `dept_main` / `dept_scene` / `project_main` / `project_scene` |
| `owner_type` / `owner_id` | 归属：`user` / `department` / `project` |
| `is_active` | 是否启用，false 的 key 不可用 |
| `tags` | 标签列表 |
| `scenario_id` | 场景 key 关联的业务场景 id（主 key 为 null） |

**资源绑定（该 key 下能用什么）**

| 字段 | 说明 |
|------|------|
| `models` | 可用**模型 id 字符串列表**（如 `["gpt-4o", "claude-sonnet-5"]`），即 LiteLLM 模型名，可直接展示、直接作 `model` 参数 |
| `skills` | 绑定的 Skill 平台内部 id 列表 |
| `mcps` | 绑定的 MCP Server 平台内部 id 列表 |
| `agents` | 绑定的智能体平台内部 id 列表 |

> **资源 id 说明**：`skills` / `mcps` / `agents` 返回的是 AIHelms 内部数字 id，跨系统无语义，仅用于判断"该 key 绑定了几个资源"；名称/图标级明细暂不随本接口提供。`models` 无此问题，直接展示。

**预算与限流**

| 字段 | 说明 |
|------|------|
| `budget_limit` / `budget_used` | 预算上限 / 已用（字符串十进制，平台内部结算价口径） |
| `budget_hard_limit` | 是否预算硬阻断（true 且用超即卡死 key） |
| `budget_duration` | 预算周期（`30d` 等） |
| `budget_scope` / `budget_models_total` / `budget_mcps_total` / `budget_models_per` / `budget_mcps_per` | 预算口径与分项额度 |
| `model_budgets` / `mcp_budgets` | 按模型 / 按 MCP 的分项预算映射 |
| `rate_limit_mode` / `tpm_limit` / `rpm_limit` / `max_parallel_requests` | 限流配置 |

**状态与时间**

| 字段 | 说明 |
|------|------|
| `expires_at` | key 过期时间（null 不过期） |
| `last_used_at` | 最近使用时间（可作"最近使用"展示） |
| `created_at` / `updated_at` | 创建 / 更新时间 |
| `created_by` | 创建人平台用户 id |

失败（统一格式 `{"code", "message", "data": null}`）：

| code | message | 含义 |
|------|---------|------|
| 401 | 缺少 AI Hub 凭证 | 未带 Bearer 头 |
| 401 | 凭证无效或无权限 | AI Hub 自省不通过（token 过期/无效/应用未授权） |
| 401 | 凭证验证服务不可用 | AI Hub 不可达（fail-closed） |
| 403 | 个人数据需用户凭证 | 用了服务态凭证（AppAPIKey / 平台 API Key）调个人接口 |
| 401 | 用户已禁用 | 凭证对应的用户在 AIHelms 被禁用 |

> **key 的实际使用**：最终客户端拿 `litellm_key_id` 调 LiteLLM 调用地址（见环境信息表），与 AIHelms API 无关。key 启停/预算/限流均在 AIHelms/LiteLLM 层生效——吊销在 AIHelms 一按即停。

## 调用方代码骨架

```python
import httpx

AIHELMS_BASE = "http://131.131.2.10:30700/api/v1"

def fetch_identity(user_token: str) -> dict:
    """user_token: 用户维度的 AI Hub 凭证
    （子应用：OAuth2 /token 换取的 access_token；AI Hub 自身：用户代理 token）"""
    resp = httpx.get(
        f"{AIHELMS_BASE}/integration/identity",
        headers={"Authorization": f"Bearer {user_token}"},
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()["data"]
```

要点：
- **凭证必须是用户维度**（`caller_type=user`），服务态凭证一律 403
- 子应用用的用户 access_token 30 分钟过期，按 AI Hub「无感续期」机制刷新；过期后 identity 返回 401，刷新重试即可
- 拉到的 `litellm_key_id` 是明文可用 key，按密钥同级保管，不落日志
- identity 结果可按用户短 TTL 缓存（如 5 分钟），key 变更频率低

## 联调自验 checklist

```bash
# ① 拿一个真实用户的 AI Hub access_token（OAuth2 /token 换取，或登录接口返回）
TOKEN=<access_token>

# ② 拉身份 —— 期望 200，data 含 personal/department/project 三组
curl -s "http://131.131.2.10:30700/api/v1/integration/identity" \
  -H "Authorization: Bearer $TOKEN"

# ③ 错凭证自查 —— 期望 401「凭证无效或无权限」
curl -s "http://131.131.2.10:30700/api/v1/integration/identity" \
  -H "Authorization: Bearer garbage"
```

> ② 401「凭证验证服务不可用」= AIHelms 到 AI Hub 网络不通，联系 AIHelms 侧排查。
> 401「凭证无效」多为 token 过期（30min）或跨实例 token（测试服/生产 AI Hub 不互认）。

## 错误排查决策树

**401「凭证无效或无权限」按序自查：**
1. token 是否过期（30 分钟）— 重新获取或续期
2. token 是否与 AI Hub 实例匹配 — 测试服与生产 AI Hub 的 token 不互认
3. AI Hub introspect 403「该应用未被授权调用目标应用」— 调用方子应用需在 AI Hub「应用管理 → 可调用的应用」勾选 aihelms（AI Hub 自身签发的用户 token 无此检查）
4. AI Hub introspect 403「无访问该应用的权限」— 用户不满足 aihelms 访问白名单（`required_permissions`）

**403「个人数据需用户凭证」**：用了服务态凭证（AppAPIKey / 平台 API Key），改用用户维度凭证。

---

# 方向二：作为身份源（IdP）接入 AIHelms 登录

> 本节与上面的「方向一」相反：**你方是身份提供方（IdP），用户从你方登录后进入 AIHelms。** 你不需要调用 AIHelms 的 API 来拉 key，也不会拿到任何用户的 key 明文。

## 角色对齐

| 角色 | 谁 | 职责 |
|------|----|------|
| **IdP / OP** | 你的平台 | 托管登录页、签发授权码与 ID Token、提供 JWKS |
| **RP** | AIHelms | 跳转你方登录、拿 code 换 token、验签、建本地会话 |

协议：**OpenID Connect 授权码模式（authorization code）+ PKCE（S256）**。

AIHelms 也支持 AI Hub 私有 OAuth2 登录，但那条链路写死 AI Hub 协议，**新平台不要照抄**；新接入一律走标准 OIDC。

## 你需要提供的信息

缺任何一项都无法接通。

### 1. 应用注册

| 项 | 说明 |
|----|------|
| `issuer` 或 discovery URL | 优先给 `https://<idp>/.well-known/openid-configuration` |
| `client_id` / `client_secret` | 在你方 IdP 为 AIHelms 注册一个应用后提供；secret 按密钥同级保管 |
| 回调地址白名单 | 见下方「你需要在 IdP 上登记」 |
| 支持的 scope | 至少 `openid profile email` |

### 2. 端点

标准 OIDC 给一个 discovery URL 即可，其余自动发现：

```
issuer / authorization_endpoint / token_endpoint
userinfo_endpoint / jwks_uri
end_session_endpoint（可选，AIHelms 当前未做单点登出）
```

### 3. 用户标识与字段契约

| 项 | 要求 |
|----|------|
| `sub` | **稳定、唯一、不复用**，不随改邮箱/改名变化；这是绑定主键 |
| 邮箱 | claim 名（默认 `email`）、是否唯一、是否已校验 |
| 用户名 / 显示名 | claim 名（默认 `preferred_username` / `name`） |
| 角色 | claim 名（默认 `roles`，部分 IdP 用 `groups`）与取值 |
| 管理员角色 | 哪个角色值代表 AIHelms 管理员 |
| 部门（可选） | 若提供，给出部门 id/名称口径；不提供则 AIHelms 侧不建部门 |

### 4. 安全材料

- JWKS 地址（默认从 discovery 取）与签名算法；AIHelms 不支持 HS* 对称签名
- ID Token 有效期
- **用户停用后已签发 token 是否立即失效**（AIHelms 只在登录时校验，不做实时同步）

### 5. 网络与联调

- AIHelms 到你方 IdP 的网络可达性（地址、端口、内网/自签证书）
- 测试环境 + 测试账号：普通用户、管理员、已停用用户各一个

## 你需要在 IdP 上登记

```
应用名称：AIHelms
授权方式：authorization code + PKCE (S256)
回调地址（必须精确匹配，含协议、端口、路径）：
  生产用户端：http://131.131.2.10:30700/auth/callback
  生产管理端：http://131.131.2.10:30700/admin/auth/callback
请求 scope：openid profile email
```

注意：生产回调是 **http + 内网 IP**。如果你方 IdP 强制 https、拒绝内网地址或要求域名，需提前确认，否则会在跳转阶段直接被拒。

## AIHelms 侧配置（由 AIHelms 维护者操作）

拿到上述信息后，在生产 `.env` 增加：

```bash
OIDC_DISPLAY_NAME=统一身份登录        # 登录页按钮文案
OIDC_ISSUER=https://<idp>
OIDC_DISCOVERY_URL=                   # 留空则用 {issuer}/.well-known/openid-configuration
OIDC_CLIENT_ID=<client_id>
OIDC_CLIENT_SECRET=<client_secret>
OIDC_SCOPES=openid profile email
OIDC_ROLES_CLAIM=roles
OIDC_ADMIN_ROLES=<管理员角色值,多个逗号分隔>
OIDC_USERNAME_CLAIM=preferred_username
OIDC_EMAIL_CLAIM=email
OIDC_NAME_CLAIM=name
```

改完 `.env` 必须重建容器（配置不热加载）：

```bash
bash dev/deploy-prod.sh
```

启用成功的判据：

```bash
curl -s http://131.131.2.10:30700/api/v1/auth/providers
# {"aihub":{"enabled":true},"oidc":{"enabled":true,"display_name":"统一身份登录"}}
```

登录页随之出现第二个按钮。

## AIHelms 如何映射用户

1. 按 `(provider="oidc", sub)` 查已绑定身份 → 复用本地用户；
2. 首次登录且 claims 有 `email` → 复用**同 email** 的已有本地账号（同一个人在 AI Hub / 你方平台各有一套身份时合并，不会拿到两份 key）；
3. 都没有 → 新建用户并绑定，自动开通个人主 key。

管理员：`OIDC_ADMIN_ROLES` 命中你方角色 claim 即 `is_admin=true`；细粒度权限仍由 AIHelms 本地 RBAC 分配。

## 联调验收 checklist

按序执行，每步都可判定：

1. 打开 `http://131.131.2.10:30700/login`，出现你方配置的按钮
2. 点击后跳到你方登录页，授权 URL 含 `state`、`nonce`、`code_challenge`、`code_challenge_method=S256`
3. 登录后回调到 `/auth/callback?code=...&state=...`
4. AIHelms 换 token、验签成功，进入用户端首页（`/`）
5. 同一个人在 AI Hub 已有 AIHelms 账号时，Email 一致则复用同一账号，不出现第二条用户记录
6. 管理员角色用户可进入 `/admin/`
7. 错误路径：重复使用同一个 `code` 或 `state`，应返回 401「登录状态已失效，请重新登录」

## 错误排查

| 现象 / 返回 | 原因 | 处理 |
|------------|------|------|
| 登录页没有你方按钮 | `OIDC_ISSUER` 或 `OIDC_CLIENT_ID` 未配 / 容器未重建 | 查 `/auth/providers` 的 `oidc.enabled` |
| 401「未启用 OpenID Connect 登录」 | 直接调了 OIDC 端点但 AIHelms 未启用 | 同上 |
| 401「登录状态已失效，请重新登录」 | `state` 超过 10 分钟、已被消费、或 Redis 中不存在 | 重新发起登录；不要刷新回调页 |
| 401「授权码无效或已过期」 | code 已用过、过期，或 `redirect_uri` 与换 token 时不一致 | 确认 IdP 侧登记的回调与请求完全一致 |
| 401「身份令牌校验失败」 | `iss`/`aud`/`exp`/`nonce` 不匹配，或签名验不过 | 检查 `OIDC_ISSUER` 与 IdP 实际 issuer 是否完全一致（含尾斜杠） |
| 401「身份源不可用」 | AIHelms 到你方 discovery/token/JWKS 不可达 | 查网络与证书；这是 fail-closed，不是配置错误 |
| 401「身份源签名算法不受支持」 | IdP 用了 HS256 等对称算法 | 改用 RS256 或 ES256 |
| 401「用户已禁用」 | 本地用户被停用 | AIHelms 侧管理员处理 |

## AIHelms 当前不提供的能力（对接前需知晓）

- **单点登出（SLO）**：用户在你方登出后，AIHelms 本地会话仍有效至过期（默认 24h）
- **用户停用的实时同步**：只在下次登录时校验，不做后台轮询
- **密码登录**：AIHelms 不允许无 SSO 的密码登录；两个身份源都不可用时无法登录（管理员需保留 break-glass 手段）
- **批量获取所有用户 key**：`/integration/identity` 只认用户维度凭证，服务态一律 403；本方向也拿不到任何用户 key

---

# 方向三：信任方接入（不走 AI Hub，按用户取 key）

> 适用于：**你方平台已有自己的登录体系，希望用户登录你方后，由你方服务端获取该用户的 AIHelms key，在你们系统内调用 AI 资源。** 你方不走 AI Hub，AIHelms 直接信任你方签发的用户令牌。

## 与方向一的区别

| | 方向一（AI Hub） | 方向三（信任方） |
|---|---|---|
| 凭证签发方 | AI Hub | **你方平台** |
| AIHelms 如何验证 | 把 Bearer 转发 AI Hub `/auth/introspect` | 用你方 **JWKS 本地验签** |
| 用户 ID 口径 | AI Hub `user_id` | 你方 `sub` |
| 网络依赖 | AIHelms ↔ AI Hub | AIHelms → 你方 JWKS（缓存 1 小时） |
| 端点 | `GET /api/v1/integration/identity`（同一个） | 同左 |

返回结构、字段含义与方向一完全一致，见上文「端点详情」。

## 你方需要实现什么

### 1. 签发用户令牌

用户在你方登录后，服务端为**该用户本人**签发一枚短时 JWT：

```json
{
  "iss": "https://your-platform.example.com",
  "aud": "aihelms",
  "sub": "你方用户的稳定唯一 ID",
  "email": "user@corp.com",
  "name": "张三",
  "iat": 1764300000,
  "exp": 1764300300
}
```

硬性要求：

| 项 | 要求 |
|----|------|
| `sub` | 必填，稳定唯一、不复用、不随改邮箱/改名变化 |
| `exp` | 必填，且**剩余有效期 ≤ 300 秒**（默认上限，可配）。超过直接 401「凭证有效期过长」 |
| `aud` | 必填，固定 `aihelms`（除非双方另行约定） |
| `iss` | 必填，与提供给 AIHelms 的 issuer 完全一致（含协议、域名、尾斜杠） |
| `email` | 强烈建议。首次登录时 AIHelms 用它把用户合并到已有本地账号，否则会新建一个空账号、拿不到原来的 key |
| 签名算法 | RS256 / ES256 等非对称算法；**不接受 HS256** |
| `kid` | 建议提供，JWKS 有多把 key 时必需 |

**必须是用户维度令牌。** 不允许用 client_credentials 之类的服务令牌代替——那等于用一个服务身份查所有人，AIHelms 会按无 `sub` 拒绝。

### 2. 提供 JWKS 公钥

给一个可被 AIHelms 访问的 HTTPS 地址，返回标准 JWKS：

```json
{"keys": [{"kty": "RSA", "kid": "k1", "use": "sig", "alg": "RS256", "n": "...", "e": "AQAB"}]}
```

AIHelms 会缓存 1 小时；密钥轮换时新旧 key 并存一段时间即可平滑过渡。

### 3. 提供以下注册信息

```
issuer：https://your-platform.example.com
audience：aihelms
JWKS URL：https://your-platform.example.com/.well-known/jwks.json
provider 标识：建议用平台短名（如 partner），用于 AIHelms 侧身份绑定与审计
```

## 调用方式

```bash
# 你方服务端为当前登录用户签一枚短时 JWT
TOKEN=<user-scoped-jwt>

curl -s "http://131.131.2.10:30700/api/v1/integration/identity" \
  -H "Authorization: Bearer $TOKEN"
```

Python：

```python
import httpx

AIHELMS_BASE = "http://131.131.2.10:30700/api/v1"

def fetch_identity(user_jwt: str) -> dict:
    resp = httpx.get(
        f"{AIHELMS_BASE}/integration/identity",
        headers={"Authorization": f"Bearer {user_jwt}"},
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json()["data"]  # personal / department / project
```

拿到 `litellm_key_id` 后，调模型仍走 LiteLLM：`http://131.131.2.10:30710/v1`。

## AIHelms 侧配置（由 AIHelms 维护者操作）

```bash
INTEGRATION_TRUST_PROVIDER=partner          # 外部身份 provider 标识
INTEGRATION_TRUST_ISSUER=https://your-platform.example.com
INTEGRATION_TRUST_AUDIENCE=aihelms
INTEGRATION_TRUST_JWKS_URL=https://your-platform.example.com/.well-known/jwks.json
INTEGRATION_TRUST_EMAIL_CLAIM=email
INTEGRATION_TRUST_MAX_TTL_SECONDS=300
```

配置后需重建容器。启用判据：调用端点时不再要求 AI Hub 凭证，带 `iss` 匹配的 JWT 即可。

## AIHelms 如何映射用户

1. 按 `(provider, sub)` 查已绑定身份 → 复用；
2. 首次调用且令牌有 `email` → 复用同 email 的本地账号（与 AI Hub 账号合并，拿到原有 key）；
3. 都没有 → 新建用户、自动开通个人主 key（首次可能为空，等平台建 key 规则生效）。

## 安全硬约束（会直接 403/401 的行为）

- ❌ 服务态令牌（无 `sub`）——401「凭证缺少用户标识」
- ❌ 长效令牌（> 300 秒）——401「凭证有效期过长」
- ❌ 用别人的 `sub` 冒充——这是你方内部治理问题，AIHelms 无法识别；请确保令牌只签给当前登录用户
- ❌ 试图批量获取所有人的 key——本通道一次只能拿一个用户，且必须是令牌 `sub` 对应的那个人
- ✅ 令牌只放内存/请求内，不落日志、不持久化

## 错误码

| code | message | 含义 |
|------|---------|------|
| 401 | 身份令牌校验失败 | 签名 / iss / aud / exp 不通过 |
| 401 | 凭证缺少用户标识 | 令牌没有 `sub`（服务态令牌） |
| 401 | 凭证缺少有效期 | 令牌没有 `exp` |
| 401 | 凭证有效期过长 | 剩余有效期 > `INTEGRATION_TRUST_MAX_TTL_SECONDS` |
| 401 | 身份源签名密钥不匹配 | JWKS 里找不到对应 `kid` |
| 401 | 身份源不可用 | AIHelms 拉不到你方 JWKS（网络/证书） |
| 401 | 用户已禁用 | 本地用户被停用 |
| 403 | 个人数据需用户凭证 | 走了 AI Hub 通道且是服务态凭证 |

## 联调 checklist

1. 用测试用户签一枚 5 分钟内的 JWT，调 `/integration/identity` → 200，三组 key 结构完整
2. 同一用户再次调用 → 命中同一本地账号（key 不变、不新建用户）
3. 该用户此前通过 AI Hub 登录过 → 返回的是同一个人的 key（email 合并生效）
4. 把 `exp` 改成 1 小时后 → 401「凭证有效期过长」
5. 去掉 `sub` → 401「凭证缺少用户标识」
6. 用另一把私钥签名 → 401「身份令牌校验失败」
7. 检查 AIHelms 管理员日志「集成拉取用户 AI 身份」，`detail.provider` 为约定的 provider 标识

## 与方向二的选择

| 你的目标 | 用哪个 |
|---|---|
| 用户从你方登录后，**进入 AIHelms 界面**使用 | 方向二（OIDC 登录） |
| 用户从你方登录后，**在你方系统内**调 AI，需要该用户的 key | 方向三（信任方） |
| 两者都要 | 两个都配：OIDC 负责进 AIHelms，信任方负责在你方内部取 key，同一邮箱的用户会自动合并为同一账号 |
