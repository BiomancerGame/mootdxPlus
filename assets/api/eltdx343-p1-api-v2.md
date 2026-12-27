# eltdx343-p1 接口契约 v2｜第一阶段审查修订

PLAN 冻结稿，待批准执行。以 [v1](eltdx343-p1-api.md) 为基础，仅以下增量优先。对应 [T13–T17](../testcase/eltdx343-p1-testcase-v2.md)。无 HTTP 状态码、UI、配置或依赖变动；公开行情方法签名、参数默认值和成功表结构不变。

## R01 · K 线整页验收（A01–A02）

- 仅 `bars_all`、`index_bars_all`。在 `read_pages` 拿到本页、复核预算后，先区分响应，再规范化并验证每一行，最后才缓存本页、判断短页或推进 start。整页 `None` 仍为 `no_response`。空列表、空元组、零行 DataFrame 正常结束；有行无列不是空页。其他容器为 `invalid_response`。
- 列表或元组的每项须为 Mapping。非空 DataFrame 要求列名唯一，按行转为记录，时间取显式列，不猜测索引或把列名当记录；仅有索引时间的表不满足契约。不修改输入。页长按行数计算，保留顺序、原字段及重复行。
- 每条记录至少有非空时间标量和一个非空行情标量。时间键沿用 `to_data` 的索引优先级：有 `date` 用 `date`，否则用 `datetime`；同一轮有效时间键一致，两个键同时存在则两者均须非空。行情键取 `open/high/low/close/price/vol/volume/amount` 任一。None、NaN、NaT、pd.NA、空白字符串和容器不算有效标量；数值 0 有效。不要求全套 OHLC，不校正单位、不填值。本项只检查结构，不预解析日期或强制转换数值；原格式化/解析异常依旧向上抛出。
- 结构不符即 `PaginationError(reason='invalid_response')`，保留 operation、symbol、当前页零基 start 和从 1 起的 attempt。任一行失败即终止，不跳行、不再请求、不重拉、不返回前页。成功只对最后完整一轮调用一次 `to_data`。原有明确网络错误同站从 0 重拉、总预算、max_pages、排序规则不变。单页接口、历史分笔及其自定义 DataFrame 路径不应用本校验。

## R02 · 首错即停与故障定位（A04–A05）

`on_error='raise'` 仍抛 `QuoteBatchError`，不二分、不请求后续批、不交付部分成功表。`errors` 是仅含一条字典的列表，键顺序仍为 `position, symbol, market, code, kind, message`。新增异常属性 `batch_positions`，构造时为可选关键字，旧的单参数构造仍有效。

| 定位依据 | errors[0] | batch_positions |
|---|---|---|
| 本地预检失败、单项请求失败、可逐项匹配的首条 missing | 保留 v1 零基位置、原输入及可解析市场代码；单项明确 code/symbol 校验错为 invalid_symbol | `None` |
| 多项请求仅知 code/symbol 字段出错，未定位到具体输入 | 前四字段全为 `None`，`kind='request'` | 实际发送的原始零基位置元组，按请求顺序，不去重 |
| 多项整批失败且无法定位单项 | 同样置空前四字段；保留 `transport/protocol/no_response/request` 的实际分类 | 同上 |

位置元组表示受影响的请求，不是坏证券名单。批级异常文本显示批次位置和 kind，不显示 `position None` 或指向首项；message 采用固定简短分类文案，不含原始报文、连接参数或底层私有消息。空响应列表仍按匹配缺漏处理，区别于整页 None。`skip/collect` 继续按原位置逐项处理，仅明确证券字段错误才二分，单批 n 项最多 2n−1 次业务调用；`collect` 错误表仍为六列、整数位置，不加批级行或列。`legacy` 不变。

## R03 · 报价解压失败（A04–A05）

标准库 `zlib.error` 直接抛出或作为 `TdxFunctionCallError.original_exception` 时，增强策略分类为 `protocol`。不二分、不额外业务重试。`skip` 汇总告警，`collect` 为受影响原位置逐条记错，两者继续后续批；`raise` 依 R02 单项或批级首错即停。只处理已知异常类型，不做字符串匹配，不吞未知直接异常或含未知原因的包装异常。底层已吞异常且仅返回 None 时仍记 `no_response`。不改变底层重试或 legacy。

## R04 · 独占连接释放（A01）

三个全量接口仅在本轮有独占工厂时，于 finally 中在调用 disconnect 前保留本轮 socket 引用。正常断开不补关。断开抛 OSError 或 TdxConnectionError 且引用有效、并非客户端自身、未明确已关闭时，针对保存的 socket 尝试一次 close；不得再依赖清空后的 client.client。预期清理异常（OSError、TdxConnectionError）不得替换原异常及原因链，也不增加轮次。无 socket、已关闭、共享或外部注入实例不补关。清理失败只说明尝试过释放，不据此保证系统资源已释放。网络分类、重拉次数与总预算不变。
