"""每轮只跟踪这笔咨询创建的任务，避免把 Uvicorn 的服务任务算进去。"""

import asyncio
from time import perf_counter

import httpx


# 每笔请求有一份独立记录。实验结束就释放，不在常驻服务里累积历史。
class Trace:
    def __init__(self) -> None:
        self.start = perf_counter()
        self.events: list[tuple[float, str]] = []
        # 下标 0 是订单，1 是库存。串行版没有创建子任务。
        self.tasks: list[asyncio.Task[str]] = []
        self.opened: dict[str, httpx.Response] = {}
        # 先存下准备返回那一刻的布尔值，后续再取消任务不会改变这份证据。
        self.done: list[bool] = []
        self.closed: dict[str, bool] = {}

    # 打印时再舍入，测试只比较先后顺序。
    def log(self, event: str) -> None:
        self.events.append((perf_counter() - self.start, event))

    # 路由的 finally 在正常返回和抛出 HTTPException 时都会运行。
    def snapshot(self) -> None:
        self.done = [task.done() for task in self.tasks]
        self.closed = {name: r.is_closed for name, r in self.opened.items()}
        self.log("/chat 准备返回")
        if not self.tasks:
            return
        for name, done in zip(("订单", "库存"), self.done, strict=True):
            if name in self.closed:
                state = f"响应已关闭={self.closed[name]}"
            else:
                state = "未打开响应"
            self.log(f"{name}任务已结束={done}，{state}")

    # 只输出第一笔咨询的时间线，后续复查在演示末尾单独汇总。
    def show(self) -> None:
        for seconds, message in self.events:
            print(f"{seconds * 1000:7.1f} ms  {message}")
