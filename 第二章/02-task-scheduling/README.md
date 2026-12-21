# 2.2 asyncio 事件循环与协程调度机制

JavaScript 和 Python 都先调用 A、B，再依次 `await a` 和 `await b`。哪个函数先开始，哪个先结束？先看「准备等 A」这行日志的位置。

## 对照 JavaScript 和 Python

全部实验使用 `LLM_MODE=mock`，在本地用定时器模拟两个相互独立的请求，不需要 API 密钥或服务。A 等 100 毫秒，B 等 20 毫秒。

把 `compare.js` 的内容复制到浏览器控制台运行，等 A 和 B 都结束后，再执行 `compare(true)`，观察直接读缓存时的顺序。JavaScript 示例无需安装依赖。

Python 实验从配套代码仓库根目录执行。项目用 `.python-version` 选择 Python 3.12。如果终端沿用了其他项目的 `LLM_MODE=real`，先在当前终端执行 `export LLM_MODE=mock`（PowerShell 用 `$env:LLM_MODE = "mock"`）。

```bash
cd 第二章/02-task-scheduling
uv sync --locked
uv run python compare.py direct
uv run python compare.py tasks
uv run python compare.py ready
```

| 参数 | 这次的写法 | 对照哪一行 |
| --- | --- | --- |
| `direct` | 主任务依次等待两个协程 | 打印「准备等 A」时，A 和 B 开始了吗？ |
| `tasks` | 先用 `create_task()` 创建两个任务，再依次等结果 | B 开始时，A 结束了吗？ |
| `ready` | 两个任务都直接读内存 | 仍然有 `await`，B 能在 A 结束前开始吗？ |

左侧时间来自 `time.perf_counter_ns()`，按本轮起点换算成微秒。给定的等待时间和实际运行时间会有差别，重点看执行顺序。代码只演示成功路径，多个任务的失败和取消在 2.5 展开。

## 选读实验

继续在本小节目录运行下面的脚本，可以看到同一个协程在创建、暂停、恢复和结束时的状态。

```bash
uv run python pause.py
uv run python demo.py serial
uv run python demo.py pending --states
uv run python demo.py ready
uv run python demo.py mixed
```

先看 `pause.py`。在 `chat()` 等待的 1.5 秒里，事件循环会调用 `observe()`，记录同一个协程对象的状态。留意恢复执行后，暂停之前的局部变量 `question` 还能不能用。

再用 `demo.py` 给甲和乙排先后。每条命令只跑一轮，先猜一下，再看「进入 ping()」排在了哪一行。

| 参数 | 这次的条件 | 观察什么 |
| --- | --- | --- |
| `serial` | 主任务先等聊天结果，再调用健康检查 | 甲等订单时，谁会去调用 `ping()`？ |
| `pending` | 先创建甲乙两个任务，订单稍后到 | 主任务还在等甲时，乙能执行吗？ |
| `ready` | 仍然创建两个任务，提前发出订单通知 | 甲执行到 `await ready.wait()` 会停下来吗？ |
| `mixed` | 订单已就绪，拿到订单后还要等模型 | 乙赶上的是哪一段等待？ |

## 看日志

打开 `demo.py` 看 `main()`。每轮都有自己的 `ready`，用 `asyncio.Event` 表示订单是否就绪。订单未就绪时，`call_soon(deliver_order)` 安排事件循环下一轮调用通知函数。通知不依赖乙，实际项目中由订单服务返回数据。

`timeline.py` 用 `time.perf_counter_ns()` 计算相对时间，换算成微秒。先看每行左边的序号，再看谁在执行。相邻两行可能落在同一微秒。这里的耗时包含记录日志的开销，不能拿来估算接口延迟。

`demo.py` 的任何一轮都可以加 `--states`。方括号里是当时正在执行的任务或回调，最后一列始终是同一个 `chat()` 协程的状态。尤其看一下 `ready.set()` 之后，甲究竟有没有恢复。

## 验证

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -q
```

想验证测试有没有漏掉顺序调用，可以临时把 `tests/test_demo.py` 的 `test_ping_during_lookup()` 中的 `run_case("pending")` 换成 `run_case("serial")`。再跑一次，检查返回值的用例仍然通过，检查日志顺序的用例会失败。实验后改回 `pending`，确认全部通过。

这里验证的是 Python 3.12 默认调度方式下这段代码的执行顺序。检查真实 HTTP 请求在客户端等了多久，还需要把服务跑起来，另行记录发出请求和收到响应的时间。

## 参考

JavaScript 示例参考 MDN 的 [async 函数](https://developer.mozilla.org/zh-CN/docs/Web/JavaScript/Reference/Statements/async_function)和 [await 表达式](https://developer.mozilla.org/zh-CN/docs/Web/JavaScript/Reference/Operators/await)。

2026-12-19 按 Python 3.12 官方文档核对了[协程与任务](https://docs.python.org/zh-cn/3.12/library/asyncio-task.html)、[事件循环回调](https://docs.python.org/3.12/library/asyncio-eventloop.html#asyncio.loop.call_soon)、[Event](https://docs.python.org/zh-cn/3.12/library/asyncio-sync.html#asyncio.Event) 和[协程状态](https://docs.python.org/3.12/library/inspect.html#inspect.getcoroutinestate)。
