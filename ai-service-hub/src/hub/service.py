"""一次业务操作经过哪些判断，用相同的请求编号串联起来。"""

import asyncio
import re
import time
from collections.abc import AsyncGenerator
from contextlib import aclosing, suppress
from uuid import uuid4

import anyio
import httpx
import structlog
from fastapi import HTTPException
from prometheus_client import Counter, Histogram
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from ai_hub.chat import DONE, event
from hub import billing, govern, knowledge, profiles
from hub.db import Row, Stores, digest, encode
from hub.routing import MAX_TOKENS, Chat, Incomplete, Router

# Prometheus 指标：收尾计数按结束原因和账务状态分，阶段耗时和首段耗时各自一个直方图。
FINISH = Counter("hub_requests", "已收尾的业务操作", ["reason", "state"])
STAGE = Histogram("hub_stage_seconds", "一次操作各阶段耗时", ["stage"])
FIRST = Histogram("hub_first_seconds", "收到首段非空正文耗时")
logger = structlog.get_logger()


# 只缓存单轮、无故障、主动选择复用的回答。多轮的上下文由调用方传入。
class Operation:
    # 一次业务操作的上下文：请求快照 item 贯穿预留、调用、结算和审计。
    def __init__(
        self, db: Stores, router: Router, app: Row, body: Chat, request_id: str = ""
    ):
        self.db, self.router, self.app, self.body = db, router, app, body
        self.start = time.monotonic()
        self.route: Row = {}
        # 业务编号默认新生成；测试可以传入固定值，方便核对结果。
        self.rid = request_id or uuid4().hex
        self.replay = False
        self.key = ""
        # item 是整笔业务的快照，会原样存进流水 detail，后续阶段不断往里补字段。
        self.item: Row = dict(
            rid=self.rid,
            tenant=app["tenant"],
            app=app["app"],
            model=body.model,
            actor=app.get("actor", ""),
            stages={"身份验证": app.get("auth_ms", 0)},
            library=body.library,
            attempts=[],
            answer="",
            sent=False,
            tokens=None,
            cache_hit=False,
            usage_source="unknown",
            rate=0,
            # 默认按客户端中途断开收尾，正常完成时会被覆盖。
            end_reason="client_aborted",
            fault=body.mock_fault,
            thread=body.thread,
            sources=[],
            missing=[],
            version=0,
            ttft_ms=None,
            created=int(time.time()),
        )

    # 先完成必要校验，仍能给调用方返回真实的 4xx。
    async def prepare(self, key: str) -> None:
        # 入参校验：最后一条是用户消息、不带手机号和密钥、幂等键合法、模型已授权。
        body = self.body
        if body.messages[-1].role != "user":
            raise HTTPException(422, "最后一条应为用户消息")
        # 上游会把内容发给第三方，手机号和密钥先挡在平台内。
        if any(
            re.search(r"1[3-9]\d{9}|sk-[\w-]{10,}", m.content) for m in body.messages
        ):
            raise HTTPException(422, "请先去掉手机号码或密钥")
        # 幂等键只允许可见 ASCII 字符，长度 1 到 128。
        if not re.fullmatch(r"[!-~]{1,128}", key):
            raise HTTPException(422, "无效的业务键")
        # 应用授权列表决定可用模型，不在列表里直接 403。
        if body.model not in self.app["routes"].split(","):
            raise HTTPException(403, "应用无权使用该模型")
        # 逐字发送和故障注入都由本地模拟模型实现。
        if profiles.live():
            if body.mock_fault != "none":
                raise HTTPException(422, "真实模式不接受实验故障")
            if body.mock_char_ms is not None:
                raise HTTPException(422, "逐字发送只用于模拟模型")
        item = self.item
        tenant = item["tenant"]
        item["question"] = body.messages[-1].content
        if bool(body.run_id) != bool(body.step):
            raise HTTPException(422, "任务编号和步骤名须同时指定")
        # 不把未启用的逐字间隔、空任务字段算进摘要，保持旧请求的幂等结果。
        if body.run_id:
            item.update(run_id=body.run_id, step=body.step)
        payload = body.model_dump(
            exclude_none=True, exclude=None if body.run_id else {"run_id", "step"}
        )
        # 幂等指纹含应用、成员和完整请求体：换应用、换人或换内容都会冲突。
        fingerprint = digest(encode([self.app["app"], item["actor"], payload]))
        if body.knowledge:
            # 带知识库时先定下当前生效版本，整笔业务都读这一版。
            item["version"] = await knowledge.effective(self.db, self.app, body.library)
        # 先查幂等键：已有记录直接走回放，不再预留也不再调模型。
        if old := await billing.lookup(self.db, tenant, key, fingerprint):
            self.item, self.replay = old, True
            return
        # 取路由快照：之后即使改配置或切版，这笔业务仍按旧配置执行。
        self.route = await profiles.snapshot(self.db, body.model, self.router.capacity)
        if not self.route["enabled"]:
            raise HTTPException(503, "该模型已停用")
        item["route_version"] = self.route["version"]
        # 缓存键用的 payload 补上成员、路由版本和模式，避免跨版本或跨模式复用。
        payload.update(
            actor=item["actor"],
            route_version=item["route_version"],
            mode="real" if profiles.live() else "mock",
        )
        item["stages"]["权限与路由"] = round((time.monotonic() - self.start) * 1000, 1)
        start = time.monotonic()
        # 开着缓存、没注入故障且不挂会话线程时，才生成缓存键。
        if body.use_cache and body.mock_fault == "none" and not body.thread:
            self.key = govern.cache_key(self.app, item["version"], payload)
        limited = False
        reserved = False
        try:
            # 有缓存键时先尝试拿生成权：命中直接取结果，没命中则拿到锁的人回源。
            hit = await govern.acquire(self.db, self.key, self.rid) if self.key else {}
            if self.key:
                item["stages"]["等待缓存"] = round((time.monotonic() - start) * 1000, 1)
                start = time.monotonic()
            if hit:
                # 缓存命中按零用量记账，不扣积分。
                item.update(hit, cache_hit=True, usage_source="cache", tokens=0)
            # 真实模式保守预留输入字节、检索上下文和请求的输出上限。
            estimate = MAX_TOKENS
            if profiles.live():
                estimate = len(encode(payload).encode()) + body.max_tokens + 512
                if body.knowledge:
                    estimate += 15000
            # 缓存命中不需要预留额度；否则按候选上游里最高的单价预留。
            if hit:
                estimate = 0
            rate = max(
                max(t["input_rate"], t["output_rate"]) for t in self.route["targets"]
            )
            item["estimate"] = estimate
            # 先过企业和应用两级 RPM/TPM 限流，再冻结积分。
            await govern.limit(self.db, self.app, self.rid, estimate)
            limited = True
            # 预留分两路：新业务返回空字典继续；同键旧业务返回旧记录走回放。
            old = await billing.reserve(
                self.db, item, key, fingerprint, estimate * rate
            )
            item["stages"]["限流与预留"] = round((time.monotonic() - start) * 1000, 1)
            reserved = not old
            if old:
                self.item, self.replay = old, True
        finally:
            # 成功预留的锁要持到 close；失败或走了回放的，在这里就归还锁和限流占位。
            if not reserved:
                with suppress(RedisError):
                    await govern.release(self.db, self.key, self.rid)
                    if limited:
                        await govern.adjust(self.db, self.app, self.rid, 0)

    # 结束时先落账。缓存故障不会撤销已完成的 MySQL 事务。
    async def close(self) -> None:
        # 先结算 MySQL 账务，再记指标和缓存；缓存挂了也不影响已完成的交易。
        item = self.item
        item["elapsed_ms"] = round((time.monotonic() - self.start) * 1000)
        await billing.settle(self.db, item)
        # 指标：各阶段耗时、每次模型尝试的首段耗时，以及收尾结果计数。
        for stage, ms in item["stages"].items():
            STAGE.labels(stage).observe(ms / 1000)
        for attempt in item["attempts"]:
            if "first_ms" in attempt:
                STAGE.labels("模型首段").observe(attempt["first_ms"] / 1000)
        FINISH.labels(item["end_reason"], item["state"]).inc()
        logger.info(
            "request_finished",
            request_id=self.rid,
            end_reason=item["end_reason"],
            state=item["state"],
        )
        try:
            # 有真实用量或根本没发出去的，回写限流窗口；正常完成的回答缓存 300 秒。
            if item["tokens"] is not None or not item["sent"]:
                await govern.adjust(self.db, self.app, self.rid, item["tokens"] or 0)
            if self.key and item["end_reason"] == "completed" and not item["cache_hit"]:
                data = encode(
                    dict(
                        answer=item["answer"],
                        sources=item["sources"],
                        missing=item["missing"],
                    )
                )
                await self.db.cache.set(self.key, data, ex=300)
        except RedisError:
            logger.warning("cache_deferred", request_id=self.rid)
        finally:
            # 不管缓存写没写成功都释放生成锁，其他等待者才能接手。
            with suppress(RedisError):
                await govern.release(self.db, self.key, self.rid)

    # 流式和非流式共用生成与收尾路径。断开也要退出上游响应上下文。
    async def parts(self) -> AsyncGenerator[str]:
        item = self.item
        # 回放已有业务：直接吐原回答，不再检索也不再调模型。
        if self.replay:
            if item["answer"]:
                yield item["answer"]
            return
        try:
            # 缓存命中直接吐缓存回答。
            if item["cache_hit"]:
                yield item["answer"]
            else:
                # 需要知识库时先按当前版本检索，记下命中片段和缺失条款。
                if self.body.knowledge:
                    started = time.monotonic()
                    result = await knowledge.inspect(
                        self.db,
                        knowledge.scope(item["tenant"], item["library"]),
                        item["version"],
                        item["question"],
                    )
                    item.update(sources=result["data"], missing=result["missing"])
                    item["stages"]["授权检索"] = round(
                        (time.monotonic() - started) * 1000, 1
                    )
                # 整笔业务共享一个截止时间；aclosing 保证退出时关闭上游生成器。
                timer = asyncio.timeout(self.route["timeout"])
                async with (
                    timer,
                    aclosing(
                        self.router.generate(
                            self.db, self.body, item, self.route, timer
                        )
                    ) as pieces,
                ):
                    async for piece in pieces:
                        # 第一段正文到达时记下首段耗时 ttft。
                        if not item["answer"]:
                            elapsed = time.monotonic() - self.start
                            FIRST.observe(elapsed)
                            item["ttft_ms"] = round(elapsed * 1000)
                        item["answer"] += piece
                        yield piece
            # 迭代正常走完才算 completed；中途抛错会落到下面的分支。
            item["end_reason"] = "completed"
        except TimeoutError:
            # 超时细分到排队、连接、首段或生成，原因放在 timeout_stage 里。
            item["end_reason"] = item.get("timeout_stage", "queue_timeout")
        # 上游流不完整或超时阶段已经记过原因，没有就按上游错误。
        except Incomplete:
            item["end_reason"] = item.get("timeout_stage", "upstream_error")
        # 依赖异常统一归为上游错误；已经发出去的调用仍按回执或恢复流程核对。
        except (
            RedisError,
            HTTPException,
            httpx.HTTPError,
            SQLAlchemyError,
        ):
            item["end_reason"] = "upstream_error"
        finally:
            # Starlette 检测到断连时会取消读流任务。shield 让账务收尾完整执行完。
            with anyio.CancelScope(shield=True):
                await self.close()

    # 只暴露对话协议字段。每个片段都使用同一个业务结果编号。
    def envelope(self) -> Row:
        # id 以 chatcmpl- 加业务编号命名，整段流的每个 chunk 共用同一套字段。
        return dict(
            id="chatcmpl-" + self.item["rid"],
            created=self.item["created"],
            model=self.body.model,
        )

    # 把内部片段包装成 SSE：正常结束补 finish_reason 和 [DONE]，异常只补 error 事件。
    async def events(self) -> AsyncGenerator[str]:
        header = dict(self.envelope(), object="chat.completion.chunk")
        # 读完或调用方中途退出都会关闭 parts，触发它里面的结算收尾。
        async with aclosing(self.parts()) as parts:
            async for piece in parts:
                choice = dict(index=0, delta={"content": piece}, finish_reason=None)
                yield event(dict(header, choices=[choice]))
        # 没正常完成时不发 [DONE]，避免调用方把半截回答当成完整回答。
        if self.item["end_reason"] != "completed":
            reason = self.item["end_reason"]
            yield event({"error": {"code": reason, "message": failure_message(reason)}})
            return
        # 正常完成补一个空的 stop 片段，再发 [DONE] 结束标记。
        yield event(
            dict(header, choices=[dict(index=0, delta={}, finish_reason="stop")])
        )
        yield DONE


# 把内部结束原因翻成给用户看的文案；未知原因按上游中断处理。
def failure_message(reason: str) -> str:
    return {
        "queue_timeout": "等待模型名额超时，未发往上游",
        "connect_timeout": "连接上游超时",
        "first_timeout": "等待首段超时",
        "generation_timeout": "生成过程中超时，回答未完成",
        "client_aborted": "客户端停止接收",
    }.get(reason, "上游中断，回答未完成")
