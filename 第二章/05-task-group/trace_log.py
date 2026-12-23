"""保存一次打开商品详情页的记录。所有时间都从详情接口开始处理时算起。"""

import asyncio
from time import perf_counter

import httpx


# 每个页面有独立的记录。脚本结束后释放，避免在常驻服务里累积响应引用。
class Trace:
    def __init__(self) -> None:
        self.start = perf_counter()
        self.events: list[tuple[float, str]] = []
        # 串行版直接在路由任务里执行。保留它的身份，避免误把路由当成子任务。
        self.owner = asyncio.current_task()
        self.tasks: dict[str, asyncio.Task[object]] = {}
        self.opened: dict[str, httpx.Response] = {}
        self.pending: list[str] = []
        self.unclosed: list[str] = []

    # 使用同一个单调时钟记录开始、结束和取消，展示时才将时间转成毫秒。
    def log(self, message: str) -> None:
        self.events.append((perf_counter() - self.start, message))

    # 在申请名额之前就登记任务，排队时被取消也能跟踪到。
    def begin(self, name: str) -> None:
        task = asyncio.current_task()
        if task is not None and task is not self.owner:
            self.tasks[name] = task
        self.log(f"{name}申请名额")

    # 在路由的 finally 中复制当时的检查结果，和脚本后面的复查分开。
    def snapshot(self) -> None:
        self.pending = [n for n, t in self.tasks.items() if not t.done()]
        self.unclosed = [n for n, r in self.opened.items() if not r.is_closed]
        self.log("详情接口准备返回")
        self.log("未结束的任务  " + ("、".join(self.pending) or "无"))
        self.log("未关闭的响应  " + ("、".join(self.unclosed) or "无"))

    # 每一行的时间是相对起点的读数，不能把这些读数相加。
    def show(self) -> None:
        for seconds, message in self.events:
            print(f"{seconds * 1000:7.1f} ms  {message}")
