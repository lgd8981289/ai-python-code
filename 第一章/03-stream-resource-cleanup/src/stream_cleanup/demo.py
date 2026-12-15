"""第 1 章（1.3）正例：用 open_deepseek_stream 验证正常、停止、报错三条路径。"""

from stream_cleanup.pool import UpstreamConnectionPool
from stream_cleanup.streaming import open_deepseek_stream


# 在同一个上限 3 的连接池上连跑三个场景，验证彻底不漏连接
def main() -> None:
    pool = UpstreamConnectionPool(max_size=3)

    print("【场景 1：正常读完三段】")
    run_normal_completion(pool)

    print("\n【场景 2：上限 3 的池子，连续 5 次只读首段就点停止】")
    run_repeated_aborts(pool, rounds=5)

    print("\n【场景 3：推送中途报错，连接先还再抛出异常】")
    run_downstream_disconnect(pool)


# 正常把三段全部迭代完，验证归还连接且离开 with 不会重复计数
def run_normal_completion(pool: UpstreamConnectionPool) -> None:
    # as 后面的 stream 是 open_deepseek_stream 交出来的整条流
    with open_deepseek_stream(pool) as stream:
        # 这里没有 break。打印完最后一段，for 还会再取一次才知道读完了
        for chunk in stream:
            print(chunk)
    print(
        f"正常读完后: 当前占用={pool.active_count}/{pool.max_size}, "
        f"累计借出={pool.total_acquired}, 累计归还={pool.total_released}"
    )


# 刻意跑 5 轮（超过池上限 3），并对比第一轮在 with 里面和外面的连接占用状态
def run_repeated_aborts(pool: UpstreamConnectionPool, rounds: int = 5) -> None:
    # range 不包含终点，所以要加 1 才能跑到第 rounds 轮
    for round_no in range(1, rounds + 1):
        with open_deepseek_stream(pool) as stream:
            for chunk in stream:
                print(f"第 {round_no} 次只读首段: {chunk}")
                # 只跳出读文字的循环，还没离开管理这条流的 with
                break
            # 这行和内层 for 对齐。第一轮在这里查一次占用
            if round_no == 1:
                print(
                    f"break 后还在 with 里面: 占用={pool.active_count}/{pool.max_size}"
                )
        # 这行和 with 对齐。再查同一轮的占用，看看退出 with 后有何变化
        if round_no == 1:
            print(f"退出 with 缩进后: 占用={pool.active_count}/{pool.max_size}")
    # 三个场景共用一个池子，累计数还包含之前正常读完的那一次
    print(
        f"连续 {rounds} 次半途停止后: 当前占用={pool.active_count}/{pool.max_size}, "
        f"累计借出={pool.total_acquired}, 累计归还={pool.total_released}"
    )


# 模拟往客户端发送分片时网络断开报错，观察先还连接还是先抛给外层 except
def run_downstream_disconnect(pool: UpstreamConnectionPool) -> None:
    try:
        with open_deepseek_stream(pool) as stream:
            for chunk in stream:
                print("准备推给前端:", chunk)
                # 这里没有真实浏览器。主动抛错，模拟第一段还没发完就断开了
                raise ConnectionResetError("客户端已断开连接")
    except ConnectionResetError as exc:
        # 走到这里已退出 with。核对捕获的异常 exc，再看连接是否归还
        print(f"外层捕获原异常: {exc}")
        print(f"异常发生后，当前占用={pool.active_count}/{pool.max_size}")


if __name__ == "__main__":
    main()
