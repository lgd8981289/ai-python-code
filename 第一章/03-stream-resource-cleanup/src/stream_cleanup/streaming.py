"""第 1 章（1.3）：DeepSeek 流式生成器与 @contextmanager 流封装。"""

from collections.abc import Generator
from contextlib import contextmanager

from stream_cleanup.pool import UpstreamConnectionPool

# 用小括号 (...) 定义不可变元组（类似只读数组），模拟模型陆续吐出的三段流式文字
MOCK_DEEPSEEK_CHUNKS: tuple[str, ...] = (
    "第一步：先看接口慢在网络还是本地计算；",
    "第二步：检查数据库和模型连接池是否占满；",
    "第三步：给上游超时和半途断连加上清理逻辑。",
)


# 函数里写了 yield，调用时先返回生成器对象。第一次 next 才执行函数体
# Generator[str, None, None] 表示逐段交出字符串，不接收发回的值，结束时没有额外结果
def stream_deepseek_chunks(
    pool: UpstreamConnectionPool,
    model: str = "deepseek-chat",
) -> Generator[str, None, None]:
    """逐段产出模型回复文本；收到 GeneratorExit 时配合内层 with 自动归还连接"""
    # 进入 with 时借一条连接，叫它 conn。退出 with 时归还
    with pool.lease(model) as conn:
        try:
            # chunk 是预先写好的原文。外面读到的文字还会带上连接编号
            for chunk in MOCK_DEEPSEEK_CHUNKS:
                # 交出一段文字，暂停在 with 里面。下次 next 才继续循环
                yield f"[{conn.conn_id}] {chunk}"
        except GeneratorExit:
            # 调用方关闭暂停的流时，Python 在上面的 yield 处抛出 GeneratorExit
            print(f"[生成器] 收到 GeneratorExit，准备释放 {conn.conn_id}")
            # 继续抛出刚捕获的异常，退出 with 时由 __exit__ 归还连接
            raise


# @contextmanager 让调用方可以用 with。外层生成器只交出一次内层生成器，
# 内层才负责逐段交出字符串，所以返回值标注里会看到两层 Generator
@contextmanager
def open_deepseek_stream(
    pool: UpstreamConnectionPool,
    model: str = "deepseek-chat",
) -> Generator[Generator[str, None, None], None, None]:
    """用 with 管理流式生成器生命周期，避免半途 break 或抛异常导致连接池泄漏"""
    # 这里先拿到流。调用方要第一段时，才会进到上面的函数体里借连接
    stream = stream_deepseek_chunks(pool, model)
    try:
        # 把整条流交给 as 后面的变量，暂停在这里，让调用方去读
        yield stream
    finally:
        # 调用方退出 with 时，回到这里，关闭刚才交出去的那条流
        stream.close()
