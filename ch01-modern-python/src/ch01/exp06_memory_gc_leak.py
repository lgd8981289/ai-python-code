"""第 1 章（1.5）：引用计数、循环引用 GC 回收与无界缓存内存泄漏定位。"""

import gc
import sys
import tracemalloc


class CycleNode:
    """用于制造互相引用的节点对象。"""

    def __init__(self, label: str) -> None:
        self.label = label
        self.peer: CycleNode | None = None


_UNBOUNDED_CACHE: dict[int, bytes] = {}


def inspect_refcount_demo() -> tuple[int, int]:
    """展示别名绑定与解绑对 sys.getrefcount 引用计数的直接影响。"""
    payload = [1, 2, 3]
    # 调用 getrefcount 本身会临时加 1 次参数引用
    count_one = sys.getrefcount(payload)
    alias = payload
    count_two = sys.getrefcount(payload)
    del alias
    return count_one, count_two


def demonstrate_cycle_collection() -> tuple[int, int]:
    """关闭自动 GC 后制造循环引用，再用 gc.collect() 精确清扫。"""
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        gc.collect()
        node_a = CycleNode("A")
        node_b = CycleNode("B")
        node_a.peer = node_b
        node_b.peer = node_a

        # 查看 node_a 被哪些对象引用（此时包含局部变量和 node_b）
        referrer_count = len(gc.get_referrers(node_a))
        del node_a
        del node_b

        # 自动 GC 关闭期间，相互引用导致计数永不归零，必须由循环检测器回收
        collected = gc.collect()
        return referrer_count, collected
    finally:
        if was_enabled:
            gc.enable()


def _append_to_leaky_cache(iterations: int) -> None:
    """刻意制造全局字典无淘汰增长的真实生产泄漏行。"""
    padding = b"x" * 1000
    for idx in range(iterations):
        _UNBOUNDED_CACHE[idx] = f"prompt_{idx:05d}:".encode() + padding


def profile_cache_leak(iterations: int = 8_000) -> list[str]:
    """通过 tracemalloc 前后快照对比精确定位内存上涨的源文件与行号。"""
    _UNBOUNDED_CACHE.clear()
    gc.collect()
    tracemalloc.start()
    snapshot_before = tracemalloc.take_snapshot()

    _append_to_leaky_cache(iterations)

    snapshot_after = tracemalloc.take_snapshot()
    top_diffs = snapshot_after.compare_to(snapshot_before, "lineno")
    tracemalloc.stop()

    report_lines = [str(stat) for stat in top_diffs[:3]]
    _UNBOUNDED_CACHE.clear()
    gc.collect()
    return report_lines


def main() -> None:
    """运行引用计数、循环引用回收与内存泄漏快照定位实验。"""
    c1, c2 = inspect_refcount_demo()
    print(f"[1.5 引用计数] 单引用(含参数临时引用)={c1} -> 增加 alias 后={c2}")

    referrers, collected = demonstrate_cycle_collection()
    print(
        f"[1.5 循环引用] 删除变量前引用数={referrers}, "
        f"gc.collect() 回收对象数={collected}"
    )

    print("[1.5 tracemalloc 快照对比 Top-3 增长点]")
    for line in profile_cache_leak(8_000):
        print(f"  {line}")


if __name__ == "__main__":
    main()
