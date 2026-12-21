// 2.2 的 JavaScript 对照。直接在浏览器控制台运行，无需依赖或网络。
// 先运行 compare()，再运行 compare(true) 对照数据已经在内存里的情况。
async function compare(cached = false) {
    const cache = { A: "数据 A", B: "数据 B" }

    // 即使直接返回已有的数据，async 函数仍然会返回一个 Promise。
    async function readCache(name) {
        return cache[name]
    }

    // 用定时器模拟两个独立请求。ms 以毫秒为单位。
    async function load(name, ms) {
        console.log(name, "开始")
        if (cached) {
            await readCache(name)
        } else {
            await new Promise(resolve => setTimeout(resolve, ms))
        }
        console.log(name, "结束")
    }

    // 调用时先执行函数体，碰到 await 后才回到这里。
    const a = load("A", 100)
    const b = load("B", 20)
    console.log("准备等 A")
    await a
    await b
}

// 复制到浏览器控制台时，把文件内容一起复制即可。只输出本地模拟结果。
compare()
