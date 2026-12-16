"""生成模拟调用日志，统计慢请求并按需保留详情。"""

from collections import deque
from collections.abc import Generator
from dataclasses import dataclass

BATCH_SIZE = 10_000
PAGE_SIZE = 100
SLOW_MS = 1_000


# 和 1.2 一样，用 dataclass 把一次请求的几个字段放在一起。
@dataclass
class CallLog:
    request_id: int  # 递增的模拟请求编号，方便核对先后顺序
    elapsed_ms: int  # 请求耗时，单位为毫秒
    detail: str  # 模拟排查用的上下文，不含真实用户数据
    error: str | None = None  # 只留异常摘要，成功时没有异常


# 两种容器都能 append。区别在于满 100 条后，最早的记录还在不在。
type History = list[CallLog] | deque[CallLog]


# 每次取一条才创建一条。size 可调小，用来验证不足一整批时的行为。
def read_logs(batch: int, size: int = BATCH_SIZE) -> Generator[CallLog, None, None]:
    if batch < 1 or not 0 <= size <= BATCH_SIZE:
        raise ValueError("批次从 1 开始，每批允许 0 到 10,000 条日志")

    # 第 1 批编号 1～10000，第 2 批编号 10001～20000，依次类推。
    first_id = (batch - 1) * BATCH_SIZE + 1
    for request_id in range(first_id, first_id + size):
        # 每 10 条里有 1 条慢请求。这里只生成耗时字段，不让程序真的等待。
        elapsed_ms = 1500 if request_id % 10 == 0 else 120
        # 每条都有独立的详情字符串。用固定长度的填充文字代替真实内容。
        detail = f"req-{request_id:08d} " + "x" * 480
        # 每 50 条里有 1 条模拟超时，其他慢请求也可能正常返回。
        error = "TimeoutError" if request_id % 50 == 0 else None
        yield CallLog(request_id, elapsed_ms, detail, error)


# 每次模型调用结束后检查一条记录。返回值供统计慢请求总数用。
def record_call(log: CallLog, slow_logs: History | None) -> bool:
    if log.elapsed_ms <= SLOW_MS:
        return False
    # 对照实验传 None 只计数。空列表也要能收到第一条慢请求。
    if slow_logs is not None:
        slow_logs.append(log)
    return True


# 处理一批，只返回慢请求总数。调用方决定是否跨批次保留明细。
def process_batch(
    batch: int,
    *,
    load_all: bool = False,
    slow_logs: History | None = None,
    size: int = BATCH_SIZE,
) -> int:
    # 先拿到生成器。只有整批读取的对照实验会先转成列表。
    rows = read_logs(batch, size)
    if load_all:
        rows = list(rows)

    count = 0
    for log in rows:
        if record_call(log, slow_logs):
            count += 1
    return count


# 两版都按时间从早到晚返回最近 100 条。页面拿到的是独立的列表。
def recent_page(slow_logs: History) -> list[CallLog]:
    if isinstance(slow_logs, list):
        # 取最后 100 条，不会删掉原列表中的旧记录。
        return slow_logs[-PAGE_SIZE:]
    # 修复版使用 deque(maxlen=PAGE_SIZE)，队列本身就只剩需要的记录。
    return list(slow_logs)
