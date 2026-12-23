# 2.5 多上游并发调用与超时取消

打开一次蓝牙耳机的详情页，前端请求 `GET /detail/1001`。详情接口拿着商品 ID `1001` 查商品名、库存量和评价。三项都可以独立发起，是否允许缺少某一项由页面的展示要求决定。

## 先跑正常页面

在配套代码仓库根目录执行。使用 Python 3.12 和 uv。脚本默认且仅支持 `LLM_MODE=mock`，无需密钥、模型和数据库。

```bash
cd 第二章/05-task-group
uv sync --locked
uv run --locked python demo.py serial parallel
```

脚本会在本机随机端口启动一个 FastAPI 详情接口和三个上游服务，由 HTTPX 通过 HTTP/1.1 访问。每种模式单独启动服务。时间从进入详情接口算起，不包括服务启动时间。客户端收到的是 JSON，脚本不启动浏览器。

两轮都返回同一件商品。对照「开始查评价」和「拿到商品」的先后顺序。并发时即使库存先返回，`gather` 依然按传入顺序交回结果。毫秒数随本机调度变化。

## 同样是超时，页面还能展示什么？

在本节目录继续执行。`local_servers.py` 通过 `asyncio.Event` 暂停发送指定响应的正文。各项超时由详情服务自己的 `asyncio.timeout` 触发。

```bash
uv run --locked python demo.py reviews
uv run --locked python demo.py gather group
uv run --locked python demo.py local shared
```

| 模式 | 实验条件 | 观察位置 |
| --- | --- | --- |
| `serial`、`parallel` | 依次等待、用 `gather` 一起等 | 三项输入与结果是否相同，等待能否重叠 |
| `reviews` | 只暂停评价，用 `gather` | 评价任务处理自己的超时。商品和库存保留，`reviews` 为 `null`，HTTP 200 |
| `gather`、`group` | 三个服务都暂缓发正文，商品最先超时 | 同样返回 HTTP 504。详情接口准备返回时，库存与评价是否已经退出，响应是否关闭 |
| `local`、`shared` | 同时打开三个页面，每页独立创建三个名额或全进程共用三个 | 三个上游合计收到几次请求，同时处理的峰值是多少 |

`app.py` 先看 `Detail.serial()`、`parallel()` 和 `together()`，再看 `product()` 与 `reviews()` 在哪里处理超时。评价暂时不可用和确实没人评价分别返回 `null` 和 `[]`。本例仅给评价超时做降级，未替其他 HTTP 错误指定相同的展示策略。

`trace_log.py` 在路由返回前保存未结束的任务和未关闭的响应。`demo.py` 收到响应后用 `probe.py` 借出所有空闲名额，记下数量后原样归还。这个复查在没有新请求进入、没有任务排队时进行。故障版先取证，脚本才补做取消并等待任务退出。解除暂停后用原客户端复查。复查成功只能说明连接池还能用，不能证明接口返回时已清理完，也不能证明远端服务已经停止工作。

## 扩展实验

```bash
uv run --locked python demo.py group-reviews total queue
```

- `group-reviews` 只暂停评价，把任务交给 `TaskGroup`。评价任务返回 `None`，另外两项保留。
- `total` 将整页期限缩短到 0.35 秒，三个上游都暂缓发正文。整页期限先到，三个任务都被取消，详情接口返回「整页查询超时」。
- `queue` 沿用 0.35 秒的整页期限，脚本提前占满三个名额。三个任务还在申请名额时整页就超时，上游收到零次请求。

平时给整页 2 秒，商品 0.5 秒，评价 0.8 秒。库存没有单独设置 `asyncio` 期限。整页从调用 `query()` 前开始计时，商品和评价从各自进入 `asyncio.timeout` 开始计时，都包含等待并发名额的时间。到期后还要等清理和 HTTP 返回。示例中的时长只用于制造可观察的先后顺序。

单页实验连接池上限为 3，多页实验放宽到 12。上游峰值统计三项服务同时生成响应正文的请求数。共享信号量只约束本进程中使用它的查询。

## 验证

```bash
uv run --locked pytest -q
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pyright
```

`tests/test_detail.py` 检查输入和输出、查询顺序、超时与外部取消的区别、任务和响应状态、名额归还及原池复查。也会验证故障版确实能暴露未结束的任务。

可对照 Python 3.12 的[协程与任务](https://docs.python.org/zh-cn/3.12/library/asyncio-task.html)、[信号量](https://docs.python.org/zh-cn/3.12/library/asyncio-sync.html#asyncio.Semaphore)、[异常组处理](https://docs.python.org/zh-cn/3.12/reference/compound_stmts.html#except-star)和 HTTPX 的[异步响应流](https://www.python-httpx.org/async/#streaming-responses)。
