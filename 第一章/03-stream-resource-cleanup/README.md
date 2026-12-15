# 第 1 章（1.3）：Python 工程体系下的流式连接清理方案

本目录对应课程第 1 章 `1.3` 小节，全程采用 `LLM_MODE=mock` 纯本地模拟运行，用上限 3 条的模型连接池演示流式半途中断为什么会泄漏连接，以及如何用 `yield` + 上下文管理器在所有退出路径下安全释放连接。

## 文件说明

- `src/stream_cleanup/pool.py`：模拟固定容量的 `UpstreamConnectionPool` 与手写 `__enter__` / `__exit__` 的 `PooledConnectionScope`。
- `src/stream_cleanup/streaming.py`：DeepSeek 模拟流式生成器 `stream_deepseek_chunks` 与 `@contextmanager` 外层封装 `open_deepseek_stream`。
- `examples/pool_leak_demo.py`：反例脚本，演示 3 次中途 `break` 不关流直接把连接池打满抛出 `ConnectionPoolExhaustedError`，再逐个 `close()` 回收。
- `src/stream_cleanup/demo.py`：正例脚本，依次验证正常读完、连续 5 次半途停止（超越池上限 3）、发送中途抛 `ConnectionResetError` 三条路径。
- `tests/test_stream_cleanup.py`：覆盖连接池打满、暂停恢复、正常释放、连续中断、异常传播与懒执行未迭代 6 条单元测试。

## 环境初始化与运行

```bash
cd 第一章/03-stream-resource-cleanup
uv sync --locked
uv run python examples/pool_leak_demo.py
uv run python -m stream_cleanup.demo
```

## 规范、类型与测试验证

```bash
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest -v
```
