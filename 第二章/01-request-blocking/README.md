# 2.1 用户 A 在等大模型，用户 B 能先拿到响应吗？

用户 A 请求 `/chat`，用户 B 只访问 `/ping`。用两种方式模拟同样长的等待，观察两个接口的响应顺序。服务使用 Python 3.12+、FastAPI、Uvicorn。固定为 `LLM_MODE=mock`，无需 API Key、容器或前端构建工具。

## 启动

从配套代码仓库根目录执行下面的命令。指定一个工作进程，让两个请求都由它处理。

```bash
cd 第二章/01-request-blocking
uv sync --locked
uv run uvicorn service_lab.app:app --host 127.0.0.1 --port 8000 --workers 1
```

Uvicorn 启动时加载 `src/service_lab/app.py`，找到命令中冒号后面的 FastAPI 应用 `app`。打开[本地聊天页面](http://127.0.0.1:8000/)，点「读完回答」。浏览器发出 `POST /chat`，FastAPI 根据 `@app.post("/chat")` 调用 `chat()`，再把返回的字典转成 JSON 交给页面。

## 同时发两个请求

保持服务运行，另开一个终端，在 Bash 或 Zsh 中执行下面的命令。每轮先发 A，稍后再发 B。A 模拟等待 1.5 秒，B 不调用模型，也不借连接。

```bash
base=http://127.0.0.1:8000
for mode in blocking async; do
  echo "$mode"
  curl -fsS -X POST "$base/chat?wait=$mode" -o /dev/null -w 'A  /chat  %{time_total}s\n' &
  chat_pid=$!
  sleep 0.2
  curl -fsS "$base/ping" -o /dev/null -w 'B  /ping  %{time_total}s\n'
  wait "$chat_pid"
done
```

看两轮中 B 的等待时间。在 `src/service_lab/app.py` 里，`blocking` 分支故意在异步函数里调用 `time.sleep()`，`async` 分支使用 `await asyncio.sleep()`。用完按 `Ctrl+C` 停止服务。

## 对照源码

- `src/service_lab/app.py` 在模块加载时创建池子，每次调用 `chat()` 时创建回答列表。
- `src/service_lab/streaming.py` 和 `src/service_lab/pool.py` 沿用 1.3 的回答流和连接池，保存在本节目录内，可独立运行。`conn-1` 等表示模拟借用的编号。
- `src/service_lab/index.html` 提供固定问题和两个按钮。`stop=true` 模拟后端已收到停止信号，验证提前退出后的归还过程。真实浏览器断连和上游取消留到第三章。

## 验证

在本节目录的另一个终端里执行。测试自建应用的测试客户端，无需另占端口。

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
uv run pytest -v
```

`tests/test_service.py` 覆盖健康检查、回答隔离和连接归还。两个请求的响应顺序用上面的双请求实验观察。
