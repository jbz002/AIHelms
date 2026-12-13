# BUG：管理端删除用户 500——ORM 把 user_departments.user_id 置 NULL 撞非空约束

## 现象

2026-12-13 线上（2.10，容器 `aihelms-app`）清理 7 个测试账号，逐个调管理端「删除用户」接口全部 500，最后只能绕过接口用 SQL 事务手删。

本地用同一入口复现（`DELETE /api/v1/users/{id}`，目标用户带 1 个部门 + 1 个角色）：

```
sqlalchemy.exc.IntegrityError: (asyncpg.exceptions.NotNullViolationError)
null value in column "user_id" of relation "user_departments" violates not-null constraint
[SQL: UPDATE aihelms.user_departments SET user_id=$1::BIGINT WHERE aihelms.user_departments.id = $2::BIGINT]
[parameters: (None, 192)]
```

注意发出去的是 **UPDATE ... SET user_id=NULL**，不是 DELETE——数据库侧的 `ON DELETE CASCADE` 根本没轮到。

## 根因

`apps/models/db.py` 里 `User.roles / User.departments / User.projects` 三个关系只配了 `passive_deletes=True`，没有 delete 级联：

```python
roles: Mapped[list["UserRole"]] = relationship(
    back_populates="user", lazy="selectin", passive_deletes=True
)
```

SQLAlchemy 的 `passive_deletes=True` 语义是「**不额外加载**未加载的子对象，交给数据库 FK 处理」，但**已经加载进 Session 的子对象仍走 ORM 级联**；关系上又没有 `cascade="delete"`，ORM 只能按默认行为把子表外键置 NULL。而 `lazy="selectin"` 意味着 `find_user_by_id()` 一取用户就把三个关联集合全部加载了——于是 `session.delete(user)` 先发 `UPDATE user_departments SET user_id=NULL`，撞 `user_id NOT NULL`，再往上抛成 500。

`user_roles`、`user_projects` 是同一个模式，同样会炸（本次复现中 `user_roles` 只是排在 `user_departments` 之后没轮到）。

数据库本身没有问题：`docker/db/init.sql` 自 `d573b29`（组织架构重构）起三张关联表的 `user_id` 都是 `NOT NULL REFERENCES aihelms.users(id) ON DELETE CASCADE`。

## 影响

- 管理端 `DELETE /api/v1/users/{id}` 与内嵌管理员 MCP `admin_delete_user` 对所有「有部门 / 角色 / 项目关联」的用户恒 500；
- 无关联的用户可删，所以问题只在真实组织数据上暴露；
- 删不掉只能绕过接口手写 SQL，绕过后平台与 LiteLLM 的 Key 禁用逻辑也不会执行。

## 修复

`apps/models/db.py` 给 `User.roles / departments / projects` 补 `cascade="all, delete-orphan"`（与仓库内 `McpServer.versions`、`Skill.versions` 的写法一致）：

```python
roles: Mapped[list["UserRole"]] = relationship(
    back_populates="user",
    lazy="selectin",
    passive_deletes=True,
    cascade="all, delete-orphan",
)
```

删除用户时 ORM 对已加载的关联行直接发 DELETE，不再置 NULL；未加载的子对象仍由数据库 `ON DELETE CASCADE` 兜底。

**不需要迁移**：外键与约束没有变化，也不新增/修改表结构。历史库若曾被旧版 `init.sql` 建过（无 CASCADE），本次修复同样有效——因为关联行在 `find_user_by_id` 时必然已加载，由 ORM 显式删除。

## 验证

新增 `apps/tests/test_user_delete_cascade.py`（接口层，走 `httpx.ASGITransport` + 真实开发库）：

1. 带部门 + 角色 + 项目 + 个人 Key 的用户删除成功，三张关联表行清零，旁观用户及其部门关联不受影响；
2. 无任何关联的用户仍能正常删除；
3. 删除不存在的用户返回 404「用户不存在」而不是 500；
4. 本人创建的 Key 命中既有资源引用检查返回 409（锁定现语义，非本 bug）。

修复前跑第 1 例必现 `NotNullViolationError`，修复后 4 例全绿。

本地实测（`uvicorn main:app --port 8100` + 真实 HTTP）：

```
DELETE /api/v1/users/1113 → 200 {"code":200,"message":"用户删除成功"}
DELETE /api/v1/users/2000000000 → 404 {"code":404,"message":"用户不存在"}
DB: users / user_departments / user_roles 计数均为 0
```

角色/部门替换流程（`update_user_roles` / `update_user_departments`）加级联后回归正常。

## 未改动的关联语义（仅记录）

- **个人 Key**：`ai_keys.created_by` 的 FK 是 NO ACTION，所以删除前会先做资源引用检查；用户本人创建的 Key（含自动建的个人主 Key，`created_by = user_id`）会让删除返回 409「该用户创建了 AI Key，请先转移资源所有权后再删除」。个人 Key 无法转移，等于此类用户当前删不掉——属既有产品语义，本次未改。
- **孤儿 Key**：删除成功后 `ai_keys` 行仍保留（`owner_id` 无外键），按既有逻辑只被置为 `is_active=false`（LiteLLM 侧预算置 0），不随用户删除。是否要一并清理需产品确认。
- **LiteLLM 用户/令牌**：`litellm_client.delete_user()` 已实现但**从未被调用**；删除用户不会联动删 LiteLLM 的 `aihelms_user_<id>` 用户及其令牌。线上残留的 `aihelms_user_60..63` 与此一致——是「平台只删本地、LiteLLM 侧留存」的现状，不是本次 bug。
- **另一处会 500 的删除阻断（已实测，未改）**：`efficiency_reports.created_by` 外键是 NO ACTION，而 `resource_checks` 只覆盖 ApiKey/AiKey/McpServer/Skill/Agent。用户生成过效能分析报告（`POST /api/v1/efficiency/reports` 任意登录用户可调）后再删除，会在 DELETE users 时抛 `efficiency_reports_created_by_fkey` 外键冲突 500。修法二选一：加进 `resource_checks` 返回 409 引导转移，或按仓库历史字段惯例把该列改成 `ON DELETE SET NULL`（保留报表、丢归属）——需要产品定夺，本次未动。

## 上线方式

生产 `aihelms` 服务是**镜像构建 + 容器重建**，没有代码 bind mount（`docker-compose.prod.yml` 的 `aihelms` 只声明 `build`/`image`）。Python 改动必须重建镜像：

```bash
bash dev/deploy-prod.sh        # tar over ssh 同步源码 → buildx build aihelms:prod → compose up -d --force-recreate aihelms
```

不涉及 nginx / openresty 模板，无需带参数。无迁移，重建即生效。

## 发版与线上验证（2026-12-13）

### 提交

- 提交号：`ae5dea4` `fix(user): 删除用户时级联清理角色/部门/项目关联，修复 500`
- 已推送 GitHub fork：`git push origin main`（本机 git 走的 127.0.0.1:7890 代理 TLS 握手失败，本次用 `git -c http.proxy= -c https.proxy= push origin main` 直连完成）

### 发版

- 时间：2026-12-13 21:15 +0800，命令 `bash dev/deploy-prod.sh`（tar over ssh → buildx build → `compose up -d --force-recreate aihelms`），无迁移、未动 nginx / openresty
- 镜像（前）：`aihelms:prod` = `b3c1c3364f60`（2026-12-12 10:07:19），已打回滚标签 `aihelms:rollback-20261213-userdelete`
- 镜像（后）：`aihelms:prod` = `bf69951c4d87`（2026-12-13 21:15:08）
- 数据库备份：`/home/ai/backups/pre-user-delete-cascade-20261213.dump`（689 MB，`pg_restore --list` 校验 158 个 TABLE DATA / 1267 TOC）

### 验证结果

| 项 | 结果 |
|---|---|
| `GET /api/health`（30720） | 200 |
| 未认证 `GET /api/v1/users` | 401 |
| 管理 JWT `GET /api/v1/users` | 200，`total=49` |
| LiteLLM readiness（30711 `/health/readiness`） | 200 |
| 镜像内新代码 | `/app/apps/models/db.py` 可见 5 处 `cascade="all, delete-orphan"`（3 处本次新增 + 2 处既有） |
| nginx 30700 / openresty 30710 | 200 / 401（未带凭证，符合预期） |
| 发版后容器日志 | 无 error / exception / 500 |

### 临时用户端到端（未动任何真实用户）

1. 管理接口 `POST /api/v1/users` 创建 `tmp_del_check_20261213`（id=81，display_name `tmp_del_check 20261213`），挂 1 个部门；创建成功（200），用户总数 49 → 50
2. 创建接口按既有的 `provision_user_resources` 自动建了 LiteLLM 用户 `aihelms_user_81` 与个人主 Key（id=72）——本次验证不需要，先用 `DELETE /api/v1/ai-keys/72` 删掉（200），避免命中「本人创建 AI Key」的既有 409 检查
3. `PUT /api/v1/users/81/roles` 首次误挂 `admin` 角色（role_id=2），删除返回 409「不能删除管理员账户」（符合既有语义）；改挂 `user` 角色（role_id=4）后 `is_admin=false`
4. `DELETE /api/v1/users/81` → **200「用户删除成功」**
5. 复核：用户总数回到 **49**；`users` / `user_departments` / `user_roles` / `user_projects` / `ai_keys`(owner) 该用户相关行均为 0
6. 联动清理核对：`LiteLLM_UserTable(aihelms_user_81)` / `LiteLLM_VerificationToken(aihelms_user_81)` / `model_user_visibility` / `user_external_identities` 均 0 行，无残留

验证用的管理 JWT 只在容器内进程内签发使用，未落盘、未打印；临时脚本已删除。

### 遗留（本次未修）

- `ai_keys` 行不随用户删除（本次是先手动删掉临时 Key 才走通删除；真实用户仍受「本人创建的 Key」409 限制）
- `efficiency_reports.created_by` NO ACTION 外键仍会阻断删用户（另案）

### 回滚

```
ssh prod 'docker tag aihelms:rollback-20261213-userdelete aihelms:prod && cd /home/ai/aihelms/AIHelms && docker compose -p aihelms -f docker-compose.prod.yml up -d --force-recreate aihelms'
```
