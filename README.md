# 《面向 AI 时代的 Python 后端工程课》配套代码仓库

本仓库提供《面向 AI 时代的 Python 后端工程课》8 章 57 篇图文的配套代码。前两章用小实验讲工程规范和异步并发。第 3～8 章共用 [AI Service Hub](ai-service-hub/README.md)，从平台架构入手，沿着模型调用和文档发布研究网关、检索、账务、流量治理、异步任务与部署。克隆一次即可，后六章都在 `ai-service-hub/` 工作。

> 注：`my-python-demo/` 与 `ch01-modern-python/` 为第 1 篇（`1.1`）已发布文章保留的兼容目录。

## 关注公众号获取完整图文课程

全套 57 篇配套图文教程、生产事故排除推理过程、实验复盘与代码更新通知均发布在微信公众号「程序员Sunday」。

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
| [ai-service-hub/](ai-service-hub/README.md) | 第 3～8 章 | 售后工作台、平台控制台、应用接入、隔离测试与故障工单 | 共用项目 |
| `ch01-modern-python/` | 第 1 章（1.1 兼容保留） | `1.1` 已发布图文对应的第 1 章早期汇总实验目录，详见 `ch01-modern-python/README.md` | 兼容保留 |
| `my-python-demo/` | 第 1 章（1.1 兼容保留） | `1.1` 从零执行 `uv init --python 3.12` 初始化项目的最小演示模板 | 兼容保留 |

补充目录约定：

- `assets/`：存放仓库文档与图文说明配图（包含公众号引导图 `assets/wechat-sunday.jpg`）。
- 前两章的 `examples/` 和 `challenges/` 随示例放置。后六章的测试、练习和样例统一放在 `ai-service-hub/` 下。

## 在一套 AI Service Hub 里学习六章

3.1 对照 `ai-service-hub/stack.yml` 和系统架构图，了解[完整平台](ai-service-hub/README.md)的服务分工。换章时按下表切换观察位置，平台和数据可以继续使用。破坏性故障、批量灌数和压测另用隔离环境。

| 章节 | 先看什么 | 代码与验证入口（相对 `ai-service-hub/`） |
| --- | --- | --- |
| 3 网关 | 模型管理、工作台、请求详情、故障工单 | `customer.py`、`src/hub/arrival.py`、`src/hub/service.py`、`src/hub/routing.py`、`src/hub/leases.py` |
| 4 检索 | 两家企业同问 E17，对照手册原文与版本 | `src/hub/knowledge.py`、`alembic_ai/`、`challenges/retrieval.md` |
| 5 计费 | 同键重试、冻结、实际结算与审计 | `src/hub/billing.py`、`alembic_billing/`、`challenges/paging.md` |
| 6 流量治理 | 应用限流、相同请求合并、缓存命中 | `src/hub/govern.py`、`tests/test_platform.py` |
| 7 后台任务 | 手册上传、失败重放和旧任务恢复 | `src/hub/jobs.py`、`tests/test_recovery.py` |
| 8 部署与验收 | 代理、压测和指定主管试用 | `stack.yml`、`nginx.conf`、`locustfile.py`、`challenges/preview.md` |

可以直接查记录、运行现有测试，也可以让 AI 帮忙定位代码、提出修改。先说清什么证据会改变你的判断，再对照结果决定要不要改。练习按需选用，不要求逐节跟写。

## 核心技术栈

- 运行与规范工具链：Python 3.12+、`uv`、`Ruff`、`Pyright`（strict 模式）、`pytest`、`structlog`
- Web 与数据校验：FastAPI、Pydantic v2、`httpx` 异步连接池
- 异构双库与迁移：主库 PostgreSQL 16（`asyncpg` + `pgvector` + `alembic_ai/`）、存量账务库 MySQL 8.0（`aiomysql` + `alembic_billing/`）、SQLAlchemy 2.0 异步引擎与连接
- 缓存限流与异步队列：Redis 7（`redis.asyncio` + Lua）、Celery 5（Redis Broker 四队列与 Beat）
- 运维、观测与零构建验证台：Nginx、Gunicorn 多进程选项、Prometheus 格式指标、Locust、单文件原生 HTML `/console` 验证页（不依赖 Node/npm 构建链）

## 环境要求与快速开始

### 基础环境要求

- Python 版本：`Python 3.12+`（推荐使用 `uv` 自动安装并锁定版本）
- 包与环境管理：`uv >= 0.5`（全仓库统一使用 `pyproject.toml` 与 `uv.lock`，不使用 `requirements.txt` 或全局 `pip install`）
- 第 1～2 章实验：纯本地运行，零容器、零外部 API 费用
- 第 3～8 章共用 Docker Compose 本地平台，默认 `LLM_MODE=mock`。PG、MySQL、Redis 的常驻内存设计目标合计约 450 MB，完整平台还包括 API、工作台、代理与后台服务。无 Docker 时可先读故障工单的[样例记录](ai-service-hub/samples/incidents-mock.json)，或选做流式实验。

### 克隆仓库

```bash
git clone git@github.com:lgd8981289/ai-python-code.git
cd ai-python-code
```

1.2～2.6 分别进入对应示例目录。第 3～8 章始终进入 `ai-service-hub/`，共享一个 `pyproject.toml` 和一份 `uv.lock`。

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

进入 `第二章/01-request-blocking/`，按照[本节说明](第二章/01-request-blocking/README.md)启动单进程 FastAPI 服务。打开本地页面，点「运行两轮对照」，观察张三等待模拟回答时，李四能否先收到 `/ping` 的响应。

### 运行 2.2 事件循环与协程调度实验

进入 `第二章/02-task-scheduling/`，按照[本节说明](第二章/02-task-scheduling/README.md)对照 `compare.js` 和 `compare.py`，观察直接等待协程、先创建任务和直接读缓存时的执行顺序。

### 运行 2.3 同步阻塞排查实验

进入 `第二章/03-blocking-io/`，按照[本节说明](第二章/03-blocking-io/README.md)运行 `uv run python demo.py before --debug`。查到同步订单 SDK 之后，分别用 `thread` 和 `async` 复测，观察订单返回前李四能否收到 `pong`。

### 运行 2.4 HTTPX 连接池实验

进入 `第二章/04-httpx-pool/`，按照[本节说明](第二章/04-httpx-pool/README.md)运行 `uv run python demo.py before after`，看张三等待模型时，李四能不能查到订单。

### 运行 2.5 多上游并发调用与超时取消实验

进入 `第二章/05-task-group/`，按照[本节说明](第二章/05-task-group/README.md)运行 `uv run --locked python demo.py serial parallel`，看商品、库存和评价各在什么时候开始查。再用 `reviews`、`gather` 和 `group` 对比单项超时后页面还能展示什么、哪些任务仍在运行。

### 运行第 3～8 章共用的 AI Service Hub

从仓库根目录启动默认模拟平台。

```bash
cd ai-service-hub
docker compose -f docker-compose.yml -f stack.yml build api
docker compose -f docker-compose.yml -f stack.yml up -d --no-build --wait
```

打开[售后工作台](http://127.0.0.1:8310/desk)和[平台控制台](http://127.0.0.1:8310/console)。在同一目录执行 `uv run --locked python verify.py` 可用独立临时数据库运行测试。已有的 `demo.py` 仅供单独观察 SSE 和停止操作。其他入口、环境说明和停止方式见[项目 README](ai-service-hub/README.md)。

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
- 第 2 章 `2.5` 已就绪，包含并发查询、取消传播、排队超时与资源清理测试。
- 第 2 章 `2.6` 已就绪，包含 10 人并发提问的三轮实验和章末独立练习。
- 第 3～8 章共用的 [AI Service Hub](ai-service-hub/README.md) 已可运行。新增实验和验证材料随图文更新，保留同一套平台。
