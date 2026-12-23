# 2.4 HTTPX 连接池复用与等待排查

张三问衣服能不能换码，李四查运动鞋有没有发货。两人共用一个订单客户端。看李四的请求 `L1` 什么时候到达订单服务，就能判断他在等什么。

## 跟着正文跑

从配套代码仓库根目录开始。需要 Python 3.12 和 uv。脚本默认且仅支持 `LLM_MODE=mock`，自动在本机启停聊天服务和订单服务。模型用异步等待模拟，不占订单连接。无需密钥、容器或数据库。

```bash
cd 第二章/04-httpx-pool
uv run --locked python demo.py before
uv run --locked python demo.py pool
uv run --locked python demo.py after
```

| 实验 | 重点对照的记录 |
| --- | --- |
| `before` | 张三等模型时，李四已经进入聊天路由。张三关闭订单响应后，李四才开始建连。 |
| `pool` | 李四等连接超时，出现 `PoolTimeout`。订单服务没有收到 `L1`。 |
| `after` | 保持一条连接的上限。张三先关订单响应，再等模型。李四能在模型回答之前查完。 |

对照 `app.py` 里的 `exchange_before()` 和 `exchange_after()`。两版都用 `lines` 保留迭代器，读到衬衫就停。把 `response.aiter_lines()` 直接写在循环里时，临时迭代器可能在 `break` 后被清理，影响底层流关闭的时机。

`demo.py` 在张三等待模型时发起李四的查询。每轮最后，李四都用原来的连接池复查一次订单，编号为 `L2`。张三没读完 HTTP/1.1 响应就提前关流，空出的名额可以用来新建连接。李四读完了整个响应，复查时可以复用已有连接。

## 选读实验

以下命令都在 `第二章/04-httpx-pool/` 里单独执行，跳过也能完成正文的排查。

### 对照连接池超时和读取超时

正文的 `pool` 实验里，李四一直拿不到连接。换成 `read`，张三先关掉订单响应，李四能发出请求。这次让订单服务先发响应头，晚点再发「运动鞋已发货」这段正文。

```bash
uv run --locked python demo.py pool read
```

这两次 `/chat` 都返回了 504。拿李四的请求编号 `L1` 对照两边的日志，能看到两次超时发生在不同的地方。

| 实验 | 聊天服务里的报错 | 订单服务有没有收到 `L1` |
| --- | --- | --- |
| `pool` | `PoolTimeout`，获取连接超时 | 没有，请求还没发出去 |
| `read` | `ReadTimeout`，等下一段数据超时 | 收到了，李四这边也已经收到了响应头 |

### 共用客户端能少建多少次连接？

```bash
uv run --locked python bench.py
```

两组都查同一笔订单，分 25 批，每批同时发 4 次。第一组每次查询都创建并关闭客户端，第二组从头到尾共用一个客户端。两组分别预热一批，正式测量时都从空池开始。

先看 TCP 建连次数。脚本每收到一次 `connection.connect_tcp.complete` 就记一次。本次本地实验中，两组各成功查询 100 次。逐次新建客户端建了 100 次连接，共用客户端只建了 4 次，后面的查询复用了已有连接。

再看 P95。把 100 次成功查询的耗时从短到长排好，第 95 个就是这里的 P95。失败次数单列。逐次新建组的计时还包括每次创建和关闭客户端的开销。本地没有 TLS 握手，耗时受机器负载影响。

### 把连接上限调大，再增加并发

```bash
uv run --locked python demo.py before --limit 2
uv run --locked python demo.py before --limit 2 --double
```

第一轮张三只占一条连接，李四可以用另一条。第二轮张三同时发两次咨询，`Z1` 和 `Z2` 都在等模型，李四又要等其中一条连接释放。对照 `tests/test_pool.py` 中的 `test_two_normal_queries_share_one_connection`，还能看到两笔正常查询同时到达时的排队顺序。

### 手动开流后忘了关闭响应

```bash
uv run --locked python demo.py leak
```

这一轮等张三收到回答后，李四才查订单。`app.py` 的 `exchange_leak()` 用 `orders.send(request, stream=True)` 手动开流，保留了响应和迭代器的引用，却漏掉了关闭操作。李四第一次查询触发 `PoolTimeout`，脚本补调 `await response.aclose()` 后，复查成功。手动开流时，应在 `finally` 里关闭响应。

### 延长模型等待时间

```bash
uv run --locked python demo.py before after --model-delay 2
```

把两版的模型等待时间一起拉长。观察李四拿到订单是在张三拿到模型回答之前还是之后。

## 日志与计时

`local_servers.py` 用 Uvicorn 在同一个事件循环中启动两个服务，两端走真实的本机 HTTP/1.1。聊天入口和访问订单的出站请求各有自己的客户端。`--limit` 只控制订单池。

`trace_log.py` 以张三进入 `/chat` 为零点。聊天服务从调用 `orders.get()` 计到读完响应，订单服务从收到请求计到准备返回。`响应关闭` 对应 `http11.response_closed.complete`。结合下一笔请求能否发出判断名额是否可用。

## 验证

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pyright
uv run --locked pytest -q
```

HTTPX 参考资料包括[客户端复用](https://www.python-httpx.org/advanced/clients/)、[连接数限制](https://www.python-httpx.org/advanced/resource-limits/)、[超时](https://www.python-httpx.org/advanced/timeouts/)、[流式响应](https://www.python-httpx.org/async/#streaming-responses)和[网络事件](https://www.python-httpx.org/advanced/extensions/#trace)。
