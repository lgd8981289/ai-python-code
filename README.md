# 《面向 AI 时代的 Python 后端工程课》配套代码仓库

本仓库是《面向 AI 时代的 Python 后端工程课》的配套可运行源码仓。课程定位为面向 AI 写代码时代的 Python 后端复杂生产场景实战课，全套共 8 章 59 篇微信公众号纯图文。课程跳过零基础语法，自 `1.2` 起按“每章目录 → 每小节独立可跑目录”组织（`第X章/0Y-英文短名/`，第 3～8 章围绕 `AI Service Hub` 按小节快照目录渐进演进，想跑哪一节直接 `cd` 进去即可，无需手动切 Git Tag）。

> 注：`my-python-demo/` 与 `ch01-modern-python/` 为第 1 篇（`1.1`）已发布文章保留的兼容目录。

## 关注公众号获取完整图文课程

全套 59 篇配套图文教程、生产事故排除推理过程、实验复盘与代码更新通知均发布在微信公众号「程序员Sunday」。

![微信搜一搜 程序员Sunday](assets/wechat-sunday.jpg)

微信搜一搜「程序员Sunday」或扫描上方二维码关注公众号，按文章目录顺序对照本仓库实操。

## 仓库目录结构

| 目录 | 对应章节 | 工程定位 | 当前状态 |
| :--- | :--- | :--- | :--- |
| `第一章/02-multi-model-protocol/` | 第 1 章（1.2） | `Protocol` 解耦 DeepSeek / GLM / MiniMax、统一异常与严格区分用量 `None` 和 `0`（详见 `第一章/02-multi-model-protocol/README.md`） | 已就绪 |
| `第一章/03-stream-resource-cleanup/` | 第 1 章（1.3） | 上限 3 条连接池泄漏复现、`__enter__`/`__exit__` 与 `@contextmanager` 三路径清理验证 | 已就绪 |
| `第一章/04-memory-tracemalloc/` | 第 1 章（1.4） | 对比慢请求展示和保留的条数，用 `tracemalloc` 排查内存泄漏并验证修复 | 已就绪 |
| `第一章/05-ch01-pr-review/` | 第 1 章（1.5） | 第 1 章验收，审查供应商改动，复现跨请求串数据，验证用量、连接和慢请求历史 | 已就绪 |
| `第二章/01-request-blocking/` | 第 2 章（2.1） | FastAPI 双请求时间线、阻塞与异步等待对照、六组等待与计算实验 | 已就绪 |
| `第二章/02-task-scheduling/` | 第 2 章（2.2） | 对照 JavaScript 和 Python 的执行顺序，理解 asyncio 的事件循环与协程调度 | 已就绪 |
| `第二章/03-blocking-io/` | 第 2 章（2.3） | 从两次健康检查、慢回调告警和调用栈定位同步 SDK 阻塞，对照工作线程与异步客户端 | 已就绪 |
| `第二章/04-httpx-pool/` | 第 2 章（2.4） | HTTPX 连接复用对照、等待与读取超时、响应提前关闭和漏关排查 | 已就绪 |
| `第二章/05-task-group/` | 第 2 章（2.5） | 商品详情页串行与并发对照、评价超时、任务组取消、共享名额和整页超时 | 已就绪 |
| [第二章/06-chat-concurrency/](第二章/06-chat-concurrency/README.md) | 第 2 章（2.6） | 第 2 章验收，回放 10 人同时提问的三轮实验，验证异步等待、共享名额和超时释放 | 已就绪 |
| `第三章/` ～ `第八章/` | 第 3～8 章 | `AI Service Hub` 逐节可跑快照目录 | 随更创建 |
| `ch01-modern-python/` | 第 1 章（1.1 兼容保留） | `1.1` 已发布图文对应的第 1 章早期汇总实验目录，详见 `ch01-modern-python/README.md` | 兼容保留 |
| `my-python-demo/` | 第 1 章（1.1 兼容保留） | `1.1` 从零执行 `uv init --python 3.12` 初始化项目的最小演示模板 | 兼容保留 |

补充目录约定：

- `assets/`：存放仓库文档与图文说明配图（包含公众号引导图 `assets/wechat-sunday.jpg`）。
- 各小节独立目录内的 `examples/` 与 `challenges/`：分别存放选读/反例脚本（如 `第一章/02-multi-model-protocol/examples/protocol_error_demo.py`）与各章末不给参考解法的变式练习。

## 贯穿主项目演进路线（AI Service Hub）

第 3～8 章围绕 `AI Service Hub` 持续演进，每小节在 `第三章/` ～ `第八章/` 下保存一份独立可跑快照目录，默认以“存量 MySQL 账务库不可为了新 AI 服务迁走”为真实前提，聚焦“客服提问与计费追查”和“管理员异步发版与切版生效”两条主流程，并内置 `E17` 双租户对照验证基线：

| 逻辑阶段 | 对应章节目录 | 要解决的生产难题与核心交付能力 |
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

自 `1.2` 起每个小节均自带独立的 `pyproject.toml`、`uv.lock`、源码与测试。以下各节都从仓库根目录进入对应小节。

### 运行 1.5 第一章验收

`LLM_MODE=mock`。先问一次怎么开发票，再让两家公司先后提问。用同一组测试检查两份实现。

```bash
cd 第一章/05-ch01-pr-review
uv sync --locked
uv run python -m pr_review.demo
uv run python -m pr_review.demo candidate
uv run python -m pr_review.demo fixed
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest -v
```

默认测试检查修复版。待审查版和[独立挑战](第一章/05-ch01-pr-review/README.md#独立挑战)需要单独运行，初始状态都会复现失败。

### 运行 1.4 慢请求内存排查实验

`1.4` 以 `LLM_MODE=mock` 离线回放调用记录，无需启动 Web 服务。

```bash
cd 第一章/04-memory-tracemalloc
uv sync --locked
uv run python -m memory_lab.demo
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest -v
```

整批与逐条读取的峰值对照、`__slots__` 和循环垃圾回收放在[本节选读实验](第一章/04-memory-tracemalloc/README.md#选读实验)中。

### 运行 1.3 流式连接清理实验

```bash
cd 第一章/03-stream-resource-cleanup
uv sync --locked
uv run python examples/pool_leak_demo.py
uv run python -m stream_cleanup.demo
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest -v
```

### 运行 1.2 多模型对接实验

```bash
cd 第一章/02-multi-model-protocol
uv sync --locked
uv run python -m multi_model_protocol.providers
uv run pyright examples/protocol_error_demo.py
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest -v
```

### 运行 1.1 节兼容保留目录（ch01-modern-python 与 my-python-demo）

如果想对照 `1.1` 已发布文章跑当时演示工程，进入 `ch01-modern-python/` 或 `my-python-demo/` 即可：

```bash
cd ch01-modern-python
uv sync --locked
uv run python -m ch01.exp01_tooling
uv run pyright examples/type_error_demo.py
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest -v
```

如果对照 `1.1` 从零初始化最小工程的结构（配置见 `my-python-demo/pyproject.toml`），可执行：

```bash
cd my-python-demo
uv sync --locked
uv run my-python-demo
```

### 运行 2.1 聊天服务与双请求实验

进入 `第二章/01-request-blocking/`，按照[本节说明](第二章/01-request-blocking/README.md)启动单进程 FastAPI 服务。打开本地页面，点「运行两轮对照」，观察甲等待模拟回答时，乙能否先收到 `/ping` 的响应。

### 运行 2.2 事件循环与协程调度实验

进入 `第二章/02-task-scheduling/`，按照[本节说明](第二章/02-task-scheduling/README.md)对照 `compare.js` 和 `compare.py`，观察直接等待协程、先创建任务和直接读缓存时的执行顺序。

### 运行 2.3 同步阻塞排查实验

进入 `第二章/03-blocking-io/`，按照[本节说明](第二章/03-blocking-io/README.md)运行 `uv run python demo.py before --debug`。查到同步订单 SDK 之后，分别用 `thread` 和 `async` 复测，观察订单返回前乙能否收到 `pong`。

### 运行 2.4 HTTPX 连接池实验

进入 `第二章/04-httpx-pool/`，按照[本节说明](第二章/04-httpx-pool/README.md)运行 `uv run python demo.py before after`，看张三等待模型时，李四能不能查到订单。

### 运行 2.5 多上游并发调用与超时取消实验

进入 `第二章/05-task-group/`，按照[本节说明](第二章/05-task-group/README.md)运行 `uv run --locked python demo.py serial parallel`，看商品、库存和评价各在什么时候开始查。再用 `reviews`、`gather` 和 `group` 对比单项超时后页面还能展示什么、哪些任务仍在运行。

## 运行模式与安全约定

- Mock 与 Real 双模式：课程服务代码统一抽象上游模型接口，默认使用 `LLM_MODE=mock` 在本地零 API 费用下确定性复现 TTFT 延迟、半途断连、`429`/`500` 故障注入与 `E17` 双租户检索验证；同时保留 `LLM_MODE=real` 供自选接入真实大模型接口对照。
- 密钥与环境安全：仓库根 `.gitignore` 已默认忽略 `.env`、`.env.*`（仅放行 `.env.example`）、`.venv/` 与各类缓存及本地数据库文件，本地实验时切勿将含真实密钥的 `.env` 提交到版本库。

## 章节更新进度

- 第 1 章 `1.1`（`my-python-demo/`、`ch01-modern-python/` 兼容保留）与 `1.2`（`第一章/02-multi-model-protocol/`）：已就绪，可直接同步运行。
- 第 1 章 `1.3`（`第一章/03-stream-resource-cleanup/`）已就绪，可直接同步运行。
- 第 1 章 `1.4`（`第一章/04-memory-tracemalloc/`）已就绪，包含慢请求回放、快照比较、峰值对照、选读实验和测试。
- 第 1 章 `1.5`（`第一章/05-ch01-pr-review/`）已就绪，包含待审查版、修复版、业务测试和独立挑战。
- 第 2 章 `2.1` 已就绪，包含本地交互页面、双请求实验、六组基准和自动化测试。
- 第 2 章 `2.2` 已就绪，包含 JavaScript 与 Python 对照、协程状态观察和执行顺序测试。
- 第 2 章 `2.3` 已就绪，包含同步阻塞复现、两种修复方案、进程池选读实验和自动化测试。
- 第 2 章 `2.4` 已就绪，包含 HTTPX 连接复用、连接池等待与响应清理实验和自动化测试。
- 第 2 章 `2.5` 已就绪，包含并发查询、取消传播、排队超时与资源清理测试。后续内容随微信公众号「程序员Sunday」图文连载进度更新。
