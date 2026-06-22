# Jlmlh Agent Webchat

> 自托管的多 LLM Web Chat 平台 —— FastAPI + LangGraph + Next.js 14

支持 OpenAI / Anthropic（含第三方 Anthropic 兼容代理）、MCP 工具协议、多 Agent 形态（通用模板 / 可嵌入第三方 Widget）、流式对话、管理员后台一站式配置、内置限流防护。Agent 编排基于 LangGraph 自建 StateGraph（带 max_steps / 工具去重 / 错误预算 / token 累加），LLM provider 走 LangChain。

---

## 截图

### 智能体执行流：规划 → 工具调用 → 答案

![Agent 执行流](docs/screenshots/agent-execution-flow.png)

问"长沙天气怎么样"——系统先规划工具、LLM 决策、工具去重，再执行 `XingYuWeather` MCP 工具，最后综合输出。

### 多日天气预报（含温馨提示）

![聊天结果](docs/screenshots/chat-weather-result.png)

3 天预报逐日展开：白天 / 夜间天气、最高最低气温、湿度、风向风力、降水量，附驾车出行提示。

### 管理后台：Agent / LLM / MCP 全栈可视化配置

![管理后台](docs/screenshots/admin-agent-config.png)

可视化配置 root agent 的 LLM 源、关联 MCP 工具、查看 system prompt。

### 使用用例：Widget 嵌入第三方站点

![Widget 嵌入](docs/screenshots/image.png)

把"客服2" widget 嵌到任意第三方网页,访客直接问"北京天气怎么样"——同样走 LangGraph agent 编排 + MCP 工具调用,token 鉴权、Shadow DOM 样式隔离,跟站内 chat 共享同一份 agent 能力。

---

## 核心特性

- **多 LLM 接入** — OpenAI / Anthropic，可加权重路由；API Key 通过 Fernet 加密落库
- **多 Agent 形态** — 通用 Agent 模板 + 可嵌入第三方站点的 Widget Agent（独立 slug / 公开开关）
- **MCP 工具协议** — 天气、知识库等工具通过 MCP server 接入，运行时热加载
- **流式对话 (SSE)** — 打字机式 60 字/秒渲染；工具调用阶段实时展示
- **限流防护** — 用户 / 访客 / IP 分桶，Redis 后端；nginx DDoS 兜底
- **管理员后台** — Agent / LLM 源 / MCP 服务器 / 知识库 / Widget / 限流 / 对话记录 一站式配置
- **多入口** — 站内 chat、公开分享链接（`/share/<slug>`）、第三方嵌入 widget（独立 token 鉴权）

---

## 适合的智能体服务

从代码能力反推，本项目最适合以下 6 类业务场景；反之，**复杂多 Agent 协同、节点式工作流、模型训练/微调、高频实时控制**不在本项目领域——上对应专用框架。

| # | 场景 | 契合度 | 关键理由 |
|---|---|---|---|
| 1 | 客服 / 售前售后助手 | ★★★★★ | widget 嵌入 + token 隔离 + 限流防刷 + admin 一站式管理，直接命中 |
| 2 | 企业知识库问答 / 内部 RAG | ★★★★★ | 已有 `search_knowledge_base` MCP 工具 + 外部 RAG 接入 |
| 3 | 公开知识服务 / 行业 FAQ | ★★★★ | 公开分享链接 + SSE 流式 + 移动 widget，加免责声明即可上线 |
| 4 | 垂类业务助手 | ★★★★ | 加 1–2 个 MCP 工具（订单 / 库存 / CRM）就是业务助手，把对话变转化漏斗 |
| 5 | 内容创作 / 营销文案 | ★★★ | 单轮 + 工具调用生成多模态内容；短板：长上下文 / 版本管理弱 |
| 6 | 个人 / 团队效率助手 | ★★★ | widget 嵌内网 / Notion / 浏览器插件；短板：跟外部系统深度集成需自写 MCP server |

**反例**（不要硬上）：

- ❌ 复杂业务流程审批（节点 / 并行 / 回退） → 上工作流引擎
- ❌ 金融 / 医疗高合规决策 → 专业系统 + 人工审核
- ❌ 多角色 Agent 协作（销售 Agent + 技术 Agent 谈判） → AutoGen / CrewAI 类框架
- ❌ 实时性敏感（交易撮合、毫秒级响应） → 专门的低延迟系统

### 为什么是 Harness（本项目），不是工作流也不是纯 Agent 框架

- **工作流（Dify / Coze / n8n）** 强在"流程已定，严格按图走"——客服、审批、批量任务很合适；但**用户提问开放、跨系统、路径不定**时画流程图会爆炸，新场景要重画，嵌入外部网站也麻烦。
- **纯 Agent 框架（LangGraph / AutoGen）** 给开发者写循环用，**UI / 鉴权 / 限流 / 加密 / 管理后台 / 多入口分发都得自己搭**，上线成本极高。
- **Harness 模式（本项目）** = "agent 自规划 + 一整套生产化壳子"。agent 自主决定下一步调哪个工具、要不要反思；工具不够 / 失败了就重规划。同时自带 UI、admin、限流、API key 加密、widget 嵌入、公开分享链接——直接上线。

| 痛点 | 工作流 | 纯 Agent 框架 | **本项目（Harness）** |
|---|---|---|---|
| 用户提问开放、路径不定 | ❌ 要为每种情况画流程图 | ✅ 自己写循环 | ✅ agent 自规划 + [`plan_node`](apps/api/app/agents/chat_agent.py) + 工具去重 + 错误预算 |
| 新工具接入 | ❌ 改图、重新发布 | ⚠️ 自己写 client | ✅ 接 MCP server 即可，agent 自动调度 |
| 嵌入第三方网站 | ❌ 集成成本高 | ❌ 没"嵌入"概念 | ✅ widget bundle + token 鉴权 + Shadow DOM |
| 上线需要的"壳子"（UI / 限流 / 加密 / admin） | ⚠️ 平台自带，但限流粗 | ❌ 全要自己写 | ✅ 全部开箱即用 |

**一句话**：工作流适合"流程已知"，纯框架适合"自己造平台"，Harness 适合"**直接上线一个能自规划的 chat + agent 产品**"。

---

## 技术栈

| 层 | 选型 |
|---|---|
| Backend | Python 3.12 · FastAPI · **LangGraph** (Agent StateGraph) · LangChain (LLM provider) · SQLAlchemy 2 (async) · Arq |
| Frontend | Next.js 14 · React 18 · TypeScript · Tailwind · shadcn/ui |
| 数据 | Postgres 16 + pgvector · Redis 7 |
| 部署 | Docker Compose · Nginx |

---

## 快速开始

```bash
# 1. 准备环境变量
cp .env.example .env
# 编辑 .env，至少填入:
#   ANTHROPIC_API_KEY 或 OPENAI_API_KEY
#   ADMIN_EMAIL / ADMIN_PASSWORD（首次启动自动创建管理员账号）
#   JWT_SECRET（32 字节随机字符串）

# 2. 启动全部 7 个服务（db / redis / api / worker / web / widget / nginx）
#    dev 覆盖层绑定挂载源码 + 热重载
docker compose -f docker/docker-compose.yml -f docker/docker-compose.dev.yml up

# 3. 浏览器打开
open http://localhost
# 用 .env 里的 ADMIN_EMAIL / ADMIN_PASSWORD 登录
```

首次启动会自动：

- 跑完 alembic 迁移（建表 + 种子）
- 按 env 里的 LLM 凭证 seed 一条 `{provider}-default` 源
- 若 `users` 表为空且 `ADMIN_EMAIL` + `ADMIN_PASSWORD` 都配置好，创建一个 `is_admin=true` 的管理员账号

**仅生产模式**（无源码挂载、无热重载）：

```bash
docker compose -f docker/docker-compose.yml up -d
```

---

## 架构概览

```
浏览器
  │
  ▼
nginx (:80)
  ├─ /         ──▶ web  (Next.js 14)
  ├─ /api/v1/  ──▶ api  (FastAPI · LangGraph agent · SSE)
  └─ /widget/  ──▶ widget bundle (Shadow DOM, 可嵌入第三方站点)
                    │
                    ├─ Postgres 16
                    │   ├─ 业务表（users / conversations / messages / ...）
                    │   ├─ LangGraph checkpointer（agent 状态）
                    │   └─ pgvector（知识库向量）
                    ├─ Redis 7
                    │   ├─ 限流计数
                    │   └─ Arq 任务队列
                    └─ 外部
                        ├─ LLM provider（OpenAI / Anthropic via 兼容代理）
                        └─ MCP servers（天气、知识库、...）
```

---

## 主要配置项

`.env` 关键字段（完整列表见 [.env.example](.env.example) 的中文注释）：

| 变量 | 说明 |
|---|---|
| `JWT_SECRET` | JWT 签名密钥，生产环境务必换成强随机 32 字节 |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | LLM provider 凭证；留空 = 禁用 |
| `ANTHROPIC_BASE_URL` | Anthropic 兼容代理地址（如自托管 / 第三方代理） |
| `ADMIN_EMAIL` / `ADMIN_PASSWORD` | 首次启动自动 seed 的管理员账号；仅 `users` 表空时生效 |
| `RATE_LIMIT_*` | 限流参数：用户 / 访客 / widget token / IP 各桶上限 |
| `KB_API_URL` / `KB_API_KEY` | 外部知识库 API（RAG），启用 `search_knowledge_base` 工具 |

---

## 开发命令

所有命令都通过 `docker compose`（base + dev 覆盖层）调度，根目录 [Makefile](Makefile) 提供了一组同名 wrapper：

```bash
# 启动 / 停止
docker compose -f docker/docker-compose.yml -f docker/docker-compose.dev.yml up
docker compose -f docker/docker-compose.yml -f docker/docker-compose.dev.yml down

# 仅 tail 日志
docker compose -f docker/docker-compose.yml -f docker/docker-compose.dev.yml logs -f --tail=100

# 应用 alembic 迁移
docker compose -f docker/docker-compose.yml -f docker/docker-compose.dev.yml run --rm api alembic upgrade head

# 后端测试
docker compose -f docker/docker-compose.yml -f docker/docker-compose.dev.yml run --rm api pytest -v

# 前端 / widget 测试
cd apps/web && pnpm test --run
cd apps/widget && pnpm test --run

# 重建镜像（依赖变更后）
docker compose -f docker/docker-compose.yml build
```

---

## 几个值得展开的设计

**Agent 编排：[自建 StateGraph](apps/api/app/agents/chat_agent.py) + Plan-and-Execute**。直接用 `create_react_agent` 在工具出错或多步推理时容易烧 token 来自循环。我们用 LangGraph 自己定义 StateGraph，显式编码四个边界——`max_steps` 步数预算、工具去重（LLM 反复调同一个 tool → 检测到后强制 final）、3 次错误预算强制 final、token 累加并随 SSE `done` 推送。再叠一个 [`plan_node`](apps/api/app/agents/chat_agent.py)：用专门的 planner LLM（可配成更便宜的小模型）先决定第一步用哪个工具，再让执行 LLM 实际调用——LLM 一次性规划在多工具场景下经常错配工具（"天气工具"用到"股票"上下文），先规划后执行降低错配率。

**生产化限流 + 凭证加密**。[rate_limit.py](apps/api/app/core/rate_limit.py) 做两层叠加 + 一个兜底——应用层每个 LLM 端点叠加身份桶（user / visitor / widget-token，紧）+ IP 桶（兜底、偏宽松）+ Redis **fail-open**（Redis 挂了放行，不让 chat 跟着挂）；nginx 层 `limit_req_zone 10r/s burst 30` + `limit_req_status 429` 防脚本 DDoS。[crypto.py](apps/api/app/core/crypto.py) Fernet 对称加密 `llm_sources.api_key_enc` 落 DB，admin UI 改 key 时加密，chat 时按需解密；前端永远拿不到明文 key，GET 接口只返回 `has_api_key: true/false`。

**默认管理员 + 关闭公开注册**：自托管 chat 项目最容易踩的坑是上线即被脚本注册刷爆。我们 [on-startup 自动 seed 默认管理员](apps/api/app/main.py)（仅 `users` 表空时生效，幂等），同时把前端 `/login` 上的注册入口隐藏——后端 `POST /auth/register` 端点保留供 admin 脚本批量建用户，但访客看不到入口。

---

## 目录结构

```
.
├── apps/
│   ├── api/        # FastAPI 后端 + LangGraph agent
│   ├── web/        # Next.js 14 前端
│   └── widget/     # Shadow-DOM 嵌入 bundle
├── packages/
│   └── shared-types/    # 前端 / 后端共享 TypeScript 类型
├── docker/         # Dockerfile + nginx 配置 + compose
├── docs/
│   └── screenshots/     # README 截图（唯一入 git 的 docs 内容）
└── Makefile
```

---

## 安全说明

- **关闭公开注册**：前端 `/login` 不再暴露注册入口；账号由管理员在 admin UI 创建或通过 env seed
- **API key 加密**：所有 LLM 凭证落库前 Fernet 加密（`llm_sources.api_key_enc`）
- **限流**：per-user 60/h / per-widget-token 600/h / per-IP 120/h；Redis 故障 fail-open（不让 chat 跟着挂）
- **nginx DDoS 兜底**：10 r/s + burst 30，超出返 429 而非 503
- **Widget 隔离**：bundle 内置 Shadow DOM，token 鉴权；泄露 token 也只暴露对应 agent

---

## 联系作者

![微信](docs/screenshots/04f432ef31bf7d267350f8dfd3fa7ed3.jpg)

扫一扫加微信,有问题直接沟通。

---

## 许可

MIT
