"""第 1 章（1.2）：Python 进阶类型标注与 Pydantic v2 生产级校验及性能对比。"""

import json
import time
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class HasTotalTokens(Protocol):
    """约束任意包含总 Token 统计字段的结构化对象。"""

    @property
    def total_tokens(self) -> int: ...


class ChatMessageInput(BaseModel):
    """单条对话消息模型。"""

    model_config = ConfigDict(strict=False, str_strip_whitespace=True)

    role: Literal["system", "user", "assistant"]
    content: Annotated[str, Field(min_length=1, max_length=16_000)]


class UsageStats(BaseModel):
    """上游大模型返回的使用量统计。"""

    prompt_tokens: Annotated[int, Field(ge=0)]
    completion_tokens: Annotated[int, Field(ge=0)]

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class ChatGatewayRequest(BaseModel):
    """模拟 /v1/chat/completions 网关入口请求契约。"""

    model: Annotated[str, Field(min_length=2, max_length=64)]
    messages: Annotated[list[ChatMessageInput], Field(min_length=1)]
    temperature: Annotated[float, Field(ge=0.0, le=2.0)] = 0.7
    stream: bool = True

    @field_validator("model")
    @classmethod
    def normalize_model_name(cls, value: str) -> str:
        """统一去除首尾空格并校验不支持的空白模型名。"""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("model 不能为空白字符串")
        return cleaned


class GatewayEnvelope[T](BaseModel):
    """泛型响应封装器，演示 Python 3.12 泛型语法与 Pydantic 结合。"""

    request_id: str
    data: T


def summarize_tokens(stats: HasTotalTokens) -> str:
    """面向 Protocol 协议统计消耗，不绑定具体基类。"""
    return f"本次累计消耗 {stats.total_tokens} tokens"


def format_validation_errors(exc: ValidationError) -> list[dict[str, str]]:
    """将 Pydantic 复杂报错压缩为清晰的字段路径与原因列表。"""
    formatted: list[dict[str, str]] = []
    for err in exc.errors():
        loc_path = ".".join(str(part) for part in err["loc"])
        formatted.append(
            {
                "field": loc_path,
                "error_type": err["type"],
                "message": err["msg"],
            }
        )
    return formatted


def validate_gateway_json(raw_json: str) -> ChatGatewayRequest:
    """使用 Pydantic v2 Rust 内核直接校验 JSON 字符串。"""
    return ChatGatewayRequest.model_validate_json(raw_json)


def run_validation_benchmark(sample_count: int = 5_000) -> tuple[float, float]:
    """对比 model_validate_json 与 json.loads + model_validate 批量耗时（秒）。"""
    sample_json = json.dumps(
        {
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": "解释一下 Python 异步循环"}],
            "temperature": 0.5,
            "stream": True,
        },
        ensure_ascii=False,
    )

    t0 = time.perf_counter()
    for _ in range(sample_count):
        ChatGatewayRequest.model_validate_json(sample_json)
    direct_json_sec = time.perf_counter() - t0

    t1 = time.perf_counter()
    for _ in range(sample_count):
        parsed = json.loads(sample_json)
        ChatGatewayRequest.model_validate(parsed)
    two_step_sec = time.perf_counter() - t1

    return direct_json_sec, two_step_sec


def main() -> None:
    """演示合法校验、嵌套畸形 JSON 精准拦截及 5000 次解析性能对比。"""
    valid_json = json.dumps(
        {
            "model": " deepseek-chat ",
            "messages": [{"role": "user", "content": "你好"}],
            "temperature": 0.8,
        }
    )
    req = validate_gateway_json(valid_json)
    envelope = GatewayEnvelope[ChatGatewayRequest](
        request_id="req_001",
        data=req,
    )
    usage = UsageStats(prompt_tokens=120, completion_tokens=80)
    print(f"[1.2 合法请求] model={envelope.data.model}, {summarize_tokens(usage)}")

    invalid_json = json.dumps(
        {
            "model": "   ",
            "messages": [{"role": "hacker", "content": ""}],
            "temperature": 3.5,
        }
    )
    try:
        validate_gateway_json(invalid_json)
    except ValidationError as exc:
        print("[1.2 畸形入参拦截] 格式化字段错误：")
        for item in format_validation_errors(exc):
            print(f"  - {item['field']} ({item['error_type']}): {item['message']}")

    direct_sec, two_step_sec = run_validation_benchmark(5_000)
    print(
        f"[1.2 性能对比 5000 次] "
        f"model_validate_json={direct_sec:.4f}s vs "
        f"json.loads+model_validate={two_step_sec:.4f}s"
    )


if __name__ == "__main__":
    main()
