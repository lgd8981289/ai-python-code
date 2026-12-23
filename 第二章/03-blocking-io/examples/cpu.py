"""选读。把本地纯 Python 计算交给独立进程，观察事件循环能否先执行 ping。"""

import asyncio
import os
from concurrent.futures import ProcessPoolExecutor


# 只传入一个整数，模拟批量计算。进程池要求该函数能被子进程导入。
def calculate(count: int) -> int:
    return sum(i * i for i in range(count))


# 两轮都让计算排在前面，ping 紧随其后。观察它们实际执行的先后。
async def compare(pool: ProcessPoolExecutor | None, count: int) -> int:
    async def report() -> int:
        print("开始计算")
        if pool is None:
            result = calculate(count)
        else:
            # 等子进程给出结果时，事件循环可以先去处理其他请求。
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(pool, calculate, count)
        print("计算结束")
        return result

    async def ping() -> None:
        print("进入 ping()")

    job = asyncio.create_task(report())
    check = asyncio.create_task(ping())
    await check
    return await job


# 在多次请求之间复用进程池。这里只比较调度顺序，不能据此推断计算会加速。
async def main(pool: ProcessPoolExecutor) -> None:
    count = 2_000_000
    print("直接计算")
    direct = await compare(None, count)
    print("进程池计算")
    separate = await compare(pool, count)
    if direct != separate:
        raise ValueError("两轮计算结果不一致")
    print("两轮计算结果相同")


# 入口保护避免子进程导入脚本时重复创建进程池。
if __name__ == "__main__":
    if os.getenv("LLM_MODE", "mock") != "mock":
        raise SystemExit("本节只支持本地实验，请设置 LLM_MODE=mock")
    print("LLM_MODE=mock")
    with ProcessPoolExecutor(max_workers=1) as pool:
        asyncio.run(main(pool))
