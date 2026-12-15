"""第 1 章（1.3）反例：只读第一段就 break 却不关生成器，直接把 3 条连接池打满。"""

from collections.abc import Generator

from stream_cleanup.pool import ConnectionPoolExhaustedError, UpstreamConnectionPool
from stream_cleanup.streaming import stream_deepseek_chunks


# 让 3 个人依次只读第一段，看看第 4 个人还能不能借到连接
def main() -> None:
    # 所有人共用一个池子，最多同时借出 3 条连接
    pool = UpstreamConnectionPool(max_size=3)

    # 列表里每一项都是一条流。Generator 里的 str 表示每次读出一段文字
    abandoned_streams: list[Generator[str, None, None]] = []

    print("【1. 连续 3 个用户只读第一段就 break，但没关生成器】")
    # 外层循环负责换人。range 不包含右边的 4，所以依次是 1、2、3
    for user_no in range(1, 4):
        # 这里只创建生成器。等到下面的 for 要第一段，才会借连接
        stream = stream_deepseek_chunks(pool)

        # 保留对这条流的引用。下一轮 stream 换了，旧的还能找回来
        abandoned_streams.append(stream)

        # 内层循环负责读回答。每次读到的一段文字，放进变量 chunk
        for chunk in stream:
            # f 字符串会把花括号里的变量换成当前的值
            print(f"用户 {user_no} 收到首段: {chunk}")
            # 只跳出读回答的循环。接下来先打印占用，再换下一个人
            break

        # 这行和内层 for 对齐，还在当前用户这一轮里
        print(
            f"用户 {user_no} break 后，连接池占用={pool.active_count}/{pool.max_size}"
        )

    print("\n【2. 第 4 个正常用户进来提问】")
    try:
        # 第 4 个人也用上面的池子。这行只创建一条新流
        fourth_stream = stream_deepseek_chunks(pool)
        # next 先向这条流要第一段。借不到连接时，连 print 都执行不到
        print(next(fourth_stream))
    except ConnectionPoolExhaustedError as exc:
        # exc 保存这次借连接失败的异常，打印后接着看下面的清理过程
        print(f"第 4 个请求直接失败: {exc}")

    print("\n【3. 逐个调用 stream.close() 清理残留生成器】")
    # 这次遍历的是列表，每次取出一个人没读完的流
    for stream in abandoned_streams:
        # close 让生成器从暂停的 yield 退出，里面的 with 负责归还连接
        stream.close()
    print(f"全部关闭后，连接池占用={pool.active_count}/{pool.max_size}")


if __name__ == "__main__":
    main()
