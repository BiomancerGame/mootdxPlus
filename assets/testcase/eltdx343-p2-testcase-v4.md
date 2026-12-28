# P2A 冻结用例 v4：T24 惰性入口的两批对照

PLAN 冻结，未执行。承接 [T21–T23](eltdx343-p2-testcase-v3.md)；依据 [v4 入口契约](../api/eltdx343-p2-api-v4.md)。复用 injected/row，不访问真实行情。

- 夹具：工厂每次创建新的 StdQuotes 子类、实例及 getter 计数器；getter 首次访问时将本子类的 bars_all 改为 StdQuotes 原始函数并返回 super().bars_all。两个合法代码 000001、600036 在 start=0 各给一行满页；page_size=max_pages=1，max_workers=4。不得先在待测批量实例上读取 bars_all，否则会提前消耗首次求值。
- 直接调用对照：新实例只取得一次入口，再按原顺序用该入口逐项调用。观察首项的满页 RuntimeError 类型及消息、getter 次数 1、请求轨迹仅 000001/start=0/count=1。
- 第一批：另一个全新实例，传入两个代码；与直接对照的异常类型、消息一致，不返回列表；断言 getter 一次、请求轨迹只有首项（第二项零请求）。必须在 v3 实现先复现失败；不能把前置设置失败当作红灯。
- 第二批：在同一批量实例上再次传入两代码，单独记录新增请求；getter 累计仍为 1，两个位置均返回既有 max_pages（start=1、attempt=1，data=None），每个代码各发送一次 start=0 的请求。此项验证声明更新仅在下批生效。
- 新用例命名含 revision_v4。保留 T17–T23、原生并发及子类串行回归，不重复定义测试矩阵。完整非在线套件无新失败或意外跳过；报告实际计数和退出码，不预填 v4 结果。
