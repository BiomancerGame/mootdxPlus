# eltdx343-p1 接口契约 v1

PLAN 评审基准，尚未实现。范围为 Python StdQuotes 与 F10Client，无 HTTP 路由和状态码。默认成功结果为原有 pandas.DataFrame，既有位置参数、排序和正常空表语义不变。仅以下新增项允许变更；修改本契约须返回 PLAN。

## A01–A03 全量分页

- 仅 bars_all、index_bars_all、transactions_all 在 sort 后新增仅限关键字的 max_retries 和 total_timeout，不透传给 to_data。max_retries 缺省 None：原客户端 auto_retry=True 时允许两次额外重拉，False 时为零；显式非负整数覆盖，排除布尔值。total_timeout 缺省 None：标准路径取 max(60 秒, 3 × 客户端 timeout)，无 timeout 时按 15 秒；显式值为正有限秒数。非法参数发请求前抛 ValueError。该预算覆盖所有轮次、连接与页面，不是每页重新计时。单页 bars、index_bars、transactions 不变。
- 标准路径为每轮使用一个独占的 TdxHq_API，关闭底层自动重试及心跳、开启异常，读取当前实例选定的 server，每轮重新建连但不自动换站。每轮 finally 断开，仅关闭本次拥有的资源，不修改共享客户端、全局配置或其 socket。使用单调时钟，建连/发页前限制超时至剩余预算和客户端 timeout 的较小值，返回后复核；超时后不再发请求或交付迟到结果。同步底层阻塞不保证硬实时中断。此路径有一次额外建连成本。
- 现有注入客户端、重写的 transactions 等保留调用入口，不擅自新建真实连接。能提供受控重建能力才重拉；否则原样处理成功结果、失败显式报错。自定义入口已把失败转为空表时无法反推原因，须在文档声明边界。不得以测试客户端替代标准路径的验收。
- 先读取原始页，再格式化。正常空列表为结束；非空短页包含在结果内；满页继续。K 线只对最终一轮整体格式化一次。分笔复用单页时间和 order 的构造逻辑，保留同一秒多笔与 sort=False。page_size 原上限 800，max_pages 沿用既有默认值及 None，每轮从零计数；触顶仍抛原 RuntimeError，禁止重试。
- 仅明确的连接超时、丢失、断开（含 tdxpy 包装的 original_exception）可重拉；每次清空本证券本轮，重置起点至 0。连接建立失败也消耗轮次。不得把所有 OSError、协议头异常、解析、参数或业务错误视为网络故障。None 为无有效响应，不等于空页；没有可识别网络原因即失败，不猜测重试。保留原参数/业务/解析异常链。新增 mootdx.exceptions.PaginationError（RuntimeError 子类），不可判定响应、网络恢复耗尽或超预算时携带 operation、symbol、start、attempt（从 1 开始）、reason，抛出时不附部分数据。原 raise_exception=False 也不吞掉全量读取失败。正常空页并不证明服务器没有遗漏历史数据。

## A04–A05 批量快照

- quotes_batch 在 batch_size 后新增仅限关键字 on_error，默认 legacy。legacy 保留旧的拆批、返回类型、校验失败返回空表及空批跳过语义；发现校验失败、无响应、可识别缺漏时增加汇总警告，不自动切换策略。raise 遇到首个错误即抛 QuoteBatchError（RuntimeError 子类，errors 属性含可定位的失败记录），不返回部分数据。skip 记录警告并仅返回成功表。collect 返回二元组 (data, errors)，两项均为 DataFrame；空请求时仍保持对应结构。未知策略在发请求前抛 ValueError。
- quote_depth、shortline_indicators 支持 legacy、raise、skip；显式 collect 在调用前抛 ValueError，引导改用 quotes_batch，避免把二元组传给 DataFrame 处理。默认调用不要强制向第三方客户端注入新关键字。原行情和指标列不变。
- 增强模式只接受字符串或字符串列表，允许无前缀或大小写不敏感 sh/sz 加六位 ASCII 数字。按现有市场路由识别，明确不支持的市场单独标记，不混入标准 tdxpy 快照请求。每批至多 80。每个原始输入以零基位置标识，按 (market, code) 分组并按出现次序逐条消耗回包，恢复输入顺序；不得复制一条报价填充多个请求。无对应记录记 missing，不推定无效证券；无响应记 no_response。多余回包不得混入成功集；不可识别或多余回包按该子批协议异常处理，不二分。空列表对非空请求表示整批缺漏。
- skip/collect 仅在有明确证券参数错误证据时二分，直至单项；不能仅凭通用 ValidationException 推断（tdxpy 也包装解码 ValueError）。某原批 n 项至多 2n−1 次子批方法调用，网络/无响应/解析错误不二分、不叠加业务层重试，继续后续批次；底层既有重试单独计。未知程序错误直接抛出。正常及已隔离的失败位置总数等于输入数量。
- errors 列顺序：position、symbol、market、code、kind、message。原输入无法解析的 market/code 留空；kind 取 invalid_symbol、unsupported_market、missing、no_response、transport、protocol、request。信息简短，不含连接参数或原始报文。所有模式沿用原有 symbol、batch_size 位置及上限。

## A06–A07 数据语义核查

本版不冻结未经验证的倍率、分钟空值策略或新产品规则。不改通用 to_data、vol/volume/amount、市场路由、复权公式或代码段。若样本证实偏差，记录差异和影响面，暂停相应变更并返回 PLAN，以 v2 明确数值、字段与兼容规则后再修。样本不足标记未验证。

## A08 结构化 F10

保留 F10C、F10、F10Client 的公开签名、栏目顺序、重复选择、首个同名匹配、别名、空表列、未知栏目 ValueError 和 TTL 键/复制语义。标准客户端一次 load 只取一次目录，校验完全部名称后按行的 filename/start/length 读正文。别名入口传递已取目录，不能二次查询；直接 sections 同键命中零请求。覆盖旧 F10/F10C、无原生读取能力或元数据缺失时回退原 F10 方法，不绕过覆盖；已发请求失败不得假借兼容降级重复读取。缓存未命中且元数据完整时 N 栏目调用上限为 1 次目录 + N 次正文，不计传输层内部重试。不新增 HTTP、跨调用目录缓存或全局配置。
