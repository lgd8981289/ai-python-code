"""先验收一次提问，再用同一批请求对比两个版本。"""

import argparse

from pr_review import candidate, fixed
from pr_review.models import Request, UsageParser
from pr_review.providers import (
    FAIL,
    INVOICE,
    SHIPPING,
    DeepSeekMock,
    GLMMock,
    UpstreamError,
    reported,
)

# Python 3.12 的 type 语句给后面的类型起了个短名字。竖线 | 表示二选一。
# 这里传的是类本身，等实验里写下 create() 才会创建一个具体的聊天服务。
type ServiceFactory = type[candidate.ChatService] | type[fixed.ChatService]


# 不带参数运行时，只回放同事原来测过的那条开票请求。
def preview() -> None:
    service = candidate.ChatService()
    # 第一个参数是解析用量的函数，第二个参数 {} 模拟末段完全没有 usage。
    provider = DeepSeekMock(candidate.parse_usage, {})
    # Request 的前三个参数依次是请求编号、公司名和问题。INVOICE 是开票问题。
    result = service.chat(provider, Request(1, "乙公司", INVOICE))
    print(f"乙公司提问：{INVOICE}")
    print(f"回答：{result.reply_text}")
    print(f"连接池占用：{service.pool.active_count}/3")


# 单独把两份末段数据交给同一个解析函数，看看总用量能否区分未知和零。
def show_usage(parse: UsageParser) -> None:
    # 每轮把一对数据拆给 label 和 meta。reported(0, 0) 会生成带两个零的 usage。
    for label, meta in [("没返回用量", {}), ("明确返回零", reported(0, 0))]:
        print(f"{label}，总用量={parse(meta).total_tokens}")


# 甲先停，乙再问。create 选择聊天服务，parse 选择同一版的用量解析函数。
def show_replies(create: ServiceFactory, parse: UsageParser) -> None:
    # 运行 demo candidate 时，这一行相当于 service = candidate.ChatService()。
    service = create()
    # SHIPPING 是查快递的问题。stop=True 模拟甲在读到第一段后点击「停止生成」。
    a = service.chat(DeepSeekMock(parse, {}), Request(1, "甲公司", SHIPPING, stop=True))
    # 第一次 chat() 已经返回。先检查甲收到的文字，再看这次借出的连接还了没有。
    print(f"甲公司收到：{a.reply_text}")
    print(f"甲停止后，连接池占用={service.pool.active_count}/3")
    # 乙改用 GLM 问开票，调用的仍是上面的 service。省略 stop 就会读完三段。
    b = service.chat(GLMMock(), Request(2, "乙公司", INVOICE))
    print(f"乙公司收到：{b.reply_text}")


# 和最开始的 preview() 对照。乙仍用 DeepSeek 问开票，只在前面多了一次查快递。
def show_complete(create: ServiceFactory, parse: UsageParser) -> None:
    # 每组实验单独建服务，上一组的回答和连接计数都不会带到这里。
    service = create()
    provider = DeepSeekMock(parse, {})
    # 第一次调用会读完甲的回答。这里不保存返回值，接下来只看乙收到了什么。
    service.chat(provider, Request(1, "甲公司", SHIPPING))
    b = service.chat(provider, Request(2, "乙公司", INVOICE))
    print(f"甲读完，乙也用 DeepSeek，乙收到：{b.reply_text}")


# 分开验证借还和数据归属。能借到连接只说明有空闲名额。
def show_pool(create: ServiceFactory, parse: UsageParser) -> None:
    service = create()
    provider = DeepSeekMock(parse, {})
    # pool 和 service.pool 指向同一个连接池，后面的 5 次调用都查它的计数。
    pool = service.pool
    # range(1, 4) 只取 1、2、3。假如每次提前停止都漏还一条，3 个名额正好用完。
    for number in range(1, 4):
        service.chat(provider, Request(number, "甲公司", SHIPPING, stop=True))
        print(f"第 {number} 次提前停止，当前占用={pool.active_count}/3")
    # 第 4 次要能借到连接、读完整条流，还要核对回答里的每一段属于谁。
    result = service.chat(provider, Request(4, "乙公司", INVOICE))
    print(f"第 4 次读完，当前占用={pool.active_count}/3")
    print(f"第 4 次回答：{result.reply_text}")
    try:
        # FAIL 让上游交出第一段后，在调用方读取第二段时抛出异常。
        service.chat(provider, Request(5, "甲公司", FAIL))
    except UpstreamError as exc:
        # 调用方能捕获原异常，说明 chat() 在记录错误后继续把它抛了出来。
        print(f"第 5 次捕获到异常：{exc}，当前占用={pool.active_count}/3")
    print(f"累计借出={pool.total_acquired}，累计归还={pool.total_released}")


# 连续加入 103 条慢请求。每次模拟耗时 1500 毫秒，不实际等待。
def show_history(create: ServiceFactory) -> None:
    service = create()
    # 编号从 1 排到 103。每次都调用 chat()，所以写在方法入口的打印也会跑 103 次。
    for number in range(1, 104):
        service.chat(GLMMock(), Request(number, "乙公司", INVOICE, elapsed_ms=1500))
    history = service.slow_logs
    # page 是后台拿到的列表，entries 是服务保留的队列。按 1.4 的做法两边都查。
    page = history.recent()
    print(f"页面={len(page)} 条，后端保留={len(history.entries)} 条")
    # 下标 0 取第一条，-1 取最后一条，核对被淘汰的是最早的 3 条。
    print(f"请求编号从 {page[0].request_id} 到 {page[-1].request_id}")


# 不传参数只看原本的验证。传入版本名后，回放所有审查场景。
def main() -> None:
    # argparse 负责读取命令行参数。nargs="?" 允许省略版本名，choices 限定可选值。
    parser = argparse.ArgumentParser()
    parser.add_argument("version", nargs="?", choices=["candidate", "fixed"])
    version = parser.parse_args().version
    print("LLM_MODE=mock")
    if version is None:
        preview()
        return
    # 类名和函数名后面都没加括号。先选好实现，交给下面各组实验按需调用。
    if version == "candidate":
        create, parse = candidate.ChatService, candidate.parse_usage
    else:
        create, parse = fixed.ChatService, fixed.parse_usage
    print(f"版本={version}")
    show_replies(create, parse)
    show_complete(create, parse)
    show_usage(parse)
    show_pool(create, parse)
    show_history(create)


# 用 python -m pr_review.demo 运行时才开始演示。其他文件导入本模块时不会自动跑。
if __name__ == "__main__":
    main()
