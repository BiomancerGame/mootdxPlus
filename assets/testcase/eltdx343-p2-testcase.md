# eltdx343-p2 · P2A 离线验收用例 v1

状态：PLAN 冻结，待批准，以下均为预期而非实测结果。依据 [接口契约 v1](../api/eltdx343-p2-api.md)。目标测试文件 `tests/quotes/test_bars_batch.py`。无 UI、浏览器或真实行情依赖。

## 测试环境与判据

- 参照 `tests/quotes/test_pagination_recovery.py` 的 native / injected 分离方式，在初始化前替换配置与 TdxHq_API；禁止真实联网。并行假客户端按代码、轮次、页起点独立编排，重复代码用受控顺序或单独关联任务标识，不共享无锁迭代器。记录线程、连接身份、创建/关闭、目标、选项、请求轨迹及回包。断言发生在显式关闭主实例之前。
- 以锁保护计数与轨迹，用事件、屏障和可控单调时钟制造重叠、乱序和超时。跟踪提交、收割、活跃请求、未关闭分页连接四类事件，不能只统计线程数或建连总数。超时等待仅作防挂死保护；测试必须在 finally 释放事件并回收线程，不靠 sleep、耗时倍数或调度运气判定。
- 每个原生用例共同断言：主连接收发次数为 0 且未被关闭或改超时；同站独占、无心跳、无底层重试、抛异常开启；调用结束或抛出后分页连接全释放，无遗留执行器工作线程。不得将空结果判定为失败或用缺失值充当成功数据。

## 验收矩阵

| 编号 / 契约 | 场景与输入 | 预期及证据 |
|---|---|---|
| T01 / B01 | 单字符串、空列表、全无效；None、元组、生成器；缺参、位置传入 workers、adjust、batch_timeout、on_error | 单项仍返回列表；空输入为 `[]`；全无效仅返回逐项错误。后三类容器 ValueError，签名冲突 TypeError。空输入和非法请求不建池、不新增连接、不读页。 |
| T02 / B01 | 空列表及合法列表分别搭配非法公共参数：布尔冒充数值、workers 0/17、负重试、非正页数/页长、浮点页长、字符串页长、sort=1、超时 0/负/NaN/无限/超出浮点范围、频率 -1/12/未知/数字字符串 | 均在 I/O 前 ValueError。边界 workers 1/16、page_size=801 实发 800、max_pages=None、max_retries=0、正小数秒均有效。 |
| T03 / B01–B02 | 参数化 0–11 及 B01 全部频率名；合法代码 000001、600036、830001 混入错误前缀、空白、全角数字、短码、非字符串 | 逐项核对实发 frequency、market、code，特别是 days=4、day=9，市场分别按现有路由 0/1/2。坏项 invalid_symbol，无请求；不把支持路由当作线上数据证明。 |
| T04 / B02 | 输入 A、B、A、C，控制 B 先完成，A 两次返回不同记录，C 首个空页；另测全失败 | 列表等长，逐项键及错误键严格按契约；位置 0–3 与原值不变，A 读取两次且结果不共享，C 为成功空表。失败无部分表，未知页坐标为 None。 |
| T05 / B02、B04 | 与 bars_all 使用两份相同脚本，覆盖满页后短页、空尾页、DataFrame 页、日期乱序、重复时间戳、vol、数值 0；sort 两值 | 用 pandas.testing.assert_frame_equal 对照索引、列、值、顺序和类型；只对完整轮次格式化一次，不进入复权。 |
| T06 / B03 | N=7、W=2，首两项同时阻塞，固定第一项不放，放行第二项后等待第三项启动；另测 N=2、workers=16 及默认值 | 首次只提交 2，第三项在第一项结束前启动，未归集峰值、活跃读取峰值和分页连接峰值均为 2；N 小于上限按 N，默认及仅一项在调用线程无池。 |
| T07 / B03–B04 | A、B、C 并行，B 页长 2，第二页抛 TimeoutError 或包装的 ResponseRecvFails，重读首轮与末轮数据不同 | A、C 各只一轮；B 两连接各请求 `[0,2]`，前连接先关再建，第一次满页被丢弃；仅末轮结果，峰值不超窗口。 |
| T08 / B04–B05 | 建连返回假值或抛 TdxConnectionError、读页传输失败；auto_retry 真/假与显式 0/1 交叉；旁项成功 | 默认最多 3/1 轮，显式最多 1/2 轮；耗尽记 transport、实际 start 及末轮 attempt。关闭失败连接，结果不重试成功位置。 |
| T09 / B04 | 注入单调时钟，先让一个位置排队超过单项预算，再让其正常开始；另一项跨轮耗时，在连接或页返回时刚到截止 | 排队不扣预算；检查默认 60 秒、timeout=30 时为 90 秒及显式预算，连接和读页超时取较小值；重试不重置，迟到页不交付，deadline 后无新页，其他位置独立。 |
| T10 / B04–B05 | 首空页、满页后 None、标量、缺时间、缺行情字段、跨页时间键切换、重复列；开启重试 | 空页成功；None 为 no_response，坏页 invalid_response，逐一验证 start/attempt，无额外轮次或前页残留，其他证券继续。 |
| T11 / B04–B05 | 页长 2、上限 1，分别返回短页及满页；页长 800 连续 82 个满页，max_pages 分别为 None 和 82；另测页长 255 时起点 65535 | 短页成功；满页 max_pages、start=2。82 页后下一起点 65600 不发请求，依次记 offset_limit、max_pages；65535 可发并用短页正常结束。无截断成功、无重试。旧三个全量接口触顶仍为原 RuntimeError 和文案。 |
| T12 / B05 | B05 中 protocol 与 request 各类型直接及 tdxpy 包装；无原因的 TdxFunctionCallError；错误含模拟地址和私有文本 | 仅当前项失败，分类与表一致，无原始信息，无重试，不暴露异常对象，后续位置继续；非 PaginationError 的 start 和 attempt 均 None。 |
| T13 / B03 | 替换 client、无 _native_client、子类、实例覆写 bars_all / _page_client / _read_pages，workers=4；注入客户端中途断开；另测缺 client | 串行调用原入口，不偷偷联网，不关闭注入对象，不增加批层重试。验证参数和线程身份；覆写返回错误类型或签名不兼容抛 TypeError；缺 client 的标准链有合法项时 RuntimeError。 |
| T14 / B03、B05 | W=2，首项普通 RuntimeError、另一项被事件阻塞、后续尚未提交；另测同一轮收割双故障、未启动任务和提交异常 | 观察故障后不再补位；验证取消未启动任务、等待运行项清理后原错上抛、不返回部分结果。同组多错按最小位置。可用受控执行器精确构造未启动及双故障，真实线程清理须另证。 |
| T15 / B05 | 非传输 OSError、未知包装原因、未知分页 reason、与触顶同文案的普通 RuntimeError、不可解析日期、断开时底层 shutdown 失败 | 未知故障保留类型与异常链，不按文案猜测，不伪装单项错误；断开异常沿用 P1 socket 兜底关闭，主连接与全局配置不变。 |
| T16 / 全部 | 重复运行并发用例、P1 分页和快照回归、完整非在线套件、检查变更范围 | 每轮退出码 0、无新增失败或意外跳过；记录通过、跳过、排除数和运行环境；确认无依赖、配置、旧契约及无关文件变动。 |

## 执行阶段的验证命令（本页无执行结果）

在独立工作树根目录，以 PowerShell 设置 `$py='D:/vsproject/mootdxPlus/.venv/Scripts/python.exe'`，每条命令后单独记录 `$LASTEXITCODE`。测试先红后绿，红灯只接受对应尚未实现的行为，不接受导入、环境或外网故障。

1. `& $py -B -m pytest -p no:cacheprovider tests/quotes/test_bars_batch.py -q`；绿色后独立重复 3 次，关注 T06、T07、T14。
2. `& $py -B -m pytest -p no:cacheprovider -m 'not online' tests/quotes/test_pagination_recovery.py tests/quotes/test_quotes_batch_errors.py tests/quotes/test_quotes_p1.py -q`
3. `& $py -B -m pytest -p no:cacheprovider -m 'not online' -q`
4. `git -c safe.directory=D:/vsproject/mootdxPlus-clean-push diff --check`，另检未跟踪新文件、冻结资产 SHA256 与 `status --short --untracked-files=all`；不暂存、不提交。

历史基线：305 passed、46 skipped、41 deselected；仅供对比，不当作 P2A 结果。Python 3.8 无实机时记录未验证；静态审阅只检查语法和标准库边界。在线吞吐、真实历史覆盖、P1 T08/T09 独立数值验证不计入本矩阵。
