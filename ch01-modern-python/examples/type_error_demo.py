"""第 1 章（1.1）反例脚本：刻意制造两类常见类型错误，供 Pyright 静态拦截演示。"""


def calculate_token_cost(prompt_tokens: int, completion_tokens: int) -> int:
    """按输入输出 Token 计算总账单点数。"""
    return prompt_tokens + completion_tokens * 2


def find_api_key_prefix(raw_key: str) -> str | None:
    """提取标准密钥前缀，不合法时返回 None。"""
    if not raw_key.startswith("aihub_"):
        return None
    return raw_key[:12]


def trigger_static_type_errors() -> None:
    """故意传入错误类型与未判空返回值，触发 Pyright 报错。"""
    # 错误 1：将字符串当成整数传入计费函数
    _ = calculate_token_cost("1000", 200)

    # 错误 2：未判断 None 直接调用字符串方法
    prefix = find_api_key_prefix("invalid_key")
    _ = prefix.upper()
