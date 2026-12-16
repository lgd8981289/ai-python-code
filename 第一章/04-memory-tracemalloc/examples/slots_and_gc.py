"""1.4 选读，比较日志对象的开销，观察仍被引用的对象和失去外部引用的环。"""

import gc
import tracemalloc
import weakref
from dataclasses import dataclass

from memory_lab.logs import CallLog, read_logs


# 字段和 CallLog 一样。这里让 Python 为这四个属性预留固定位置。
@dataclass(slots=True)
class SlottedLog:
    request_id: int
    elapsed_ms: int
    detail: str
    error: str | None


# 用同一份数据构造两组对象。字段的值都在追踪前准备好，避免重复测字符串。
def measure_objects(
    model: type[CallLog] | type[SlottedLog], source: list[CallLog]
) -> None:
    gc.collect()
    tracemalloc.start()
    try:
        rows = [
            model(log.request_id, log.elapsed_ms, log.detail, log.error)
            for log in source
        ]
        # 这里刻意在列表还存活时测量，比较相同条数的对象和列表开销。
        current, _peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    print(f"{model.__name__}  {len(rows)} 条  {current / 1024:.1f} KiB")


# 让两个节点互相引用。删除外部变量后，环内的引用依然存在。
class Node:
    def __init__(self) -> None:
        self.other: Node | None = None


# 弱引用让我们能观察对象是否还在，又不会把它额外留在内存里。
def show_collection() -> None:
    # 先看普通引用。即使删掉 log 变量，列表里仍有指向这个对象的引用。
    log = CallLog(1, 1500, "模拟慢请求")
    probe = weakref.ref(log)
    slow_logs = [log]
    del log
    gc.collect()
    print(f"列表还留着记录，手动回收后对象还在吗？{probe() is not None}")
    slow_logs.clear()
    gc.collect()
    print(f"清空列表再回收，对象还在吗？{probe() is not None}")

    # 暂停自动回收，才能稳定看到这个环在手动回收前后的状态。
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        left, right = Node(), Node()
        left.other, right.other = right, left
        node_probe = weakref.ref(left)
        del left, right
        print(f"只剩环内引用，手动回收前节点还在吗？{node_probe() is not None}")
        gc.collect()
        print(f"只剩环内引用，手动回收后节点还在吗？{node_probe() is not None}")
    finally:
        if was_enabled:
            gc.enable()


if __name__ == "__main__":
    print("LLM_MODE=mock，使用同一批日志的字段值")
    logs = list(read_logs(1))
    measure_objects(CallLog, logs)
    measure_objects(SlottedLog, logs)
    show_collection()
