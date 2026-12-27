# eltdx343-p1 验收用例 v2｜审查反例回归

PLAN 冻结稿，尚未执行。保留 [T01–T12](eltdx343-p1-testcase.md)，新增 [v2 契约](../api/eltdx343-p1-api-v2.md) 的 T13–T17。只使用受控离线输入，禁止真实建连。每组先在对应修复前记录预期失败，再以相同输入复测；已有行为的保护用例应持续通过。

## T13 · tests/quotes/test_pagination_recovery.py（R01）

- 两种 K 线分别以 page_size=2，首批两条 datetime/close，第二批 `[{}]`、`[None]`、好坏混页、缺时间或缺行情值、空白时间、仅空值行情、非映射行、重复列或有行无列的表。另测首批异常。断言 `invalid_response`、operation、symbol、start=2 或 0、attempt=1，调用只到错误页，未格式化、无部分结果；用可重建工厂验证即使有预算也不重试。首轮断线再遇坏页时 attempt=2，start 按新轮计算。
- 一行含 datetime/close/vol 的 DataFrame 只出一条，保持输入不变；仅 close/vol 或时间只在索引的表显式报错。零行表、空元组、空列表正常结束；满页再短页、date 单键、datetime+price、datetime+vol/amount、成交量 0 均通过。混用导致索引键变化的页拒绝。断言成功只格式化一次、排序与 sort=False 均保留。
- 复核整页 None 为 no_response，解析异常保留原类型，max_pages 和预算耗尽维持 v1；重跑 T01–T04、T08 包装层和自定义 transactions 返回仅含 price 的 DataFrame、同秒多笔及 order。

## T14 · tests/quotes/test_quotes_batch_errors.py（R02）

- 模拟仅含 600036 时抛 ValidationException，field 分别为 symbol/code。000001 单独成功，600036 单独 raise 为位置 0 的 invalid_symbol 且 batch_positions 为 None。两项合批后再接下一批，raise 仅发一次，errors 仅一行，前四项 None、kind=request，batch_positions=(0, 1)，文本不误报首项、不含私有信息。相同两项 collect/skip 均用 3 次调用保留 000001，collect 仅位置 1 失败。
- 首批成功、第二批含重复项整批失败，检查元组为原始位置 (2, 3)，不交付首批数据。覆盖多项 transport、protocol、no_response 和普通 request，各自保留 kind；空列表、少回重复项仍给出首个 missing 的实际位置，非批级。预检坏代码零调用、旧构造可用。T05–T07 保护四策略、六列顺序、重复匹配、派生接口和请求上限。

## T15 · tests/quotes/test_quotes_batch_errors.py（R03）

- 分别注入直接 zlib.error 和真实 TdxHq_API(raise_exception=True, auto_retry=False) 的包装路径，仅替换 GetSecurityQuotesCmd.call_api 的返回/异常，不访问网络。两批各一项，首批解压错、次批成功。skip 与 collect 各调用两次，只交付次批，skip 核对汇总，collect 仅位置 0 标 protocol；raise 一次即抛 QuoteBatchError，位置 0、protocol。
- 首批改两项，核对无二分、无额外重试，collect 对两个原位置记 protocol，raise 批级 protocol 且位置元组准确。直接和包装 KeyError 保持原异常向外传播；legacy 与 v1 一致。

## T16 · tests/quotes/test_pagination_recovery.py（R04）

- 使用真实 tdxpy 连接管理逻辑，以假 TrafficStatSocket 代替传输；connect 抛 ConnectionRefusedError，shutdown 抛 OSError，disconnect 清空引用。auto_retry=True 且预算充足，断言 3 轮、3 个不同 socket、逐个 close 一次，最终 PaginationError 为 transport、attempt=3、start=0，原因链保留连接异常。
- 正常断开只关一次；无 socket、自引用、已关、共享及注入对象无额外关闭。shutdown 和兜底 close 连续报预期错误时原始读取异常仍可追溯，无清理触发的重拉。复跑 T02–T03 的成功、断线、超时及原连接隔离场景。

## T17 · 文档、回归和回滚

在 clean-push 目录用下列 PowerShell 命令。先核对运行时、导入路径及 v1 包，再运行完整基线；逐项验证 T13–T16 后做定向及完整回归。遇到站点访问则停止该项并单列；标记过滤不代表物理断网。

```powershell
$d = 'D:/vsproject/mootdxPlus-clean-push'
Set-Location -LiteralPath $d -ErrorAction Stop
$py = 'D:/vsproject/mootdxPlus/.venv/Scripts/python.exe'
& $py -B -c 'import sys,mootdx,tdxpy;print(sys.version,mootdx.__file__,tdxpy.__file__)'
& $py -B -m pytest -p no:cacheprovider -m 'not online' -q tests/quotes/test_pagination_recovery.py tests/quotes/test_quotes_batch_errors.py tests/quotes/test_quotes_p1.py tests/quotes/test_quotes_p1b.py tests/test_shortline.py tests/quotes/test_index_volume.py tests/tools/test_etf_classification.py tests/test_f10.py
& $py -B -m pytest -p no:cacheprovider -m 'not online' -q
git -c safe.directory=$d diff --check
```

逐次记录命令、输入、原始结果、退出码、失败/跳过/排除和相对 v1 的变化。v1 REVIEW 历史参考为定向 133 通过、全量 232 通过，非 v2 固定计数。要求新增反例全绿、既有离线用例无新增失败或无解释跳过；对未跟踪文件另查差异、空白和 Python 3.8 语法，不以语法检查代替实机。README 的异常字段、示例、策略及未发布日志逐项核对。独立副本回滚后恢复 v1 的 12 项逐字节内容和基线行为，另一个副本应用差异后匹配 v2。T08/T09 实值、在线和 3.8 实机缺证项分开记录，不计通过。无界面或截图验收。
