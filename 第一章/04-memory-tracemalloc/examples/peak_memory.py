"""1.4 选读，比较整批和逐条读取时的内存峰值。"""

from memory_lab.demo import show_rounds

if __name__ == "__main__":
    print("LLM_MODE=mock，每轮 10,000 条日志，只统计慢请求总数")
    # 两组都不保留慢请求明细，区别在于统计前是否把整批日志装进列表。
    show_rounds("对照一，整批读取，只计数", load_all=True)
    show_rounds("对照二，逐条读取，只计数")
