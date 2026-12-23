"""通过实际借还名额检查容量。只在本轮没有新页面到来时执行。"""

import asyncio


# 先借走所有空闲名额，记下数量，再逐个归还。只有本地演示脚本做这项复查。
# Semaphore.locked() 为真表示下一个申请需要等待，无须访问私有计数器。
async def available(slots: asyncio.Semaphore) -> int:
    count = 0
    try:
        while not slots.locked():
            # 本轮没有排队者，立即取得名额，循环期间不会把执行权交给别的任务。
            await slots.acquire()
            count += 1
        return count
    finally:
        for _ in range(count):
            slots.release()
