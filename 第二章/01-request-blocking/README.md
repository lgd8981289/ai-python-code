# 2.1 大模型响应慢，为什么连其他接口也跟着慢？

甲请求 `/chat`，乙只访问 `/ping`。换两种方式模拟同样长的等待，看看乙能否先收到响应。服务使用 Python 3.12+、FastAPI 和 Uvicorn。固定为 `LLM_MODE=mock`，无需 API Key、容器或前端构建工具。

## 启动

从配套代码仓库根目录执行下面的命令。指定一个工作进程，让两个请求都由它处理。

```bash
cd 第二章/01-request-blocking
uv sync --locked
uv run uvicorn service_lab.app:app --host 127.0.0.1 --port 8000 --workers 1
```

Uvicorn 启动时加载 `src/service_lab/app.py`，找到命令中冒号后面的 FastAPI 应用 `app`。保持终端运行，打开[本地聊天页面](http://127.0.0.1:8000/)。若 8000 已被占用，换一个空闲端口，并同步修改浏览器地址。用完按 `Ctrl+C` 停止服务。

## 在页面上看响应顺序

1. 点「读完回答」。浏览器发出 `POST /chat`，FastAPI 根据 `@app.post("/chat")` 调用 `chat()`，再把返回的字典转成 JSON。页面显示三段回答。点「只读第一段」会传入 `stop=true`。两次结束后当前占用都应为 0。
2. 保持「乙晚 200 ms」，点「运行两轮对照」。页面先发 `POST /chat?wait=blocking`，计时器到点就发 `GET /ping`，不用等甲返回。两条都完成后，页面把甲的参数换成 `wait=async`，重复实验。
3. 看终端中 `[乙] 进入 ping()` 的位置。第一轮在甲等待结束之后，第二轮在等待期间。再把乙的延迟换成 800 或 1200 毫秒，观察哪一轮的等待时间明显缩短。

每轮以甲发出请求为零点。图中起止时刻取整，耗时用浏览器的原始时间差计算，包含收取并解析 JSON 的时间。横条按相同刻度绘制，极短的响应至少显示 2 像素。保持标签页在前台，避免浏览器推迟计时器。如果提示「未重叠」，选 200 毫秒重跑。

对照实验会再发两次聊天请求，页面上半部分的借还计数会随之增加。刷新页面只请求首页和 `/stats`。如果改了 Python 源码，重启 Uvicorn 后再试，连接计数也会重新开始。

## 可选的终端对照

不方便使用浏览器时，保持服务运行，另开一个 Bash 或 Zsh 终端执行。第一条 curl 在后台运行，每行显示的是单次请求各自的总耗时。结合服务端日志看执行顺序。

```bash
base=http://127.0.0.1:8000
for mode in blocking async; do
  echo "$mode"
  curl -fsS -X POST "$base/chat?wait=$mode" -o /dev/null -w '甲  /chat  %{time_total}s\n' &
  chat_pid=$!
  sleep 0.2
  curl -fsS "$base/ping" -o /dev/null -w '乙  /ping  %{time_total}s\n'
  wait "$chat_pid"
done
```

## 对照源码

- `src/service_lab/app.py` 在模块加载时创建池子，每次调用 `chat()` 时创建回答列表。`time.sleep(1.5)` 故意阻塞事件循环所在的线程，`await asyncio.sleep(1.5)` 让甲暂停。两处都在借连接之前。浏览器向本机发送真实 HTTP 请求，后端用休眠模拟模型延迟，无法据此评估真实模型的速度。
- `src/service_lab/streaming.py` 和 `src/service_lab/pool.py` 沿用 1.3 的回答流和连接池，保存在本节目录内，可独立运行。`conn-1` 等表示模拟借用的编号。
- `src/service_lab/index.html` 的 `ask()` 读取单次回答，`compare()` 先后发起两个有重叠的请求，`timed()` 用同一个浏览器时钟记录每轮时间。这里是后端逐段读、前端一次收齐。`stop=true` 模拟后端已收到停止信号。浏览器断连与上游取消留到第三章。

## 把同步脚本接进异步路由

在本节目录运行下面的命令。不需要先启动页面服务，也不需要配置密钥。

```bash
uv run python examples/sdk_wait.py
```

`LLM_MODE=mock`。脚本用 FastAPI 的 `TestClient` 把两条请求交给同一个事件循环。模型 SDK 通过 HTTP 访问本机临时端口，模拟上游在独立线程里等 1.5 秒再返回固定回答。等上游收到甲的问题后，脚本才会发起乙的健康检查。

两轮都检查回答内容和 `/ping` 的结果。同步客户端直接在异步路由里等网络响应，甲拿到回答后乙才进入 `ping()`。换成异步客户端后，乙能在甲等回答期间进入。脚本按这两行日志对应的事件顺序做断言，不依赖固定耗时。

2026-12-19 核对了 [DeepSeek 的 Python 调用示例](https://api-docs.deepseek.com/zh-cn/)和 [OpenAI Python SDK 的异步用法](https://github.com/openai/openai-python#async-usage)。实验仅用兼容接口验证等待方式，不访问外部模型。

## 选读实验，等待与计算的六组对照

在本节目录执行下面的命令。可以先停掉服务，这组实验只使用 Python 标准库。

```bash
uv run python examples/benchmark.py
```

每组完成 4 个任务。等待组每个任务休眠 150 毫秒，计算组每个任务用纯 Python 做 200 万次循环。线程池和进程池各有 4 个工作单元，协程组使用同一个事件循环。先预热，再测 3 轮，每轮都核对四个返回值。计时从提交这一批工作开始，到收齐结果为止。

以下为一次本机实测，`LLM_MODE=mock`，Apple M1 Pro，macOS arm64，常规 CPython 3.12.13。表内单位均为毫秒。

| 任务 | 执行方式 | 第 1 轮 | 第 2 轮 | 第 3 轮 | 中位数 |
| --- | --- | ---: | ---: | ---: | ---: |
| 等待 | 串行 | 619.2 | 621.6 | 622.5 | 621.6 |
| 等待 | 线程 | 155.4 | 154.5 | 154.2 | 154.5 |
| 等待 | asyncio | 151.7 | 151.3 | 152.1 | 151.7 |
| 计算 | 串行 | 359.6 | 333.1 | 333.4 | 333.4 |
| 计算 | 线程 | 333.4 | 334.1 | 334.2 | 334.1 |
| 计算 | 进程 | 94.0 | 93.6 | 94.7 | 94.0 |

看同类任务内的差别。线程和协程能让多段等待重叠。纯 Python 计算在本次实验中用进程有收益，但这里已经预热，而且跨进程只传整数。实际项目里要一起测启动、排队和数据传输的开销。CPU 配额、任务大小、解释器构建和系统负载都会影响结果。

## 验证

在本节目录的另一个终端里执行。测试自建应用的测试客户端，无需另占端口。

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -v
```

`tests/test_service.py` 验证路由参数、回答隔离、连接归还和两种等待方式下的执行顺序。最后两条用例在同一个事件循环里直接调用处理函数，检查乙执行时甲是否已经结束。真实 HTTP 往返耗时看页面，不用固定的毫秒数判定测试是否通过。

## 技术资料

2026-12-18 核对。启动参数见 [Uvicorn 的工作进程配置](https://uvicorn.dev/settings/#production)。路由、参数和同步调用的执行位置见 [FastAPI 的第一个应用](https://fastapi.tiangolo.com/tutorial/first-steps/)、[查询参数](https://fastapi.tiangolo.com/tutorial/query-params/)和[异步函数与普通函数](https://fastapi.tiangolo.com/async/#very-technical-details)。

两种休眠分别见 [time.sleep](https://docs.python.org/3.12/library/time.html#time.sleep) 和 [asyncio.sleep](https://docs.python.org/3.12/library/asyncio-task.html#asyncio.sleep)。计算实验参照 [CPython 3.12 的 GIL 说明](https://docs.python.org/3.12/glossary.html#term-global-interpreter-lock)和[线程池与进程池](https://docs.python.org/3.12/library/concurrent.futures.html)。

想核对为什么释放 GIL 以后事件循环仍然会被阻塞，可以对照 [CPython 3.12 的休眠实现](https://github.com/python/cpython/blob/3.12/Modules/timemodule.c#L2094-L2105)、[释放解释器锁的宏](https://docs.python.org/3.12/c-api/init.html#releasing-the-gil-from-extension-code)和[事件循环与线程](https://docs.python.org/3.12/library/asyncio-dev.html#concurrency-and-multithreading)。
