"""客户端、模拟上游和服务端在不同线程里，统一用同一台机器的单调时钟计时。"""

import os
import sys
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter_ns


# 一个事件只记录一次。线程编号用于确认 SDK 到底在哪条线程上执行。
@dataclass(frozen=True)
class Mark:
    timestamp: int
    pid: int
    thread: int


# 一轮只发一次聊天请求。每个探测请求使用自己的编号，避免把两次 pong 混在一起。
class Trace:
    def __init__(self) -> None:
        self.marks: dict[str, Mark] = {}
        self.lock = threading.Lock()
        self.stack: list[str] = []

    # 持锁时只记时间和执行位置。等请求都结束了再打印，避免终端影响先后顺序。
    def record(self, event: str) -> None:
        with self.lock:
            if event in self.marks:
                raise ValueError(f"事件重复了：{event}")
            self.marks[event] = Mark(
                perf_counter_ns(), os.getpid(), threading.get_ident()
            )

    # 取时间差时用原始纳秒值，打印前再换算成毫秒。
    def ms(self, start: str, end: str) -> float:
        return (self.marks[end].timestamp - self.marks[start].timestamp) / 1_000_000

    # 本地调试专用。客户端和服务端同进程、不同线程，才能这样观察服务端。
    # 只采样一次，只保留 app.py 中的代码位置，不保存帧或请求参数。
    def sample_loop(self) -> None:
        with self.lock:
            loop_thread = self.marks["order.start"].thread
        # sys 文档列出的 CPython 调试接口。仅在本地实验中查看同进程线程。
        frames = sys._current_frames()  # pyright: ignore[reportPrivateUsage]
        frame = frames.get(loop_thread)
        del frames
        if frame is None:
            raise RuntimeError("采样时找不到运行事件循环的线程")
        for item in traceback.extract_stack(frame):
            if Path(item.filename).name == "app.py":
                self.stack.append(f"app.py:{item.lineno}  {item.line}")
