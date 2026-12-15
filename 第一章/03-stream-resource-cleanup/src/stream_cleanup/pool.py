"""第 1 章（1.3）：模拟模型连接池与手写 __enter__/__exit__ 上下文管理器。"""

from dataclasses import dataclass
from types import TracebackType


# 连接池打满异常：当占用数达到上限仍继续申请时抛出（继承标准 RuntimeError）
class ConnectionPoolExhaustedError(RuntimeError):
    """上游连接池已满时抛出，防止请求无限排队拖垮服务"""


# @dataclass 自动生成构造与打印方法；不加 frozen=True 是因为释放时要改 released
@dataclass
class UpstreamConnection:
    """代表一条从连接池借出的上游模型连接"""

    # 每次借出分配的唯一编号（如 "conn-1"），方便日志排查哪条没还
    conn_id: str
    # 目标模型名，如 "deepseek-chat"
    model: str
    # 归还标记：防止重复 release 时把计数多加一遍
    released: bool = False


# 模拟上游模型连接池：默认上限 3 条连接，用来复现不清理流就会被打满的事故
class UpstreamConnectionPool:
    """固定容量的上游连接池，负责借出、归还与统计占用状态"""

    # max_size 限制同时借出的条数。刚创建时还没有人借连接
    def __init__(self, max_size: int = 3) -> None:
        if max_size <= 0:
            raise ValueError("max_size 必须大于 0")
        self.max_size = max_size
        # 正在占用的连接编号集合（类似 JS Set）；用单下划线约定只给内部改写
        self._active_ids: set[str] = set()
        # 每借一次就生成新编号。归还时腾出名额，编号继续往后排
        self._seq = 0
        # 这两个数记的是从建池到现在的总次数，当前占用看 active_count
        self.total_acquired = 0
        self.total_released = 0

    # @property 把方法伪装成只读属性，外部读 pool.active_count 不加括号
    @property
    def active_count(self) -> int:
        return len(self._active_ids)

    # 从连接池借出一条连接；名额占满时立刻报错，不继续往下请求模型
    def acquire(self, model: str) -> UpstreamConnection:
        if len(self._active_ids) >= self.max_size:
            raise ConnectionPoolExhaustedError(
                f"连接池已满（{self.active_count}/{self.max_size}），"
                f"无法为 {model} 分配连接"
            )
        self._seq += 1
        conn_id = f"conn-{self._seq}"
        self._active_ids.add(conn_id)
        self.total_acquired += 1
        print(
            f"[连接池] 借出 {conn_id} ({model}) -> "
            f"当前占用 {self.active_count}/{self.max_size}"
        )
        return UpstreamConnection(conn_id=conn_id, model=model)

    # 归还连接到连接池；先判断 released 保证同一条连接多次调 release 不会重复计数
    def release(self, conn: UpstreamConnection) -> None:
        if conn.released:
            return
        conn.released = True
        self._active_ids.discard(conn.conn_id)
        self.total_released += 1
        print(
            f"[连接池] 归还 {conn.conn_id} ({conn.model}) -> "
            f"当前占用 {self.active_count}/{self.max_size}"
        )

    # 配合 with 语句借还连接；返回定义了 __enter__ 和 __exit__ 的管理器对象
    def lease(self, model: str) -> "PooledConnectionScope":
        # 此时只创建管理器。真正去借连接的是下面的 __enter__
        return PooledConnectionScope(self, model)


# 上下文管理器对象：成对实现 __enter__ 和 __exit__，让 with 退出时必定归还连接
class PooledConnectionScope:
    """配合 with 使用，借出连接后无论正常结束还是报错都自动归还"""

    # 先记下要从哪个池借连接、用什么模型，真正进入 with 时再去借
    def __init__(self, pool: UpstreamConnectionPool, model: str) -> None:
        self._pool = pool
        self._model = model
        self._conn: UpstreamConnection | None = None

    # 进入 with 代码块时调用，返回值会赋给 as 后面的变量（这里是 conn）
    def __enter__(self) -> UpstreamConnection:
        # 把借到的连接记在自己身上，退出时 __exit__ 就能找到同一条
        self._conn = self._pool.acquire(self._model)
        return self._conn

    # 离开 with 时调用；三个参数分别是异常类型、异常对象和堆栈（正常退出全为 None）
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool:
        if self._conn is not None:
            # 把进入 with 时借的那一条，还给原来的池子
            self._pool.release(self._conn)
        # 返回 False 表示不吞掉业务异常，归还连接后继续让外层捕获原错误
        return False
