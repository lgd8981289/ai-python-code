"""第 1 章（1.2 / 1.5）：Protocol 鸭子类型设计（1.2）与 __slots__ 内存优化（1.5）。"""

import gc
import tracemalloc
from dataclasses import dataclass
from typing import Protocol


class RegularUsageRecord:
    """普通类：每个实例都维护一个动态 __dict__ 哈希表。"""

    def __init__(self, tenant_id: int, model: str, tokens: int) -> None:
        self.tenant_id = tenant_id
        self.model = model
        self.tokens = tokens


@dataclass(slots=True, frozen=True)
class SlottedUsageRecord:
    """开启 slots=True：省去实例级 __dict__，显著压缩大规模对象内存。"""

    tenant_id: int
    model: str
    tokens: int


class TokenQuotaChecker:
    """演示 __call__ 与 __repr__：让策略对象像函数一样被直接调用。"""

    def __init__(self, max_tokens: int) -> None:
        self.max_tokens = max_tokens

    def __call__(self, requested_tokens: int) -> bool:
        return 0 <= requested_tokens <= self.max_tokens

    def __repr__(self) -> str:
        return f"TokenQuotaChecker(max_tokens={self.max_tokens})"


class LLMProvider(Protocol):
    """结构化子类型契约：任何实现同签名属性和方法的类自动满足协议。"""

    provider_name: str

    def generate(self, prompt: str) -> str: ...


class MockLLMProvider:
    """注意：完全不继承 LLMProvider，仍能通过 Pyright 严格类型检查。"""

    def __init__(self, provider_name: str = "mock-primary") -> None:
        self.provider_name = provider_name

    def generate(self, prompt: str) -> str:
        return f"[{self.provider_name}] 模拟响应: {prompt}"


class FallbackLLMProvider:
    """备用模型适配器，同样无需继承基类即可无缝切换。"""

    def __init__(self, provider_name: str = "mock-fallback") -> None:
        self.provider_name = provider_name

    def generate(self, prompt: str) -> str:
        return f"[{self.provider_name}] 降级响应: {prompt}"


def dispatch_prompt(provider: LLMProvider, prompt: str) -> str:
    """网关调度入口：仅依赖 Protocol 协议，实现零耦合替换。"""
    return provider.generate(prompt)


def measure_slots_memory(count: int = 500_000) -> tuple[int, int]:
    """实测 50 万个普通类实例与 slots 数据类的峰值内存对比（字节）。"""
    gc.collect()
    tracemalloc.start()
    regular_items = [RegularUsageRecord(i, "gpt-4o-mini", 128) for i in range(count)]
    _, regular_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    del regular_items

    gc.collect()
    tracemalloc.start()
    slotted_items = [SlottedUsageRecord(i, "gpt-4o-mini", 128) for i in range(count)]
    _, slotted_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    del slotted_items

    return regular_peak, slotted_peak


def main() -> None:
    """运行 __slots__ 内存对比与 Protocol 鸭子类型调度演示。"""
    checker = TokenQuotaChecker(max_tokens=4096)
    print(f"[1.2 __call__ 与 __repr__] {checker} -> 校验 2048={checker(2048)}")

    primary = MockLLMProvider()
    backup = FallbackLLMProvider()
    print(f"[1.2 Protocol 路由 1] {dispatch_prompt(primary, '什么是协程?')}")
    print(f"[1.2 Protocol 路由 2] {dispatch_prompt(backup, '什么是协程?')}")

    regular_peak, slotted_peak = measure_slots_memory(500_000)
    saved_pct = (1.0 - slotted_peak / max(regular_peak, 1)) * 100
    print(
        f"[1.5 50万实例内存对比] "
        f"普通类={regular_peak / 1024 / 1024:.2f} MB vs "
        f"slots=True={slotted_peak / 1024 / 1024:.2f} MB "
        f"(节省约 {saved_pct:.1f}%)"
    )


if __name__ == "__main__":
    main()
