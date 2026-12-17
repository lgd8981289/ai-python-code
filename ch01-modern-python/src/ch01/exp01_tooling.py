"""第 1 章（1.1）正例：现代 Python 类型标注、不可变配置对象与工程校验规范。"""

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class GatewayRuntimeConfig:
    """网关核心运行时配置（不可变且节省内存）。"""

    service_name: str
    llm_mode: str
    default_rpm_limit: int
    default_tpm_limit: int


def calculate_token_cost(
    prompt_tokens: int,
    completion_tokens: int,
    unit_weight: int = 2,
) -> int:
    """计算单次对话折算后的计费 Token 消耗。"""
    if prompt_tokens < 0 or completion_tokens < 0:
        raise ValueError("Token 数量不能为负数")
    return prompt_tokens + completion_tokens * unit_weight


def find_api_key_prefix(raw_key: str) -> str | None:
    """安全解析租户 API Key 前缀；格式非法时显式返回 None。"""
    if not raw_key.startswith("aihub_") or len(raw_key) < 12:
        return None
    return raw_key[:12]


def run_tooling_demo() -> None:
    """运行 1.1 工具链与静态类型安全正例演示。"""
    config = GatewayRuntimeConfig(
        service_name="ai-service-hub",
        llm_mode="mock",
        default_rpm_limit=60,
        default_tpm_limit=100_000,
    )
    cost = calculate_token_cost(prompt_tokens=320, completion_tokens=180)
    prefix = find_api_key_prefix("aihub_live_9876543210")
    safe_prefix = prefix.upper() if prefix is not None else "INVALID_KEY"

    print(f"[1.1 正例] 服务配置: {config}")
    print(f"[1.1 正例] 折算计费 Token: {cost}")
    print(f"[1.1 正例] 安全解析 Key 前缀: {safe_prefix}")


if __name__ == "__main__":
    run_tooling_demo()
