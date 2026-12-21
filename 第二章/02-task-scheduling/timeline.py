"""按实际发生顺序记录时间，实验结束后再统一打印。"""

import asyncio
from dataclasses import dataclass
from time import perf_counter_ns


# 每一行保留相对时间、正在运行的任务、发生的事和甲的协程状态。
@dataclass(frozen=True)
class Entry:
    elapsed_us: int
    source: str
    message: str
    chat_state: str


# 每轮实验各有一条时间线。测试直接读取 entries，不用解析终端输出。
class Timeline:
    # main() 所在的任务记作「主」，便于与单独创建的甲、乙区分。
    def __init__(self) -> None:
        main = asyncio.current_task()
        self.main_name = main.get_name() if main else None
        self.entries: list[Entry] = []
        self.start_ns = perf_counter_ns()

    # call_soon 安排的普通回调运行时没有当前 Task，单独标成「回调」。
    def record(self, message: str, chat_state: str) -> None:
        elapsed_us = (perf_counter_ns() - self.start_ns) // 1000
        task = asyncio.current_task()
        if task is None:
            source = "回调"
        elif task.get_name() == self.main_name:
            source = "主"
        else:
            source = task.get_name()
        self.entries.append(Entry(elapsed_us, source, message, chat_state))

    # 换算成微秒后，两件事可能落在同一微秒。最左侧的序号保留先后关系。
    def show(self, *, states: bool = False) -> None:
        for index, entry in enumerate(self.entries, start=1):
            prefix = f"{index:02} {entry.elapsed_us:>5} μs [{entry.source}]"
            suffix = f"  {entry.chat_state}" if states else ""
            print(f"{prefix} {entry.message}{suffix}")
