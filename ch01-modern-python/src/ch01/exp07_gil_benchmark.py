"""第 1 章（1.6）：GIL 底层机制 6 组对照基准实验（CPU 密集 vs 阻塞 I/O）。"""

import os
import platform
import time
import unicodedata
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class BenchmarkRow:
    """单组并发实验耗时与加速比记录。"""

    workload: str
    executor: str
    elapsed_sec: float
    speedup: float


def cpu_heavy_task(iterations: int) -> int:
    """纯 Python 字节码计算循环（不会释放 GIL，用于暴露多线程争抢）。"""
    acc = 0
    for i in range(iterations):
        acc = (acc + (i * 3 + 1)) % 1_000_000_007
    return acc


def io_blocking_task(delay_sec: float) -> float:
    """阻塞 I/O 等待模拟（time.sleep 会主动释放 GIL）。"""
    time.sleep(delay_sec)
    return delay_sec


def _time_single_cpu(tasks: int, iters: int) -> float:
    t0 = time.perf_counter()
    for _ in range(tasks):
        cpu_heavy_task(iters)
    return time.perf_counter() - t0


def _time_thread_cpu(tasks: int, iters: int) -> float:
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=tasks) as pool:
        list(pool.map(cpu_heavy_task, [iters] * tasks))
    return time.perf_counter() - t0


def _time_process_cpu(tasks: int, iters: int) -> float:
    t0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=tasks) as pool:
        list(pool.map(cpu_heavy_task, [iters] * tasks))
    return time.perf_counter() - t0


def _time_single_io(tasks: int, delay_sec: float) -> float:
    t0 = time.perf_counter()
    for _ in range(tasks):
        io_blocking_task(delay_sec)
    return time.perf_counter() - t0


def _time_thread_io(tasks: int, delay_sec: float) -> float:
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=tasks) as pool:
        list(pool.map(io_blocking_task, [delay_sec] * tasks))
    return time.perf_counter() - t0


def _time_process_io(tasks: int, delay_sec: float) -> float:
    t0 = time.perf_counter()
    with ProcessPoolExecutor(max_workers=tasks) as pool:
        list(pool.map(io_blocking_task, [delay_sec] * tasks))
    return time.perf_counter() - t0


def run_benchmark_suite(
    cpu_tasks: int = 4,
    cpu_iters: int = 6_000_000,
    io_tasks: int = 8,
    io_delay: float = 0.25,
) -> list[BenchmarkRow]:
    """执行 6 组对照实验并返回完整耗时与加速比列表。"""
    cpu_single = _time_single_cpu(cpu_tasks, cpu_iters)
    cpu_thread = _time_thread_cpu(cpu_tasks, cpu_iters)
    cpu_proc = _time_process_cpu(cpu_tasks, cpu_iters)

    io_single = _time_single_io(io_tasks, io_delay)
    io_thread = _time_thread_io(io_tasks, io_delay)
    io_proc = _time_process_io(io_tasks, io_delay)

    return [
        BenchmarkRow("CPU密集", "单线程", cpu_single, 1.0),
        BenchmarkRow(
            "CPU密集",
            "多线程",
            cpu_thread,
            cpu_single / max(cpu_thread, 1e-6),
        ),
        BenchmarkRow(
            "CPU密集",
            "多进程",
            cpu_proc,
            cpu_single / max(cpu_proc, 1e-6),
        ),
        BenchmarkRow("I/O阻塞", "单线程", io_single, 1.0),
        BenchmarkRow("I/O阻塞", "多线程", io_thread, io_single / max(io_thread, 1e-6)),
        BenchmarkRow("I/O阻塞", "多进程", io_proc, io_single / max(io_proc, 1e-6)),
    ]


def _pad_display(text: str, width: int, align_right: bool = False) -> str:
    """按终端显示宽度补齐空格，保证中文与英文混排表格对齐。"""
    disp_len = sum(
        2 if unicodedata.east_asian_width(ch) in {"W", "F"} else 1 for ch in text
    )
    pad = max(width - disp_len, 0)
    return (" " * pad + text) if align_right else (text + " " * pad)


def main() -> None:
    """打印运行环境与 GIL 6 组对照实验统计表。"""
    print(
        f"[1.6 实验环境] Python={platform.python_version()}, "
        f"OS={platform.system()} {platform.machine()}, CPU核数={os.cpu_count()}"
    )
    rows = run_benchmark_suite()
    sep = "-" * 52
    print(sep)
    header = (
        f"{_pad_display('场景类型', 10)} | "
        f"{_pad_display('执行模式', 10)} | "
        f"{_pad_display('耗时(秒)', 10, True)} | "
        f"{_pad_display('相对单线程', 12, True)}"
    )
    print(header)
    print(sep)
    for row in rows:
        print(
            f"{_pad_display(row.workload, 10)} | "
            f"{_pad_display(row.executor, 10)} | "
            f"{row.elapsed_sec:>10.3f} | "
            f"{row.speedup:>11.2f}x"
        )
    print(sep)


if __name__ == "__main__":
    main()
