# 《面向 AI 时代的 Python 后端工程课》配套代码仓库

本仓库是《面向 AI 时代的 Python 后端工程课》的配套可运行源码仓。课程定位为面向 AI 写代码时代的 Python 后端复杂生产场景实战课，全套共 8 章 60 篇微信公众号纯图文。课程跳过零基础语法，按“前两章独立对照实验 + 第 3～8 章企业级单一主项目渐进演进”组织：前两章打通工程规范与异步并发底层机制，第 3～8 章围绕多租户 AI 服务中台与异步知识后端 `AI Service Hub` 逐步迭代至生产部署与排障压测。

## 关注公众号获取完整图文课程

全套 60 篇配套图文教程、生产事故排除推理过程、实验复盘与代码更新通知均发布在微信公众号「程序员Sunday」。

![微信搜一搜 程序员Sunday](assets/wechat-sunday.jpg)

微信搜一搜「程序员Sunday」或扫描上方二维码关注公众号，按文章目录顺序对照本仓库实操。

## 仓库目录结构

| 目录 | 对应章节 | 工程定位 | 当前状态 |
| :--- | :--- | :--- | :--- |
| `my-python-demo/` | 第 1 章（1.1） | 从零执行 `uv init --python 3.12` 初始化项目的最小演示模板，入口为 `my-python-demo/src/my_python_demo/__init__.py` | 已就绪 |
| `ch01-modern-python/` | 第 1 章（1.1～1.6） | 现代 Python 工程规范与底层机制对照实验（`uv`、`Ruff`、`Pyright`、`Pydantic v2`、装饰器、生成器、`Protocol`、GC、GIL），详见 `ch01-modern-python/README.md` | 已就绪 |
| `ch02-asyncio-lab/` | 第 2 章（2.1～2.6） | `asyncio` 事件循环、`TaskGroup`、`Semaphore`、`httpx` 连接池复用与阻塞故障排查实验 | 随更占位 |
| `ai-service-hub/` | 第 3～8 章（3.1～8.8） | 企业级多租户 AI 服务中台与异步知识后端，按 Git Tag `v1-gateway` ～ `v6-prod-observability` 渐进演进 | 随更占位 |

补充目录约定：

- `assets/`：存放仓库文档与图文说明配图（包含公众号引导图 `assets/wechat-sunday.jpg`）。
- 各章工程内的 `examples/` 与 `challenges/`：分别存放选读深挖示例（如 `ch01-modern-python/examples/type_error_demo.py`）与各章末不给参考解法的变式练习。

## 贯穿主项目演进路线（AI Service Hub）

第 3～8 章全部基于 `ai-service-hub/` 持续演进，默认以“存量 MySQL 账务库不可为了新 AI 服务迁走”为真实前提，聚焦“客服提问与计费追查”和“管理员异步发版与切版生效”两条主流程，并内置 `E17` 双租户对照验证基线：

| 里程碑 Tag | 对应章节 | 要解决的生产难题与核心交付能力 |
| :--- | :--- | :--- |
| `v1-gateway` | 第 3 章（3.1～3.8） | 异步网关骨架、SSE 流式与 TTFT 测量、客户端断连取消上游请求止损、`end_reason` 与 `usage_source` 契约、首字前后重试边界、多模型降级路由与三态熔断器、敏感信息拦截与 `/console` 验证页 |
| `v2-pg-hybrid` | 第 4 章（4.1～4.8） | 接入主库 PostgreSQL 16（`pgvector`）与 Alembic 迁移、多轮会话、`MissingGreenlet` 与 `N+1` 修复、`document_versions` 版本管理、`JSONB` + `GIN` 索引与 `EXPLAIN (ANALYZE, BUFFERS)`、`HNSW` 租户后过滤修复、SQL 级向量与全文 RRF 混合召回 |
| `v3-mysql-billing-outbox` | 第 5 章（5.1～5.9） | 接入存量 MySQL 8.0 形成异构双库、API Key 租户鉴权、两阶段预扣结算与 `pending_reconcile` 状态机、`SELECT ... FOR UPDATE` 行锁防并发超扣、数据库级 `UNIQUE(tenant_id, idempotency_key)` 防重扣、MVCC 与死锁排查、Outbox 跨库最终一致、联合覆盖索引与游标分页 |
| `v4-redis-governance` | 第 6 章（6.1～6.7） | 接入 Redis 7 异步连接池与键分区、Lua 原子 RPM + TPM 滑动窗口限流与校准、绑定租户与生效文档版本的精确缓存、Singleflight 与安全分布式锁、带防误命中边界与紧凑 float32 防 Big Key 的语义缓存、`noeviction` 策略隔离与故障降级 |
| `v5-celery-etl` | 第 7 章（7.1～7.8） | 接入 Celery 5 四队列异步文档入库、解决 `asyncio + prefork` 冲突与 `prefetch_multiplier=1` 调优、哈希去重与原子切版、Redis 快照 + Pub/Sub 驱动 SSE 进度续传、`acks_late` 与 `visibility_timeout` 防幽灵重投、死信队列防旧版覆盖重放、Celery Beat 定时补偿与精准对账 |
| `v6-prod-observability` | 第 8 章（8.1～8.8） | 多阶段 Dockerfile 与全栈 Compose、Nginx SSE 防缓冲修复、Gunicorn 多 Worker 与双库连接池配额反推及优雅停机、Prometheus `/metrics` 慢请求排障、Locust 控制变量对照压测、主管灰度试用新版手册综合验收与技术终面演练 |

## 核心技术栈

- 运行与规范工具链：Python 3.12+、`uv`、`Ruff`、`Pyright`（strict 模式）、`pytest`、`structlog`
- Web 与数据校验：FastAPI、Pydantic v2、`pydantic-settings`、`httpx` 异步连接池
- 异构双库与迁移：主库 PostgreSQL 16（`asyncpg` + `pgvector` + `alembic_ai/`）、存量账务库 MySQL 8.0（`aiomysql` + `alembic_billing/`）、SQLAlchemy 2.0 异步 ORM
- 缓存限流与异步队列：Redis 7（`redis.asyncio` + Lua）、Celery 5（Redis Broker 四队列与 Beat）
- 运维、观测与零构建验证台：Nginx、Gunicorn、Prometheus、Locust、单文件原生 HTML `/console` 验证页（不依赖 Node/npm 构建链）

## 环境要求与快速开始

### 基础环境要求

- Python 版本：`Python 3.12+`（推荐使用 `uv` 自动安装并锁定版本）
- 包与环境管理：`uv >= 0.5`（全仓库统一使用 `pyproject.toml` 与 `uv.lock`，不使用 `requirements.txt` 或全局 `pip install`）
- 第 1～2 章实验：纯本地运行，零容器、零外部 API 费用
- 第 3～8 章容器依赖：Docker Desktop / Docker Engine + Docker Compose（低内存开发配置下，PG + MySQL + Redis 常驻内存控制在 ~450MB 以内）

### 克隆仓库

```bash
git clone git@github.com:lgd8981289/ai-python-code.git
cd ai-python-code
```

### 运行第 1 章实验（ch01-modern-python）

进入第 1 章实验工程并按锁文件同步虚拟环境：

```bash
cd ch01-modern-python
uv sync --locked
```

运行 1.1 正例脚本（如 `ch01-modern-python/src/ch01/exp01_tooling.py`）：

```bash
uv run python -m ch01.exp01_tooling
```

运行 1.1 类型检查反例，观察 Pyright 拦截字符串传参和未判 `None` 调用：

```bash
uv run pyright examples/type_error_demo.py
```

一键执行第 1 章全量规范检查、静态类型检查与验收测试：

```bash
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest -v
```

第 1 章全部 7 个实验模块（`exp01_tooling` ～ `exp07_gil_benchmark`）的运行命令与核心观察点请查看 `ch01-modern-python/README.md`。

### 运行 1.1 节最小初始化示例（my-python-demo）

如果想对照第 1 篇教程从零初始化最小工程的结构（配置见 `my-python-demo/pyproject.toml`），可执行：

```bash
cd my-python-demo
uv sync --locked
uv run my-python-demo
```

## 运行模式与安全约定

- Mock 与 Real 双模式：课程服务代码统一抽象上游模型接口，默认使用 `LLM_MODE=mock` 在本地零 API 费用下确定性复现 TTFT 延迟、半途断连、`429`/`500` 故障注入与 `E17` 双租户检索验证；同时保留 `LLM_MODE=real` 供自选接入真实大模型接口对照。
- 密钥与环境安全：仓库根 `.gitignore` 已默认忽略 `.env`、`.env.*`（仅放行 `.env.example`）、`.venv/` 与各类缓存及本地数据库文件，本地实验时切勿将含真实密钥的 `.env` 提交到版本库。

## 章节更新进度

- 第 1 章（`ch01-modern-python/`、`my-python-demo/`）：已就绪，可直接同步运行全部实验与验收测试。
- 第 2 章（`ch02-asyncio-lab/`）与第 3～8 章（`ai-service-hub/`）：随微信公众号「程序员Sunday」图文连载进度持续更新并同步对应里程碑 Tag。
