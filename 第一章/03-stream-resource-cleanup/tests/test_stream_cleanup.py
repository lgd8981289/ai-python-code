"""第 1 章（1.3）单元测试：验证连接池耗尽复现与三条流式清理路径。"""

from collections.abc import Generator

import pytest

from stream_cleanup.pool import ConnectionPoolExhaustedError, UpstreamConnectionPool
from stream_cleanup.streaming import open_deepseek_stream, stream_deepseek_chunks


# 验证不关闭生成器时，3 次半途 break 就会把上限 3 的连接池彻底打满
def test_unclosed_streams_exhaust_pool() -> None:
    pool = UpstreamConnectionPool(max_size=3)
    abandoned: list[Generator[str, None, None]] = []

    for _ in range(3):
        stream = stream_deepseek_chunks(pool)
        abandoned.append(stream)
        for _chunk in stream:
            break

    assert pool.active_count == 3
    with pytest.raises(ConnectionPoolExhaustedError):
        next(stream_deepseek_chunks(pool))

    for stream in abandoned:
        stream.close()
    assert pool.active_count == 0
    assert pool.total_released == 3


# 验证仅 break 外层循环时生成器仍停在 yield，再用 next() 还能读出下一段
def test_break_leaves_generator_paused_and_resumable() -> None:
    pool = UpstreamConnectionPool(max_size=2)
    stream = stream_deepseek_chunks(pool)
    try:
        for chunk in stream:
            assert "第一步" in chunk
            break

        assert pool.active_count == 1
        assert "第二步" in next(stream)
    finally:
        stream.close()
    assert pool.active_count == 0


# 验证正常读完全部三段时，内层 with 已归还连接，外层退出不再重复释放
def test_normal_completion_releases_connection_once() -> None:
    pool = UpstreamConnectionPool(max_size=2)
    with open_deepseek_stream(pool) as stream:
        chunks = list(stream)

    assert len(chunks) == 3
    assert pool.active_count == 0
    assert pool.total_acquired == 1
    assert pool.total_released == 1


# 验证在上限仅 2 的池子上连续 5 次中途停止，连接次次归还绝不打满
def test_repeated_aborts_never_exhaust_pool() -> None:
    pool = UpstreamConnectionPool(max_size=2)

    for _ in range(5):
        with open_deepseek_stream(pool) as stream:
            for chunk in stream:
                assert "第一步" in chunk
                break
            assert pool.active_count == 1
        assert pool.active_count == 0

    assert pool.total_acquired == 5
    assert pool.total_released == 5


# 验证下游推流抛错时先释放连接池，再把原始异常对象完整抛给外层
def test_downstream_error_releases_and_propagates() -> None:
    pool = UpstreamConnectionPool(max_size=2)
    err = ConnectionResetError("客户端已断开连接")

    with (
        pytest.raises(ConnectionResetError) as exc_info,
        open_deepseek_stream(pool) as stream,
    ):
        for _chunk in stream:
            raise err

    assert exc_info.value is err
    assert pool.active_count == 0
    assert pool.total_released == 1


# 验证只拿到生成器对象就退出、从未迭代过时，根本不会向连接池借连接
def test_idle_stream_never_acquires_connection() -> None:
    pool = UpstreamConnectionPool(max_size=2)
    with open_deepseek_stream(pool) as stream:
        assert pool.active_count == 0

    assert pool.total_acquired == 0
    assert pool.total_released == 0
    assert next(stream, None) is None
