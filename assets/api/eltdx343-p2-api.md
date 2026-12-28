# eltdx343-p2 · P2A 多证券全量普通 K 线接口 v1

状态：PLAN 冻结，待批准，尚未实现。基线 d5db5b9。仅 Python 库，无 HTTP 请求、状态码或页面。对应 [验收用例](../testcase/eltdx343-p2-testcase.md)。修订须另存新版本并重新审批。

## B01 · 调用与预检

`StdQuotes.bars_batch(symbols, frequency=9, page_size=800, max_pages=200, sort=True, *, max_workers=1, max_retries=None, total_timeout=None)`

仅针对 `get_security_bars` 普通、不复权 K 线；“全量”指一次完整分页正常结束，不推断服务器历史覆盖度。除 symbols 外的位置参数沿用 bars_all 的次序。先在调用线程完成公共选项与输入容器校验、复制输入列表、分配零基位置，随后才允许建池、建连或读页。公共参数的值或类型非法均抛 `ValueError`，包括空列表调用。缺少必填参数、未知关键字（含 adjust、batch_timeout、on_error）或违反仅关键字约束按 Python 签名抛 `TypeError`。不透传任意 kwargs。

| 参数 | 规则 |
|---|---|
| symbols | 单个 str 视为单项；list 按原位置浅复制，空表返回 `[]`。None、元组、生成器等其他容器非法。列表中的坏项只影响自身，见 B02。 |
| frequency | 非布尔 int 0–11 或精确小写名称；按 mootdx.utils.FREQUENCY 依次为 `5m, 15m, 30m, 1h, days, week, mon, ex_1m, 1m, day, 3mon, year`。先验证再用 get_frequency；不接受数字字符串、dk 或未知名称，不走旧的静默回退。 |
| page_size / max_pages | 正 int，均排除 bool。page_size 经 _page_size 封顶 800，不接受数值字符串或浮点数。max_pages 也可为 None（仅取消页数上限），每轮独立计页。 |
| sort | 仅 bool，True 对各自非空表按索引升序，False 保留完整轮次中原页、行顺序。 |
| max_workers | 非布尔 int，1–16。默认串行，显式大于 1 才允许并发。16 是本版调用级保护值，不表示服务器容量。 |
| max_retries | None 按主客户端 auto_retry 为真取 2，否则 0；或显式非布尔非负 int。仅指额外整轮次数。 |
| total_timeout | None 按 max(60, 3 × 客户端 timeout) 秒，缺省 timeout 按 15 秒；或非布尔、正、有限的 Real 秒数，须能表示为有限浮点数。见 B04。 |

## B02 · 按位置交付

返回普通 `list`，每项为普通 `dict`，键依次固定为 `position, symbol, data, error`。长度与输入项数相等；position 为零基 int，symbol 保留原输入值。每个位置单独请求、单独归集，重复代码不去重、不复制其他位置结果，不按完成次序交付。不增加合并表、代码字典、跳过或首错模式。

- 代码仅接受六位 ASCII 数字字符串，不去空格、不补零、不剥前缀。无效项（包括整数、空串、带 sh/sz、全角数字）为 `invalid_symbol`，不请求。合法项交由 get_stock_market 依原规则路由，传入原六位字符串，不重新规定市场、不承诺实际挂牌或数据可用性。这里不是快照接口，不照搬其二市场过滤。
- 成功：data 为独立 pandas.DataFrame，error 为 None。首个正常空页也是成功空表；非空短页纳入结果。列、日期索引、vol/volume 和重复时间戳按相同参数的 bars_all，不写入位置列，不复权、不改单位。
- 失败：data 为 None，error 为键顺序 `kind, start, attempt` 的 dict。kind 取 B05 枚举，start 为请求页的零基起点，attempt 从 1 开始；仅来自可定位的 PaginationError 时填写两项，否则均为 None。没有部分表、异常实例、连接地址、报文或底层消息。逐项失败继续处理其他位置。全部失败仍交付完整位置列表。

## B03 · 调度和所有权

- 仅原生 StdQuotes、非空 client 与 _native_client 同一对象且读取链未覆写时并行。子类、注入客户端、实例覆写 bars_all、_read_pages 或 _page_client 均在调用线程串行，不创建调度线程。标准分页链遇到注入客户端时 factory=None，只使用原客户端一轮，不重试、不建连、不关闭；缺失 client 且有可请求项的标准链抛 RuntimeError，不自动连接。
- 覆写 bars_all 时按原位置逐项调用该绑定入口，传入标准化的 symbol、frequency、page_size、max_pages、sort 和 max_retries、total_timeout，要求兼容原签名并返回 DataFrame；不兼容时抛 TypeError，不改走原生请求。覆写其他内部钩子时仍经过相应钩子。自定义实现自身的网络、空表、重试、超时和异常语义由其负责；批层不代为重建、不推断被吞掉的失败。仅对标准分页路径保证 B04 的页数、起点和预算控制。
- 有效任务数为 N，原生窗口 W=min(N, max_workers)。N=0 不创建执行器，W=1 在调用线程直接读。W>1 仅本次调用持有 ThreadPoolExecutor。按输入次序提交，任一时刻已提交而未归集的任务 ≤ W；收割同一批已完成任务并检查异常后才补空位，禁止预提交全部或按固定波次等待慢任务。任务不等待同池其他任务。调用线程负责写入结果槽。
- 每个位置每轮独占一条分页连接，沿用当前站点，禁用心跳及底层自动重试，开启异常。所有完成路径经 P1 finally 释放，再尝试下一轮；同时新增的分页连接 ≤ W。主连接不参与原生分页，不计入窗口，不变更全局配置、instance 或主连接。不得在工作线程构造 StdQuotes。调用者在读取期间不得并发替换或关闭同一实例。此限制不是进程级配额；结果表累计内存不受 W 限制。

## B04 · 分页与恢复

- 标准批量路径复用 bars_all 的取页和格式化逻辑，内部操作名 `bars_batch` 必须纳入 P1 K 线校验，与 bars_all 同样检查结构及跨页时间键。只对最后成功完整轮次执行一次 to_data。每只从 start=0 顺序读页，满页按实际 page_size 增加起点；不得跨页并发、跨轮拼接或跨站恢复。
- 仅 P1 is_transport 识别的传输故障（含建连失败）消耗重试额度。失败轮全部丢弃，同一任务关闭连接后从 0 重读，不重排其他位置。没有批层二次重试。预算从该位置进入 read_pages 开始按单调时钟计算，覆盖建连、所有页和重试，不计排队或格式化。沿用 P1 剩余时间检查，不接收超期读回的页；同步阻塞及清理可延迟返回。不引入整批 deadline 或硬中止。
- 达到 max_pages 仍是满页时，报告 `max_pages`，start 指下一未请求的起点；短页恰在上限则成功。若仍可继续但下一起点大于 65535（tdxpy 0.2.7 的 start 为无符号 16 位），在发页前报告 `offset_limit`，start 为该起点，禁止回绕或返回截断数据。两者同时满足优先 max_pages。新原因仅供 bars_batch；旧操作触顶仍按原 RuntimeError 及文案抛出。

## B05 · 错误与终止

| kind | 依据与处置 |
|---|---|
| invalid_symbol | 仅本地格式失败；不分配工作名额。 |
| transport / deadline / no_response / invalid_response | 直接采用 P1 PaginationError 的同名 reason；分别表示传输耗尽、超预算、None、页或行结构不合格。明确传输失败仅在 B04 内重拉。 |
| max_pages / offset_limit | B04 的批量专属 PaginationError，均不重试。 |
| protocol | 读取期间出现 ResponseHeaderRecvFails、struct.error、UnicodeError、zlib.error，含 TdxFunctionCallError 的一层 original_exception；不重试。 |
| request | 读取期间出现 ValidationException、SendRequestPkgFails（含上述包装）或无原始原因的 TdxFunctionCallError；不推定坏代码，不重试。 |

仅在请求边界分类明确异常。覆写 bars_all 直接抛出 P1 已识别的传输异常时仅记 transport，位置字段由外层给出，start/attempt 均 None，不另重试。其余未列出的异常（包括未知包装原因、未知 reason、普通 RuntimeError、非传输 OSError、日期格式化异常、工作池故障）保留原异常向调用者抛出，不做文本匹配。观察到致命异常后停止补位，逐一取消未启动任务，等待运行中任务按自身预算结束并清理，随后抛出，不交付部分列表；同一次收割有多个致命错误时按位置最小者报告。已启动请求可能发生，不承诺首错前未预发。Python 3.8 使用 Future.cancel 和 shutdown(wait=True)，不依赖 cancel_futures。既有 quotes_batch 的所有策略、异常和发包顺序不变。
