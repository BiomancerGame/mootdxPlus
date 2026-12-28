mootdxplus - 通达信数据读取接口
==============================

[![GitHub stars](https://img.shields.io/github/stars/BiomancerGame/mootdxPlus?style=social)](https://github.com/BiomancerGame/mootdxPlus)
[![GitHub issues](https://img.shields.io/github/issues/BiomancerGame/mootdxPlus)](https://github.com/BiomancerGame/mootdxPlus/issues)
[![License](https://img.shields.io/github/license/BiomancerGame/mootdxPlus)](LICENSE)

## 项目说明

mootdxplus 是在原 [mootdx](https://github.com/mootdx/mootdx) 项目基础上继续维护和扩展的版本。

非常感谢 mootdx 项目以及原作者长期以来的工作。我非常喜欢之前的 mootdx 项目，它为通达信数据读取提供了很好的基础。由于原项目目前更新较少，本项目会在尊重原项目设计和开源协议的基础上，继续修复问题、补充接口能力，并逐步增加更多新的功能。

当前项目名称为 **mootdxplus**。为了兼容已有代码，Python 包名和导入路径仍保持 `mootdx`，例如：

```python
from mootdx.quotes import Quotes
```

如果你也需要一个持续维护、可扩展、对量化研究和数据分析更友好的通达信数据读取工具，欢迎 Star、提 Issue 或提交 PR。你的反馈会直接影响这个项目接下来优先补齐哪些能力。

**郑重声明: 本项目只作学习交流, 不得用于任何商业目的.**

-   开源协议: MIT license
-   原项目仓库: <https://github.com/mootdx/mootdx>
-   原项目文档: <https://www.mootdx.com>
-   当前项目仓库: <https://github.com/BiomancerGame/mootdxPlus>
-   问题交流: <https://github.com/BiomancerGame/mootdxPlus/issues>

当前增强能力
------------

-   修复并增强 TDX 行情主站探测能力，提升 `bestip=True` 的可用性。
-   修复历史分笔 `transactions()` 参数调用问题，补充 `date`、`datetime`、`code`、`order` 字段。
-   新增 `transactions_all()`，支持按日期分页获取全日历史分笔。
-   新增 `bars_all()` / `index_bars_all()`，支持全量 K 线分页获取。
-   新增 `quotes_batch()`，支持批量行情自动拆批。
-   新增 `quote_depth()`，支持五档盘口字段读取。
-   新增 `auction()`、`capital_flow()`、`fund_flow()`、`boards()`、`board_members()`、`belong_boards()`、`board_summary()`、`board_ranking()`、`market_stat()`、`symbol_info()`、`price_limits()`，补齐 P1-B 核心行情增强接口。
-   新增 `minutes_recent()`、`minute_extra()`、`mini_chart()`、`gbbq()`、`shares_at()`、`turnover()`、`finance_batch()`，补齐 P2 数据补全接口。
-   新增 `mootdx.cninfo`、`mootdx.indicators`、`mootdx.offline`，支持公告检索、技术指标和本地 vipdoc 写入。
-   增加离线单元测试和真实联网验收测试，便于持续维护。

### P1 行情能力

| 优先级 | 能力 | 方法 | 状态 | 说明 |
| --- | --- | --- | --- | --- |
| P1 | 历史分笔全日分页 | `transactions_all()` | 已支持 | 基于历史分笔分页合并，补齐高频成交数据。 |
| P1 | 五档盘口/深度行情 | `quote_depth()` | 已支持 | 基于 TDX 已解析盘口字段，便于构建行情面板。 |
| P1 | 批量行情自动拆批 | `quotes_batch()` | 已支持 | 自动按批拆分大列表，提升大批量行情查询稳定性。 |
| P1 | 全量 K 线分页 | `bars_all()` / `index_bars_all()` | 已支持 | 分页拉取并合并 K 线，适合历史数据补全。 |
| P1 | 集合竞价 / 09:25 快照 | `auction()` | 已支持 | 返回开盘集合竞价阶段成交明细。 |
| P1 | 当日/近实时资金流向 | `capital_flow()` | 已支持 | 返回最新资金流向快照。 |
| P1 | 历史资金流向 | `fund_flow()` | 已支持 | 支持按日期范围过滤历史资金流向。 |
| P1 | 板块列表 / 成分股 / 所属板块 | `boards()` / `board_members()` / `belong_boards()` | 已支持 | 支持行业 `HY`、概念 `GN`，兼容 TDX 板块文件兜底。 |
| P1 | 板块汇总 / 板块排行 | `board_summary()` / `board_ranking()` | 已支持 | 汇总成交额、资金流向、涨跌家数等字段。 |
| P1 | 市场统计 | `market_stat()` | 已支持 | 基于通达信统计指数返回涨跌家数、涨跌停家数等。 |
| P1 | 个股基础信息 | `symbol_info()` | 已支持 | 返回价格、市值、估值、资金等基础字段。 |
| P1 | 涨跌停价 | `price_limits()` | 已支持 | 优先使用行情源返回结果，缺失时按 A 股基础规则兜底计算。 |
| P1 | 短线指标 Helper | `shortline_indicators()` | 已支持 | 汇总行情快照、盘口封单、竞价比值和统计资源字段，便于短线策略筛选。 |
| P1 | 结构化 F10 | `f10_sections()` / `f10_profile()` / `f10_topics()` / `f10_financials()` | 已支持 | 在保留原 F10 文本内容的基础上，统一返回带栏目与来源信息的 DataFrame。 |
| P1 | 交易日历 | `TradingCalendar` | 已支持 | 支持交易日列表、交易日判断、前一/后一交易日查询。 |
| P1 | JSON / CSV 序列化 | `mootdx.serialization` | 已支持 | DataFrame 可稳定转换为 records、JSON、CSV，适合脚本和 API 调用。 |

### P2 数据补全能力

| 优先级 | 能力 | 状态 |
| --- | --- | --- |
| P2 | 近期历史分时、分时副图、小走势图 | 已支持 |
| P2 | GBBQ 股本变迁、指定日期股本、换手率辅助计算 | 已支持 |
| P2 | 批量财务基础信息 | 已支持 |
| P2 | 公告检索 `mootdx.cninfo` | 已支持 |
| P2 | 技术指标 `mootdx.indicators`，MACD/KDJ/RSI/BOLL/MA/EMA/ATR/DMI/WR/CCI/OBV/VR | 已支持 |
| P2 | 离线数据写入 / 追加到本地通达信 `vipdoc` | 已支持 |

### 后续路线图

| 优先级 | 能力 | 状态 |
| --- | --- | --- |
| P3 | 结构化模型 + JSON 序列化 | 规划中 |
| P3 | CLI JSON / CSV / Table 输出增强 | 规划中 |
| P3 | MCP 工具服务 | 规划中 |
| P3 | 可选 Web API | 规划中 |

后续计划
--------

-   继续梳理和补齐原项目中失效或不稳定的行情接口。
-   根据使用反馈扩展更多批量查询、分页查询和数据清洗能力。
-   保持兼容优先，尽量不破坏原 `mootdx` 用户已有代码。
-   欢迎通过 Issue 提交需求、错误样例、主站连接问题和协议差异。

运行环境
--------

-   操作系统: Windows / MacOS / Linux 都可以运行。
-   Python: 3.8 - 3.14。

安装方法
--------

> 当前代码仓库名为 `mootdxplus`，导入路径仍兼容 `mootdx`。

### 从 GitHub 安装

```shell
pip install -U "git+https://github.com/BiomancerGame/mootdxPlus.git"
```

这个命令会直接安装本项目以及项目声明的依赖，不需要再单独安装原 `mootdx`。

### 本地开发安装

```shell
git clone git@github.com:BiomancerGame/mootdxPlus.git
cd mootdxPlus
pip install -e .
```

### 升级安装

```shell
pip install -U "git+https://github.com/BiomancerGame/mootdxPlus.git"
```

使用说明
--------

> 以下只列举一些常用例子。原 `mootdx` 用法大部分保持兼容，新增能力会优先在本 README 和 Issue 中说明。

### 通达信离线数据读取

```python
from mootdx.reader import Reader

# market 参数 std 为标准市场(就是股票), ext 为扩展市场(期货、黄金等)
# tdxdir 是通达信的数据目录, 根据自己的情况修改
reader = Reader.factory(market='std', tdxdir='C:/new_tdx')

# 读取日线数据
reader.daily(symbol='600036')

# 读取分钟数据
reader.minute(symbol='600036')

# 读取时间线数据
reader.fzline(symbol='600036')
```

### 通达信线上行情读取

```python
from mootdx.quotes import Quotes

# 标准市场
client = Quotes.factory(market='std', multithread=True, heartbeat=True)

# K 线数据
client.bars(symbol='600036', frequency=9, offset=10)

# 指数
client.index(symbol='000001', frequency=9)

# 分钟
client.minute(symbol='000001')

# 全量 K 线分页
client.bars_all(symbol='600036', frequency=9)

# 历史分笔全日分页
client.transactions_all(symbol='000001', date='20170209')

# 批量行情自动拆批
client.quotes_batch(['000001', '600036'])

# 五档盘口
client.quote_depth(['000001', '600036'])

# 集合竞价 / 09:25 快照
client.auction('000001')

# 资金流向
client.capital_flow('000001')
client.fund_flow('000001', start='20260701', end='20260703')

# 板块能力
client.boards(type='HY')
client.board_members('BK0475')
client.belong_boards('000001')
client.board_summary('BK0475')
client.board_ranking(type='HY', sort_by='change', top=20)

# 市场统计 / 个股基础信息 / 涨跌停价
client.market_stat()
client.symbol_info('000001')
client.price_limits('000001')

# 短线指标 Helper
client.shortline_indicators(['000001', '600036'])

# P2 数据补全
client.minutes_recent('000001', days=5)
client.minute_extra('000001')
client.mini_chart('000001')
client.gbbq('000001', filepath='C:/new_tdx/T0002/hq_cache/gbbq')
client.shares_at('000001', '2024-01-01', filepath='C:/new_tdx/T0002/hq_cache/gbbq')
client.turnover('000001', date='2024-01-01', volume=1000000, filepath='C:/new_tdx/T0002/hq_cache/gbbq')
client.finance_batch(['000001', '600036'])
```

### 全量分页与批量行情的错误处理

`bars_all()`、`index_bars_all()` 和 `transactions_all()` 新增两个只能按名称传入的参数：

- `max_retries=None`：原客户端开启 `auto_retry` 时，明确断线或超时后最多额外重拉 2 轮；关闭时为 0。可指定非负整数，设为 `0` 即不重拉。
- `total_timeout=None`：默认 `max(60, 3 × timeout)` 秒，可指定正有限秒数。建连和各轮分页共用预算；同步调用可能延迟返回，过期的页面不会作为成功结果交付。

标准客户端每轮向同一服务器新建独立连接，失败轮全部丢弃，从第 0 条重读，不切换站点。正常空列表结束，非空短页保留；空页不保证服务器历史无遗漏。每页最多 800 条，`max_pages` 默认 K 线 200 页、分笔 100 页，设为 `None` 取消页数上限；触顶仍抛 `RuntimeError`。

`bars_all()` 和 `index_bars_all()` 按行检查每一页。每行须有非空的 `date` 或 `datetime`，同一轮使用一致的时间键（`date` 优先，同时提供时两者均须非空），并至少有一个非空行情值：`open`、`high`、`low`、`close`、`price`、`vol`、`volume` 或 `amount`。数值 0 有效。非空 DataFrame 的列名须唯一，时间须在列中，不能只在索引中。坏行会使整轮以 `reason='invalid_response'` 失败，不跳行、不重试。历史分笔不套用此校验。

三个全量接口只清理本轮独占的连接。若断开时 `shutdown()` 失败，会尝试关闭尚未释放的套接字，保留原始读取错误。

**兼容变化**：全量接口遇到 `None`、不可识别的响应、网络恢复耗尽或超预算会抛出 `mootdx.exceptions.PaginationError`，即使原客户端 `raise_exception=False` 也不会静默返回前几页。可查看 `operation`、`symbol`、`start`、`attempt`（从 1 开始）和 `reason`。解析和业务异常不触发重拉。单页接口不变。注入客户端或覆盖的 `transactions()` 沿用原入口，不自动另建连接；若自定义入口已把失败转为空表，就无法再区分失败与正常结束。

```python
bars = client.bars_all('600036', max_retries=1, total_timeout=90)
data, errors = client.quotes_batch(['000001', 'SH600036', 'bad'], on_error='collect')
```

`quotes_batch()` 每批最多 80 项。`on_error` 只能按名称传入：

| 策略 | 行为 |
|---|---|
| `legacy`（默认） | 返回原行情表，校验失败返回空表，空批跳过；对校验失败、无响应和可识别缺漏汇总告警。 |
| `raise` | 首个错误抛出 `mootdx.exceptions.QuoteBatchError`，从 `errors` 属性读取失败记录，不返回部分行情。 |
| `skip` | 返回成功行情表，汇总告警。 |
| `collect` | 返回两个 DataFrame：`(行情表, 错误表)`，空列表也保持该结构。 |

增强策略接受单个字符串或字符串列表，代码为六位 ASCII 数字，可带大小写不敏感的 `sh`/`sz` 前缀。按市场、代码和出现次数逐条匹配，成功行恢复输入顺序。重复请求少回一条就记录一个缺漏，不复制报价。仅 `skip`/`collect` 在明确为证券参数错误时二分隔离；网络异常、无响应、普通校验错误和协议异常不拆批。无法识别或多出的回包按该子批协议错误处理。

`raise` 不拆批定位。若能定位单项（包括缺漏），`QuoteBatchError.errors[0]` 保留输入位置，`batch_positions` 为 `None`。若多项请求整批失败且无法定位，`position`、`symbol`、`market`、`code` 均为 `None`，请读取异常的 `batch_positions`。例如 `(0, 1)` 表示这两项的请求失败，并不表示两只证券都无效；仅知道证券字段出错时，`kind` 为 `request`。

增强策略把底层抛出的 `zlib.error`（含 tdxpy 包装的异常）记为 `protocol`，不拆批、不额外重试。`raise` 立即停止，`skip` 和 `collect` 继续后续批次。若底层只返回 `None`，仍记为 `no_response`。

错误表列为 `position`（从 0 开始）、`symbol`、`market`、`code`、`kind`、`message`。`kind` 包括 `invalid_symbol`、`unsupported_market`、`missing`、`no_response`、`transport`、`protocol`、`request`。`missing` 表示未收到对应记录，不等同于代码无效。`quote_depth()` 和 `shortline_indicators()` 只接受前三种策略；需要错误表时请直接调用 `quotes_batch()`。

### 多证券全量普通 K 线

`bars_batch(symbols, frequency=9, page_size=800, max_pages=200, sort=True, *, max_workers=1, max_retries=None, total_timeout=None)` 读取不复权的普通证券 K 线。传单个六位数字字符串或列表，不加市场前缀。周期可用 0–11 或已有的周期名，例如 `day` 为 9、`days` 为 4；未知名称直接报错。

```python
items = client.bars_batch(['000001', '600036', '000001'], frequency='day', max_workers=2)
for item in items:
    if item['error'] is not None:
        print(item['position'], item['symbol'], item['error']['kind'])
    elif item['data'].empty:
        print(item['position'], item['symbol'], '正常空表')
    else:
        print(item['position'], item['symbol'], len(item['data']))
```

每个输入位置单独读取并按原顺序返回，包括重复代码。错误时 `data=None`，`error` 含 `kind`、`start`、`attempt`；未能定位到具体页的错误后两项为 `None`。错误不交付残页，其他位置继续。未知程序错误则等待在途任务清理后抛出，不返回部分列表。

默认串行；原生客户端可设 `max_workers=2` 至 `16`，只限制本次调用的在途任务与新增分页连接，不限制累计结果内存。每只证券内部仍顺序翻页；可恢复的断线仅让该位置同站从零重读。`total_timeout` 从该位置开始分页起算，跨重试共用，不含排队及格式化，不是整批硬截止。注入客户端或覆写读取入口时串行，批层不代替自定义入口重建连接。

自定义 `bars_all` 时，整批使用调用开始时绑定的入口；即使它绑定在另一实例上，也从那一实例读取。每个成功位置在下一次读取前保存一份独立的 DataFrame（包括空表），因此读取器可以复用同一张工作表。每项会多一次表复制；原生路径没有这项开销。复制不会递归克隆对象列中的可变 Python 对象。

自定义入口同时可能负责读页和格式化：直接抛出的 `UnicodeError`、`struct.error` 或 `zlib.error` 不再一律当作行情协议错误，而是原样抛出并停止后续位置。标准读页边界的协议错误，以及由 tdxpy 明确包装的已知协议错误，仍按位置隔离。

满页达到 `max_pages` 记为 `max_pages`；下一页起点超出协议上限 65535 则记为 `offset_limit`，不会将截断历史作为成功表。`max_pages=None` 只取消页数限制。成功表示行情服务器正常结束分页，不保证涵盖证券自上市以来的全部数据。

### 通达信财务数据读取

```python
from mootdx.affair import Affair

# 远程文件列表
files = Affair.files()

# 下载单个
Affair.fetch(downdir='tmp', filename='gpcw19960630.zip')

# 下载全部
Affair.parse(downdir='tmp')
```

### 巨潮公告检索

```python
from mootdx.cninfo import CninfoClient

client = CninfoClient()
announcements = client.get_announcements('000001', count=5)

# 下载单条公告 PDF
client.download_pdf(announcements.iloc[0], dest_dir='tmp')
```

### 技术指标

```python
from mootdx.indicators import MACD, KDJ, RSI, BOLL, compute_indicators

bars = client.bars_all(symbol='600036', frequency=9)

MACD(bars)
KDJ(bars)
RSI(bars)
BOLL(bars)

compute_indicators(bars, ['MACD', 'KDJ', 'RSI', 'BOLL'])
```

### 结构化 F10、交易日历与序列化

```python
from mootdx.cache import TTLCache
from mootdx.calendar import TradingCalendar
from mootdx.serialization import to_json, to_records

# F10 原始栏目仍可通过 F10/F10C 使用；以下接口返回结构化 DataFrame
cache = TTLCache(default_ttl=300)
client.f10_profile('000001', cache=cache)
client.f10_topics('000001', cache=cache)
client.f10_financials('000001', cache=cache)

# 交易日历可复用现有交易日数据源，也可注入自定义 DataFrame
calendar = TradingCalendar(cache=TTLCache(default_ttl=86400))
calendar.is_trading_day('2024-01-02')
calendar.previous_trading_day('2024-01-04')

# JSON/records 输出适合 HTTP API、MCP 或自动化脚本
to_records(bars)
to_json(bars)
```

### 命令行 JSON / CSV 输出

```shell
mootdx quotes --symbol 600036 --format json
mootdx reader --symbol 600036 --action daily --format csv
```

### 通达信离线数据写入

```python
from mootdx.offline import append_daily, append_minute, write_daily, write_minute

# 写入或追加 vipdoc 日线
write_daily('C:/new_tdx/vipdoc/sh/lday/sh600036.day', bars, append=True)
append_daily('C:/new_tdx/vipdoc/sh/lday/sh600036.day', bars)

# 写入或追加 1 分钟 / 5 分钟线
write_minute('C:/new_tdx/vipdoc/sh/minline/sh600036.lc1', minute_df, kind='lc1', append=True)
append_minute('C:/new_tdx/vipdoc/sh/fzline/sh600036.lc5', five_minute_df, kind='lc5')
```

更新日志
--------

### 2026-12-27（未发布）

- 修复 `bars_batch()` 自定义入口读错绑定实例、复用结果表导致不同位置串值，以及把后处理解码异常误记为协议错误的问题。
- 新增 `StdQuotes.bars_batch()`：按输入位置读取多证券全量普通 K 线，可显式开启有界并发，仅对故障证券重拉。
- 修复全量 K 线混入异常行、按列名展开 DataFrame 的问题；独占连接在断开失败时尝试补关套接字。
- 修复批量快照将整批错误误报给首项的问题；增强策略按协议异常处理解压失败。
- 全量股票 K 线、指数 K 线和历史分笔区分正常空页与读取失败，支持同站整轮重拉及总超时。
- 批量快照增加可选的失败隔离、缺漏诊断与错误表，默认继续返回 DataFrame。
- 结构化 F10 冷读在原生目录元数据完整时只取一次目录，再按所选栏目逐条读正文；保留旧客户端回退和 TTL 缓存。

### 2026-12-15

- 修复 `market_stat()` 中上涨、下跌、平盘、总数及涨跌停家数被放大 10 倍的问题，家数直接使用行情字段的真实值。
- 改进 `shortline_indicators()` 对重复统计数据的处理：完全相同的记录自动去重，同一代码的冲突字段置为缺失并输出告警，非冲突字段与其他证券保持可用。
- 增加市场统计比例与短线统计重复记录的回归测试。

### 2026-07-25

- 新增结构化 F10、交易日历、TTL 缓存、JSON/records 序列化及命令行 JSON/CSV 输出。
- 新增 `shortline_indicators()` 短线指标 Helper，并补充离线数据写入说明。

### 2026-07-06

- 新增 P2 数据补全能力：近期历史分时、分时副图、小走势图、GBBQ 股本变迁与换手率辅助计算、批量财务、巨潮公告检索、技术指标及通达信离线数据写入。

参与贡献
--------

欢迎大家一起把 mootdxplus 维护得更好。你可以：

-   提交无法连接、返回空数据、字段异常等可复现问题。
-   提供不同券商、地区、网络环境下的 TDX 主站可用性反馈。
-   补充测试样例、文档和使用示例。
-   针对新接口能力提交 PR。

交流方式
--------

-   QQ: 1431620471
-   QQ 群: 1022479289

![QQ群 1022479289](docs/img/qq-group.png)
