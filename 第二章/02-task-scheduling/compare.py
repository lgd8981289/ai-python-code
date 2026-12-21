"""与 compare.js 对照，在 Python 3.12 默认事件循环中观察 A、B 的先后顺序。"""

import argparse
import asyncio
import os
from time import perf_counter_ns


# 每次运行只选一种写法，两个请求互相独立，都在当前线程上执行。
async def main(case: str) -> list[tuple[int, str]]:
    cache = {"A": "数据 A", "B": "数据 B"}
    rows: list[tuple[int, str]] = []
    start = perf_counter_ns()

    # 记下相对起点的微秒数，全部结束后再打印，避免终端输出影响后面的计时。
    def log(message: str) -> None:
        rows.append(((perf_counter_ns() - start) // 1000, message))

    # 数据已在内存里，直接返回。这个协程没有需要暂停的地方。
    async def read_cache(name: str) -> str:
        return cache[name]

    # 和 JS 的 load() 对应。Python 的 asyncio.sleep() 接收的是秒。
    async def load(name: str, seconds: float) -> None:
        log(f"{name} 开始")
        if case == "ready":
            await read_cache(name)
        else:
            await asyncio.sleep(seconds)
        log(f"{name} 结束")

    if case == "direct":
        # 拿到两个协程对象，等主任务执行到各自的 await 才会进入函数。
        a = load("A", 0.1)
        b = load("B", 0.02)
    else:
        # 让事件循环可以分别调度 A、B，主任务只负责等结果。
        a = asyncio.create_task(load("A", 0.1))
        b = asyncio.create_task(load("B", 0.02))

    # 三轮的最后三行都相同。特别留意 B 是否在主任务等 A 时执行。
    log("准备等 A")
    await a
    await b
    return rows


# 不需要 FastAPI、外部 API 或密钥。每轮使用独立的事件循环。
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("direct", "tasks", "ready"))
    case = parser.parse_args().case
    if os.getenv("LLM_MODE", "mock") != "mock":
        parser.error("本节只支持本地实验，请设置 LLM_MODE=mock")
    print(f"LLM_MODE=mock  {case}")
    for elapsed, message in asyncio.run(main(case)):
        print(f"{elapsed:>6} μs  {message}")
