"""给排队单独设置期限，只修改 ask 函数。"""

import asyncio
from collections.abc import Awaitable, Callable


# slots 是所有用户共用的名额。call_model() 代表发起一次模型调用。
# 若等待名额超过 wait_seconds 秒，抛出 TimeoutError，不能再调用模型。
# 拿到名额后，模型调用不再受排队期限影响，原样返回回答或传递异常。
# 请求成功、异常、取消之后，都不能多占或多还名额。
async def ask(
    slots: asyncio.Semaphore,
    call_model: Callable[[], Awaitable[str]],
    wait_seconds: float,
) -> str:
    raise NotImplementedError("请完成独立练习")
