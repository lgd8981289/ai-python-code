"""复现慢请求列表的增长，用快照定位分配，再验证修复后的页面。"""

import gc
import linecache
import tracemalloc
from collections import deque
from pathlib import Path

from memory_lab import logs
from memory_lab.logs import PAGE_SIZE, CallLog, History, process_batch, recent_page

ROUNDS = 5
KIB = 1024  # tracemalloc 返回字节数，除以 1024 转成 KiB。


# 每组独立开始追踪。同一组的 5 轮共用一个容器，模拟一直运行的服务。
def show_rounds(
    name: str, *, load_all: bool = False, slow_logs: History | None = None
) -> None:
    # 先刷出缓冲区，避免重定向输出时缓冲字节混入 tracemalloc 读数。
    print(f"\n【{name}】", flush=True)
    gc.collect()  # 仅在组与组之间清理环境，不在每轮结束时清空业务数据。
    tracemalloc.start()
    try:
        for batch in range(1, ROUNDS + 1):
            # 将峰值记为当前占用，上一轮留下的对象依然在。
            tracemalloc.reset_peak()
            count = process_batch(batch, load_all=load_all, slow_logs=slow_logs)
            # 函数已返回，局部变量 rows 不会被测量代码意外留住。
            current, peak = tracemalloc.get_traced_memory()

            # 先测量再查看页面。只保存数量，不额外保留一份明细。
            info = f"第 {batch} 轮  慢请求={count}"
            if slow_logs is not None:
                page_size = len(recent_page(slow_logs))
                info += f"  页面={page_size}  后端保留={len(slow_logs)}"
            # 立即刷出本轮输出，保持交互终端与管道/重定向测出的读数一致。
            print(
                f"{info}  轮末={current / KIB:.1f} KiB  峰值={peak / KIB:.1f} KiB",
                flush=True,
            )
    finally:
        tracemalloc.stop()


# 另跑一次相同的输入，避免把保存快照的开销放进上面的峰值对照。
def growth_by_line(slow_logs: History) -> list[tracemalloc.StatisticDiff]:
    gc.collect()
    tracemalloc.start()
    try:
        process_batch(1, slow_logs=slow_logs)
        first = tracemalloc.take_snapshot()
        for batch in range(2, ROUNDS + 1):
            process_batch(batch, slow_logs=slow_logs)
        last = tracemalloc.take_snapshot()
    finally:
        tracemalloc.stop()

    # 方向是最后一轮减第一轮。只看业务文件里净占用增加的行。
    stats = last.compare_to(first, "lineno")
    return [
        stat
        for stat in stats
        if stat.traceback[0].filename == logs.__file__ and stat.size_diff > 0
    ]


# 使用当前文件的真实行号和代码，便于读者在编辑器中找到分配位置。
def show_growth(name: str, slow_logs: History) -> None:
    print(f"\n【{name}，第 {ROUNDS} 轮减第 1 轮】")
    stats = growth_by_line(slow_logs)
    if not stats:
        print("logs.py 中没有净增长的代码行")
    for stat in stats[:3]:
        frame = stat.traceback[0]
        source = linecache.getline(frame.filename, frame.lineno).strip()
        print(
            f"{Path(frame.filename).name}:{frame.lineno}  "
            f"{stat.size_diff / KIB:+.1f} KiB  {stat.count_diff:+d} 块"
        )
        print(f"    {source}")


# 对照每轮的页面内容，防止只降低内存却改变了返回的记录或顺序。
def check_pages() -> None:
    original: list[CallLog] = []
    fixed: deque[CallLog] = deque(maxlen=PAGE_SIZE)
    # 最后一轮只读 30 条日志，其中只有 3 条慢请求。
    for batch in range(1, ROUNDS + 2):
        size = logs.BATCH_SIZE if batch <= ROUNDS else 30
        old_count = process_batch(batch, slow_logs=original, size=size)
        new_count = process_batch(batch, slow_logs=fixed, size=size)
        assert new_count == old_count
        assert recent_page(original) == recent_page(fixed)
        assert len(fixed) <= PAGE_SIZE
        if batch == ROUNDS + 1:
            # 只来了 3 条新记录，留在队列里的其余记录应该全来自上一批。
            previous = sum(log.request_id <= ROUNDS * logs.BATCH_SIZE for log in fixed)
            assert new_count == 3 and previous == 97
            print(f"再追加 {new_count} 条慢请求，页面仍有上批的 {previous} 条")
    print("每轮慢请求总数、最近 100 条的内容和顺序均一致")


# 先复现慢请求持续积累的问题，再对比修复前后的内存和页面内容。
def main() -> None:
    print("LLM_MODE=mock，每轮 10,000 条日志，耗时超过 1 秒算慢请求")
    show_rounds("原版，列表保存慢请求", slow_logs=[])
    show_growth("原版", [])
    show_rounds("修复版，只保留最近 100 条", slow_logs=deque(maxlen=PAGE_SIZE))
    show_growth("修复版", deque(maxlen=PAGE_SIZE))
    print("\n【核对页面】")
    check_pages()


if __name__ == "__main__":
    main()
