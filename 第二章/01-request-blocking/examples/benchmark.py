"""2.1 选读。四份相同工作分别要等多久？仅用标准库，在本机独立运行。"""

import asyncio
import multiprocessing
import platform
import statistics
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

# 每组都处理四份任务。把等待和计算分开，避免拿两种不同的工作比快慢。
JOBS = 4
SECONDS = 0.15
STEPS = 2_000_000
REPEATS = 3


# 任务编号随结果返回，计时结束后可以核对顺序和数量。
def wait_sync(number: int) -> int:
    time.sleep(SECONDS)
    return number


# 对照上面的同步等待。间隔完全一样，这里让事件循环安排其他任务。
async def wait_async(number: int) -> int:
    await asyncio.sleep(SECONDS)
    return number


# gather 一次交给事件循环四个等待任务，全部完成后按传入顺序收集结果。
async def wait_together() -> list[int]:
    return await asyncio.gather(*(wait_async(i) for i in range(JOBS)))


# 用纯 Python 循环做一批整数运算。只传入编号、传出一个整数，
# 不把大型数组的跨进程复制时间混进本次实验。
def calculate(number: int) -> int:
    total = 0
    for i in range(STEPS):
        total += (i + number) % 97
    return total


# 每次从提交整批任务开始计时，到拿齐四个结果为止。校验放在计时之外。
def measure(name: str, run: Callable[[], list[int]], expected: list[int]) -> None:
    samples: list[float] = []
    for _ in range(REPEATS):
        start = time.perf_counter()
        actual = run()
        samples.append((time.perf_counter() - start) * 1000)
        if actual != expected:
            raise ValueError(f"{name} 的结果不一致：{actual}")
    values = "  ".join(f"{sample:.1f}" for sample in samples)
    print(f"{name}  {values}  中位数 {statistics.median(samples):.1f} ms")


def main() -> None:
    python = f"{platform.python_implementation()} {platform.python_version()}"
    print(f"LLM_MODE=mock | {python}")
    print(f"{platform.system()} {platform.machine()} | 每组 {JOBS} 个任务，单位 ms")
    print(f"每个任务等待 {SECONDS} 秒，或计算 {STEPS} 次。先预热，再测 {REPEATS} 轮。")
    numbers = list(range(JOBS))
    # 串行算出参照结果。线程和进程都必须交回同样的四个数。
    expected = [calculate(i) for i in numbers]
    # spawn 让子进程重新导入模块。在不同系统上都从 main() 启动进程池。
    context = multiprocessing.get_context("spawn")
    with (
        ThreadPoolExecutor(max_workers=JOBS) as threads,
        ProcessPoolExecutor(max_workers=JOBS, mp_context=context) as processes,
        asyncio.Runner() as runner,
    ):
        # 预先运行一批，避免把第一次建线程、启动子进程和建事件循环算进去。
        # map 返回迭代器，用 list 读完才算这一批完成。
        list(threads.map(wait_sync, numbers))
        list(processes.map(wait_sync, numbers))
        runner.run(wait_together())

        measure("等待 / 串行", lambda: [wait_sync(i) for i in numbers], numbers)
        measure("等待 / 线程", lambda: list(threads.map(wait_sync, numbers)), numbers)
        measure("等待 / 协程", lambda: runner.run(wait_together()), numbers)

        measure("计算 / 串行", lambda: [calculate(i) for i in numbers], expected)
        measure("计算 / 线程", lambda: list(threads.map(calculate, numbers)), expected)
        measure(
            "计算 / 进程", lambda: list(processes.map(calculate, numbers)), expected
        )


# 子进程导入 calculate 时会跳过这里，避免每个子进程又开一组进程。
if __name__ == "__main__":
    main()
