"""把两端的实测时间放在一起，供页面回放和终端打印。"""

import asyncio
from dataclasses import asdict, dataclass, field
from time import perf_counter

# 第二、三轮允许同时进行的模型调用数。
MAX_CALLS = 3


# 同一位用户在时间轴上占一行。尚未发生的事用 None 表示。
@dataclass
class Turn:
    # 根据进入 /chat 的先后编号，第一位进来的用户记作 01。
    user: int
    entered: float
    # started 是后端开始调用，received 是模拟模型收到 HTTP 请求。
    started: float | None = None
    received: float | None = None
    # 读到响应头还不代表拿到了完整回答。
    headers: float | None = None
    closed: float | None = None
    # ended 在退出名额管理范围后记录。状态码由 /chat 决定。
    ended: float | None = None
    status: int | None = None
    reason: str = ""


# 每轮实验只创建一次。10 个 /chat 请求会使用同一个对象。
@dataclass
class ChatRound:
    number: int
    # 第一轮直接调用模型。第二、三轮共用 3 个名额。
    slots: asyncio.Semaphore | None = field(init=False)
    # 计时从实验脚本开始发请求算起，单位为秒。
    origin: float = field(default_factory=perf_counter)
    turns: list[Turn] = field(default_factory=list[Turn])
    # 等模型收到第一批请求再测 /ping。
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    ping_start: float | None = None
    ping_end: float | None = None
    finished: float | None = None
    error: str = ""

    # 三轮只在这里决定是否需要排队。所有用户拿到同一个信号量。
    def __post_init__(self) -> None:
        self.slots = None
        if self.number != 1:
            self.slots = asyncio.Semaphore(MAX_CALLS)

    # 同一台机器上两个服务共用这只钟，便于比较事件的先后顺序。
    def now(self) -> float:
        return perf_counter() - self.origin

    # 按实际进入、退出调用的时间计数，不把配置的上限当成实测峰值。
    def peak(self) -> int:
        changes: list[tuple[float, int]] = []
        for turn in self.turns:
            if turn.started is not None:
                changes.append((turn.started, 1))
                if turn.ended is not None:
                    changes.append((turn.ended, -1))
        active = peak = 0
        for _, delta in sorted(changes):
            active += delta
            peak = max(peak, active)
        return peak

    # 页面只能读到记录。拖动时间轴不会改变后端的运行状态。
    def snapshot(self) -> dict[str, object]:
        return {
            "number": self.number,
            "elapsed": self.finished if self.finished is not None else self.now(),
            "done": self.finished is not None,
            "error": self.error,
            "peak": self.peak(),
            "ping_start": self.ping_start,
            "ping_end": self.ping_end,
            "turns": [asdict(turn) for turn in self.turns],
        }
