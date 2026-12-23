"""两个服务都在本机的同一个事件循环上，用同一只表记录请求经过的位置。"""

import asyncio
from collections.abc import Awaitable, Callable
from time import perf_counter

# HTTPX 调用异步回调时，传入事件名和该事件的附加信息。
Callback = Callable[[str, dict[str, object]], Awaitable[None]]

# 只展示排查用得到的事件。TCP 连接可能复用，所以有些请求没有建连记录。
NETWORK = {
    "connection.connect_tcp.started": "开始建连",
    "connection.connect_tcp.complete": "建连完成",
    "http11.send_request_headers.started": "开始发请求头",
    "http11.receive_response_headers.complete": "收到响应头",
    "http11.response_closed.complete": "响应关闭",
}


# 每轮实验各有一份日志。Z1 和 Z2 是张三的两次提问，L2 是李四的复查。
class Trace:
    def __init__(self) -> None:
        self.times: dict[tuple[str, str], float] = {}
        # 让脚本确认张三已经在等模型，不靠猜测网络要花多久来安排李四。
        self.waiting = {"Z1": asyncio.Event(), "Z2": asyncio.Event()}

    # 同一请求的每个观察点只记一次。打印留到所有请求结束后。
    def record(self, rid: str, event: str) -> None:
        key = (rid, event)
        if key in self.times:
            raise ValueError(f"记录重复：{key}")
        self.times[key] = perf_counter()

    # 每次请求都绑定自己的编号。只记录事件名，不输出请求头或订单内容。
    def network(self, rid: str) -> Callback:
        async def trace(name: str, info: dict[str, object]) -> None:
            if name in NETWORK:
                self.record(rid, NETWORK[name])

        return trace

    # 使用原始读数求时间差，最后再四舍五入。
    def ms(self, rid: str, start: str, end: str) -> float:
        return (self.times[rid, end] - self.times[rid, start]) * 1000

    # 按实际发生顺序展示。编号随请求传到订单服务，方便对照两端的记录。
    def show(self) -> None:
        zero = self.times["Z1", "进入 /chat"]
        for (rid, event), when in self.times.items():
            user = "张三" if rid.startswith("Z") else "李四"
            print(f"{(when - zero) * 1000:7.1f} ms  [{user} {rid}] {event}")

        if ("L1", "拿到订单") in self.times:
            total = self.ms("L1", "开始查订单", "拿到订单")
            service = self.ms("L1", "订单服务收到请求", "订单服务准备返回")
            print(
                f"李四 L1  聊天服务查订单 {total:.1f} ms  订单服务处理 {service:.1f} ms"
            )
