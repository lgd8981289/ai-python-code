# 2.5 多上游并发调用与超时取消

张三在换货页面选中订单 `A1024` 和目标商品 `blue-shirt-L`。聊天服务可以同时查订单和库存。库存超时，客户端收到 504 时，订单查询还在运行吗？

## 跟着正文跑

从配套代码仓库根目录执行。使用 Python 3.12 和 uv，默认且仅支持 `LLM_MODE=mock`。全部服务都在本机，无需容器、密钥或真实模型。换货条件、库存和客服答复只用于演示，不提交换货申请。

```bash
cd 第二章/05-task-group
uv sync --locked
uv run --locked python demo.py serial parallel
uv run --locked python demo.py gather group
uv run --locked python demo.py local shared
uv run --locked python demo.py total queue
```

每个模式都可以单独跑。脚本自动启动聊天服务和模拟上游，使用随机本机端口。订单和库存是同一台模拟服务器的两个接口，分别使用独立的 HTTPX 客户端，通过真实的 HTTP/1.1 连接访问。每个模式结束后才关闭服务和客户端。

| 模式 | 改了什么 | 重点看什么 |
| --- | --- | --- |
| `serial`、`parallel` | 先后等待两次查询，或创建两个任务再用 `gather` 等结果 | 开始查库存时，订单读到蓝衬衫了吗？ |
| `gather`、`group` | 同样让库存超时，只换任务的组织方式 | 准备返回和客户端收到 504 两个时点，订单任务是否结束、响应是否已关闭？ |
| `local`、`shared` | 同时发三次咨询，分别在每次请求内建信号量或共用一个 | 上游共收到几次查询？同时处理的峰值是多少？ |
| `total` | 整轮预算先于库存期限耗尽 | 订单和库存各收到什么异常？哪一层报超时？ |
| `queue` | 脚本占住两个名额，等客户端收到响应才释放 | 两项查询有没有打开响应？上游实际收到了几次？ |

## 顺着一次失败往下看

- `app.py` 的 `chat()` 从创建查询任务之前开始计时。`Exchange.query()` 里可以看到串行和默认 `gather()` 的写法，`together()` 用 `TaskGroup` 管理同样的两项查询。
- `local_servers.py` 的 `Shop.body()` 先发白袜。故障轮次通过 `asyncio.Event` 暂停发送第二行蓝衬衫和库存正文。超时由聊天服务自己的计时器触发，上游没有伪造异常。正常轮次用短暂的异步等待模拟处理时间。
- `trace_log.py` 在路由的 `finally` 里保存任务与响应的状态。`done()` 为真只能说明任务结束，正常完成、报错和取消都可能得到这个值。测试还检查了 `cancelled()` 和 `exception()`。
- `demo.py` 等到客户端收到 504 后再取一次证。`gather` 反例中，脚本随后才调用 `cancel()` 并等待遗留任务退出。看到最后一行「原连接池复查换货成功」，还要回头检查收尾发生在什么时候。
- `probe.py` 用三个任务验证共用的两个名额，前两个都进入后第三个必须等待。`local` 每次请求单独建信号量，不对外面的共用信号量做这项复查。

单笔咨询实验的两个池分别只允许一条连接。`local` 和 `shared` 将每个池的上限都设为 10，避免连接不足影响对照。峰值由上游在生成响应正文时统计，两种接口合计。每轮都先保留初次查询的统计，再解除故障，用原来的池复查。成功复查只说明客户端仍能发起查询，可能使用了新连接。

## 两层超时

| 模式 | 库存单项期限 | 整轮查询预算 |
| --- | ---: | ---: |
| `gather`、`group` | 0.4 秒 | 6 秒 |
| `total`、`queue` | 4 秒 | 0.4 秒 |
| 其他模式和故障解除后的复查 | 4 秒 | 6 秒 |

库存单项计时从获得许可后开始。整轮计时包含等许可、等连接和读数据。这里只模拟 `asyncio.timeout()` 到期。HTTPX 的 `ReadTimeout`、`PoolTimeout` 是另外的异常，见 2.4。到期后还要等取消清理和 HTTP 返回，实际用时会随调度变化。

脚本保留本轮任务和响应的引用供检查。它只验证本地任务退出、响应关闭和许可归还，不能据此判断远端是否停止处理。

## 验证

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pyright
uv run --locked pytest -q
```

`tests/test_exchange.py` 同时验证故障版和修复版。故障版要能复现订单任务仍在执行，修复版要在返回时已经结束。许可检查还用只有一个和多出一个名额的信号量做了反向测试。

按 Python 3.12 核对的资料包括 [协程与任务](https://docs.python.org/3.12/library/asyncio-task.html)、[信号量](https://docs.python.org/3.12/library/asyncio-sync.html#semaphore)、[异常组处理](https://docs.python.org/3.12/reference/compound_stmts.html#except-star) 和 HTTPX 的[异步响应流](https://www.python-httpx.org/async/#streaming-responses)。
