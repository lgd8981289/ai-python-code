# 2.3 异步路由中的同步阻塞排查

本节演示如何排查 FastAPI 异步接口中的同步阻塞。先通过并发请求复现延迟，再结合 `asyncio` 的慢回调告警、分段计时和调用栈定位到具体代码。最后用同一笔订单验证两种修复方法。

## 复现和复测

在代码仓库根目录执行下面的命令。使用 Python 3.12 和 uv。脚本默认并且只支持 `LLM_MODE=mock`，无需密钥、数据库或另起终端。订单和模型接口都通过本机随机端口访问，实验结束后服务自动退出。

```bash
cd 第二章/03-blocking-io
uv sync --locked
uv run python demo.py before --debug
uv run python demo.py thread --debug
uv run python demo.py async --debug
```

三轮实验都用同一笔虚构订单。模拟服务收到订单请求后等 1 秒，收到模型请求后等 1.5 秒。它会核对传给模型的问题和订单，返回固定的换货答复。脚本会检查甲的订单和回答以及乙的每一次 `pong`。

| 参数 | `app.py` 里怎么查订单 | 先看哪两行 |
| --- | --- | --- |
| `before` | 在协程里直接调用同步 SDK | 「拿到订单」在「乙1 进入 ping()」之前 |
| `thread` | 通过 `asyncio.to_thread()` 把同一个 SDK 交给工作线程 | 「乙1 收到 pong」在「拿到订单」之前，SDK 和事件循环的线程编号不同 |
| `async` | 通过 `httpx.AsyncClient` 请求同一个 HTTP 接口 | 「乙1 收到 pong」在「拿到订单」之前，没有同步 SDK 的线程编号 |

再看乙第二次请求。三轮实验中，模型调用一直用异步客户端，乙都应该在甲拿到模型回答前收到第二个 `pong`。比较线程编号时只看同一轮，每次运行都会重新启动服务。

## 读懂一次运行

1. 先看 `app.py` 里的 `chat()` 和 `get_order()`。`before` 与 `thread` 调用的是同一个 `OrderSDK.get_order()`，只有执行这个方法的线程发生了变化。
2. 再看 `demo.py` 里的 `run()`。甲和乙各有一个客户端，乙先预热连接，再单独访问一次。每次收到模拟服务的通知，乙等约 200 毫秒发出请求。`乙1` 和 `乙2` 表示同一个客户端在不同时间发出的两次请求。
3. `local_servers.py` 启动单个 Uvicorn 实例和本地模拟服务。两个客户端、聊天服务、模拟服务在同一进程的不同线程里运行。甲乙通过真实的 TCP 连接访问同一个 FastAPI 事件循环。若乙错过了预定的探测时间，脚本会报错，重新跑一轮即可。
4. `trace_log.py` 用 `time.perf_counter_ns()` 记下时间。左侧的毫秒数以甲发出请求为零点。各段耗时由原始时间差换算，打印时保留一位小数，跟直接相减可能相差 0.1 毫秒。优先比较事件顺序，各次的毫秒数会变。

本地模拟只验证请求处理顺序、客户端等待和返回内容，不能用来估算线上吞吐量或评价大模型回答质量。

## 告警和调用栈怎么来的

本节脚本的 `--debug` 同时做了两件事。

- `app.py` 在应用启动时打开 [asyncio 调试模式](https://docs.python.org/3.12/library/asyncio-dev.html#debug-mode)，把慢回调告警阈值设成 0.1 秒。`chat()` 为当前任务设置了 `chat-A1024` 这个名字。告警里的 `took` 记录这次执行耗时，完整请求可能经历多次暂停和恢复。环境较忙时也可能出现其他告警。
- `demo.py` 在乙第一次发出请求前调用 `Trace.sample_loop()`。通过 [`sys._current_frames()`](https://docs.python.org/3.12/library/sys.html#sys._current_frames) 取得同一进程中事件循环线程的栈帧，再用 [`traceback.extract_stack()`](https://docs.python.org/3.12/library/traceback.html#traceback.extract_stack) 提取调用位置。输出仅保留 `app.py` 里的行号和代码。这段本地调试代码无法直接采集另一进程的调用栈。一次采样可能碰巧错过目标函数，单凭没采到某一行不能断定阻塞已经消失。

想验证乙的等待跟调试开关有没有关系，可以再执行 `uv run python demo.py before`。这次只看客户端记录的发出、收到和总耗时。

## 选读和验证

同步 SDK 在工作线程里等待网络响应，线程池容量有限。取消等待它的协程，也不能保证已在运行的线程立即停止。接入实际项目时要核对 SDK 是否支持多线程使用，并设置网络超时。也可以对照 [FastAPI 对普通函数的处理](https://fastapi.tiangolo.com/async/#other-utility-functions)、[`asyncio.to_thread()`](https://docs.python.org/3.12/library/asyncio-task.html#asyncio.to_thread) 和 [HTTPX 异步客户端](https://www.python-httpx.org/async/)。

纯 Python 计算的例子单独放在 `examples/cpu.py`。执行 `uv run python examples/cpu.py`，看「进入 ping()」排在「计算结束」之前还是之后。这里的 `ping()` 只是同一事件循环里的另一个任务。示例用 [`run_in_executor()`](https://docs.python.org/3.12/library/asyncio-eventloop.html#asyncio.loop.run_in_executor) 把计算交给一个子进程，只验证调度顺序和计算结果。要评估计算能否提速，还得考虑进程启动、参数传递和结果传回的时间。

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -q
```

`tests/test_blocking.py` 缩短了模拟服务的等待时间，保留真实的 HTTP 请求。测试检查修复前后的事件顺序、线程和结果，不依赖正文中的毫秒数。
