# 第 1 章实验工程：现代 Python 工程规范与底层机制

本工程对应课程第 1 章（`1.1`～`1.6`），不涉及外部大模型 API 或容器依赖，零成本即可在本地跑通全部对比实验与静态检查。

## 环境初始化

确保本机已安装 `uv`（推荐 `>= 0.5`）：

```bash
cd ch01-modern-python
uv sync --python 3.12
```

## 逐节实验映射与运行命令

| 小节 | 对应文件 | 运行命令 | 核心观察点 |
| :--- | :--- | :--- | :--- |
| **1.1 正例** | `src/ch01/exp01_tooling.py` | `uv run python -m ch01.exp01_tooling` | `uv` 锁定环境、`Ruff` 与 `Pyright` 严格模式下全绿 |
| **1.1 反例** | `examples/type_error_demo.py` | `uv run pyright examples/type_error_demo.py` | 故意制造类型错误与未判空，观察静态检查精准报错拦截 |
| **1.2** | `src/ch01/exp02_pydantic_v2.py` | `uv run python -m ch01.exp02_pydantic_v2` | `Annotated`/`Pydantic v2` 畸形 JSON 定位与 5000 条反序列化耗时对比 |
| **1.3** | `src/ch01/exp03_retry_decorator.py` | `uv run python -m ch01.exp03_retry_decorator` | `@wraps` 签名保留对比 + 同步/异步通用指数退避重试日志 |
| **1.4** | `src/ch01/exp04_context_generator.py` | `uv run python -m ch01.exp04_context_generator` | 异常发生时连接资源必清理 + `list` 与 `yield` 处理 10 万条日志峰值内存对比 |
| **1.2 / 1.5** | `src/ch01/exp05_object_protocol.py` | `uv run python -m ch01.exp05_object_protocol` | `Protocol` 鸭子类型无需继承替换供应商（`1.2`）+ `__slots__` 50 万实例内存对比（`1.5`） |
| **1.5** | `src/ch01/exp06_memory_gc_leak.py` | `uv run python -m ch01.exp06_memory_gc_leak` | 引用计数、循环引用与 `gc.collect()`、`tracemalloc` 定位无界缓存泄漏行号 |
| **1.6** | `src/ch01/exp07_gil_benchmark.py` | `uv run python -m ch01.exp07_gil_benchmark` | 6 组对照（单线程/多线程/多进程 × CPU 密集/I/O 密集）揭示 GIL 真相 |
| **1.6 验收** | `tests/test_ch01_experiments.py` | `uv run pytest -v` | 一键跑通全章核心断言 |

## 代码规范与类型检查命令

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
```
