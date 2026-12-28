import math
from datetime import datetime
from datetime import timedelta
from inspect import getattr_static
from types import MethodType

import pandas
import pandas as pd
from tdxpy.exceptions import ValidationException
from tdxpy.exhq import TdxExHq_API
from tdxpy.hq import TdxHq_API
from tenacity import retry
from tenacity import retry_if_exception_type
from tenacity import retry_if_result
from tenacity import stop_after_attempt
from tenacity import wait_random
from tqdm import tqdm

from mootdx import config
from mootdx._bars_batch import read_override, read_request, run_bars_batch
from mootdx._pagination import read_pages
from mootdx._quote_batch import checked_quotes, legacy_quotes, validate_policy
from mootdx.consts import MARKET_SH
from mootdx.consts import MARKET_SZ
from mootdx.consts import return_last_value
from mootdx.enhanced import EnhancedQuotesAdapter
from mootdx.exceptions import MootdxValidationException
from mootdx.logger import logger
from mootdx.server import check_server
from mootdx.utils import get_frequency
from mootdx.utils import get_stock_market
from mootdx.utils import get_stock_markets
from mootdx.utils import to_data


class Quotes(object):
    @staticmethod
    def factory(market='std', **kwargs):
        """
        股票市场 工厂方法

        :param market:  std 股票市场, ext 扩展市场， 默认股票市场
        :param kwargs:  可变参数
        :return: object
        """

        logger.debug(kwargs)

        if market == 'ext':
            return ExtQuotes(**kwargs)

        return StdQuotes(**kwargs)


def valid_server(server):
    import ipaddress

    if isinstance(server, tuple) or isinstance(server, list):
        try:
            address, port = server
            ipaddress.ip_address(address)
            return address, int(port)
        except Exception:
            raise ValueError('Server 格式错误. 例如: server = ("127.0.0.1", 2272)')

    return None


class BaseQuotes(object):
    client = None
    bestip = None
    server = None

    verbose = False
    timeout = 15

    def __init__(self, server=None, bestip: bool = False, timeout: int = None, **kwargs) -> None:
        logger.debug('config.setup()')
        config.setup()

        logger.debug(f'server => {server}')
        self.server = valid_server(server)

        logger.debug(f'bestip => {bestip}')
        if bestip:
            check_server(sync=True)
            config.setup()

        self.timeout = timeout or 15
        logger.debug(f'timeout => {self.timeout}')

        self.verbose = kwargs.get('verbose', False)
        logger.debug(f'verbose => {self.verbose}')

    def __del__(self):
        logger.debug('call __del__')
        self.close()

    def reconnect(self):
        if self.closed:
            logger.debug('服务器连接已断开，正进行重新连接...')
            self.client.connect(*self.bestip)

    def close(self):
        logger.debug('close')
        hasattr(self.client, 'close') and self.client.close()

    @property
    def closed(self) -> bool:
        if not hasattr(self.client.client, '_closed') or getattr(self.client.client, '_closed'):
            return True

        return False

    def pool(self):
        ...


instance: BaseQuotes


def check_empty(value):
    """
    重试判断函数

    :param value: 要判断的值
    :return:
    """
    _empty = value.all().empty if isinstance(value, pd.DataFrame) else not value

    # 判断状态空，则重连接
    if instance and _empty:
        logger.warning('返回数据空, 重新连接服务器...')
        # instance.client.connect(*instance.server)

    return _empty


class StdQuotes(BaseQuotes):
    """
    股票市场实时行情"""

    def __init__(self, server=None, bestip=False, timeout=15, heartbeat=False, auto_retry=True, raise_exception=False,
                 **kwargs):
        """构造函数

        :param bestip:  最佳 IP
        :param timeout: 超时时间
        :param kwargs:  可变参数
        """

        super().__init__(bestip=bestip, timeout=timeout, server=server, **kwargs)
        self.server and config.set('BESTIP', {'HQ': self.server})

        try:
            config.get('SERVER').get('HQ')[0]
        except ValueError as ex:
            logger.warning(ex)
        finally:
            default = config.get('SERVER').get('HQ')[0][1:]
            self.server = config.get('BESTIP').get('HQ', default)

        logger.debug(f'server: {self.server}')
        ip, port = self.server

        self.client = TdxHq_API(heartbeat=heartbeat, auto_retry=auto_retry, raise_exception=raise_exception)
        self._native_client = self.client
        self.client.connect(ip, int(port), time_out=timeout)
        self.enhanced = EnhancedQuotesAdapter(base_client=self.client, timeout=timeout)

        global instance
        instance = self

    @staticmethod
    def _page_client():
        return TdxHq_API(heartbeat=False, auto_retry=False, raise_exception=True)

    def _read_pages(self, operation, symbol, fetch, page_size, max_pages, max_retries, total_timeout,
                    custom=False):
        native = not custom and self.client is getattr(self, '_native_client', None) and self.client is not None
        return read_pages(
            operation, symbol, fetch, client=self.client, page_size=page_size, max_pages=max_pages,
            max_retries=max_retries, total_timeout=total_timeout, timeout=self.timeout, server=self.server,
            factory=self._page_client if native else None,
        )

    def traffic(self):
        return self.client.get_traffic_stats()

    @staticmethod
    def _page_size(value, maximum=800):
        value = int(value)
        if value <= 0:
            raise ValueError('page_size must be positive')
        return min(value, maximum)

    def quotes(self, symbol=None, **kwargs):
        """
        获取实时日行情数据

        :param symbol: 股票代码
        :return: pd.dataFrame or None
        """

        if not symbol:
            return to_data(None)

        if type(symbol) is str:
            symbol = [symbol]

        try:
            symbol = get_stock_markets(symbol)
            result = self.client.get_security_quotes(symbol)
        except ValidationException:
            return to_data(None)

        return to_data(result, symbol=symbol, client=self, **kwargs)

    def quotes_batch(self, symbol=None, batch_size=80, *, on_error='legacy', **kwargs):
        """
        批量获取实时行情，自动按批拆分。

        :param symbol: 股票代码或股票代码列表
        :param batch_size: 每批数量，最大 80
        :param on_error: legacy、raise、skip 或 collect
        :return: collect 返回 (行情表, 错误表)，其他策略返回行情表
        """

        validate_policy(on_error)
        if on_error != 'legacy':
            if symbol is None:
                symbol = []
            elif isinstance(symbol, str):
                symbol = [symbol]
            elif not isinstance(symbol, list):
                raise ValueError('symbol must be a string or list')
            size = self._page_size(batch_size, maximum=80)
            rows, errors = checked_quotes(self.client, symbol, size, on_error)
            data = to_data(rows, symbol=symbol, client=self, **kwargs)
            return (data, errors) if on_error == 'collect' else data

        if not symbol:
            return to_data(None)

        if type(symbol) is str:
            symbol = [symbol]

        batch_size = self._page_size(batch_size, maximum=80)
        results = legacy_quotes(self.client, symbol, batch_size)
        return to_data(results, symbol=symbol, client=self, **kwargs)

    def quote_depth(self, symbol=None, batch_size=80, **kwargs):
        """
        查询五档盘口。

        :param symbol: 股票代码或股票代码列表
        :param batch_size: 每批数量，最大 80
        :return: pd.DataFrame
        """

        validate_policy(kwargs.get('on_error', 'legacy'), derived=True)
        data = self.quotes_batch(symbol=symbol, batch_size=batch_size, **kwargs)

        if data.empty:
            return data

        columns = [
            'market',
            'code',
            'price',
            'last_close',
            'open',
            'high',
            'low',
            'vol',
            'amount',
        ]

        for index in range(1, 6):
            columns += [f'bid{index}', f'ask{index}', f'bid_vol{index}', f'ask_vol{index}']

        return data[[column for column in columns if column in data.columns]]

    def shortline_indicators(self, symbols, stats=None, batch_size=80, **kwargs):
        """Calculate short-line trading helper indicators."""

        from mootdx.shortline import shortline_indicators

        return shortline_indicators(self, symbols=symbols, stats=stats, batch_size=batch_size, **kwargs)

    def _enhanced_adapter(self):
        adapter = getattr(self, 'enhanced', None)
        if adapter is None:
            adapter = EnhancedQuotesAdapter(
                base_client=getattr(self, 'client', None),
                timeout=getattr(self, 'timeout', 15),
            )
            self.enhanced = adapter
        return adapter

    def auction(self, symbol, **kwargs):
        """Get opening auction / 09:25 snapshot data."""

        return self._enhanced_adapter().auction(symbol=symbol, **kwargs)

    def capital_flow(self, symbol, **kwargs):
        """Get latest capital flow for a symbol."""

        return self._enhanced_adapter().capital_flow(symbol=symbol, **kwargs)

    def fund_flow(self, symbol, start=None, end=None, **kwargs):
        """Get historical fund flow for a symbol."""

        return self._enhanced_adapter().fund_flow(symbol=symbol, start=start, end=end, **kwargs)

    def boards(self, type='HY', **kwargs):  # noqa: A002
        """Get board list. type supports HY and GN."""

        return self._enhanced_adapter().boards(type=type, **kwargs)

    def board_members(self, code, **kwargs):
        """Get board member quotes."""

        return self._enhanced_adapter().board_members(code=code, **kwargs)

    def belong_boards(self, symbol, **kwargs):
        """Get boards that a symbol belongs to."""

        return self._enhanced_adapter().belong_boards(symbol=symbol, **kwargs)

    def board_summary(self, code, members=False, **kwargs):
        """Get board aggregate summary."""

        return self._enhanced_adapter().board_summary(code=code, members=members, **kwargs)

    def board_ranking(self, type='HY', sort_by='change', top=None, **kwargs):  # noqa: A002
        """Get board ranking."""

        return self._enhanced_adapter().board_ranking(type=type, sort_by=sort_by, top=top, **kwargs)

    def market_stat(self, **kwargs):
        """Get A-share market breadth statistics."""

        adapter = getattr(self, 'enhanced', None)
        if adapter is not None and hasattr(adapter, 'market_stat'):
            return adapter.market_stat(**kwargs)

        try:
            result = self.client.get_security_quotes(
                [[MARKET_SH, '880005'], [MARKET_SH, '880001'], [MARKET_SH, '880006']]
            )
        except ValidationException:
            return to_data(None)

        data = to_data(result, client=self, **kwargs)
        if data.empty:
            return data

        def _value(row, column, default=0):
            try:
                value = row.get(column, default)
            except AttributeError:
                value = default
            if pd.isna(value):
                return default
            return value

        stat = data.iloc[0]
        market_cap = data.iloc[1] if len(data) > 1 else {}
        limits = data.iloc[2] if len(data) > 2 else {}
        up_count = round(float(_value(stat, 'price')))
        down_count = round(float(_value(stat, 'open')))
        neutral_count = round(float(_value(stat, 'low')))
        total_count = round(float(_value(stat, 'high')))

        result = {
            'up_count': up_count,
            'down_count': down_count,
            'neutral_count': neutral_count,
            'suspended_count': max(0, total_count - up_count - down_count - neutral_count),
            'total_count': total_count,
            'total_amount': _value(stat, 'amount'),
            'total_volume': _value(stat, 'vol', _value(stat, 'volume')),
            'total_market_cap': float(_value(market_cap, 'price')) * 1e10 if len(data) > 1 else 0.0,
            'limit_up_count': round(float(_value(limits, 'price'))) if len(data) > 2 else 0,
            'limit_down_count': round(float(_value(limits, 'open'))) if len(data) > 2 else 0,
        }
        return to_data(result)

    def symbol_info(self, symbol, **kwargs):
        """Get symbol base quote information."""

        return self._enhanced_adapter().symbol_info(symbol=symbol, **kwargs)

    def price_limits(self, symbol, date=None, **kwargs):
        """Get or compute A-share limit-up and limit-down prices."""

        return self._enhanced_adapter().price_limits(symbol=symbol, date=date, **kwargs)

    def bars(self, symbol='000001', frequency=9, start=0, offset=800, **kwargs):
        """
        获取实时日K线数据

        :param symbol: 股票代码
        :param frequency: 数据频次
        :param start: 开始位置
        :param offset: 每次获取条数
        :return: pd.dataFrame or None
        """
        frequency = get_frequency(frequency)
        market = get_stock_market(symbol)

        offset = (offset, 800)[offset > 800]
        result = self.client.get_security_bars(int(frequency), int(market), str(symbol), int(start), int(offset))

        return to_data(result, symbol=symbol, client=self, **kwargs)

    def bars_all(self, symbol='000001', frequency=9, page_size=800, max_pages=200, sort=True, *,
                 max_retries=None, total_timeout=None, **kwargs):
        """
        分页获取全量 K 线数据。

        :param symbol: 股票代码
        :param frequency: K 线频率
        :param page_size: 每页数量，最大 800
        :param max_pages: 最大页数
        :param sort: 是否按时间升序排序
        :param max_retries: 网络故障时额外整轮读取次数；默认随 auto_retry 开关取 2 或 0
        :param total_timeout: 连接和所有分页共用的秒数预算
        :return: pd.DataFrame
        """

        return self._read_bars_all('bars_all', symbol, frequency, page_size, max_pages, sort,
                                   max_retries, total_timeout, kwargs)

    def _read_bars_all(self, operation, symbol, frequency, page_size, max_pages, sort,
                       max_retries, total_timeout, kwargs):
        page_size = self._page_size(page_size)
        frequency = get_frequency(frequency)
        market = get_stock_market(symbol)

        def fetch(conn, start):
            return conn.get_security_bars(int(frequency), int(market), str(symbol), start, page_size)

        if operation == 'bars_batch':
            pages = read_request(self._read_pages, operation, symbol, fetch, page_size, max_pages,
                                 max_retries, total_timeout)
        else:
            pages = self._read_pages(operation, symbol, fetch, page_size, max_pages, max_retries, total_timeout)
        results = [row for page in pages for row in page]
        data = to_data(results, symbol=symbol, client=self, **kwargs)

        if sort and not data.empty:
            return data.sort_index()

        return data

    def bars_batch(self, symbols, frequency=9, page_size=800, max_pages=200, sort=True, *,
                   max_workers=1, max_retries=None, total_timeout=None):
        """Fetch complete unadjusted bars, returning one data/error record per input position."""
        # A getter can replace its own declaration while binding the reader for this batch.
        standard_decl = ('bars_all' not in vars(self)
                         and getattr_static(type(self), 'bars_all', None) is _STANDARD_BARS_ALL)
        bound_reader = self.bars_all
        custom = (not standard_decl or type(bound_reader) is not MethodType or bound_reader.__self__ is not self
                  or bound_reader.__func__ is not _STANDARD_BARS_ALL)
        parallel = (type(self) is StdQuotes and not custom and self.client is not None
                    and self.client is getattr(self, '_native_client', None)
                    and all(name not in vars(self) and getattr(StdQuotes, name) is original
                            for name, original in _STANDARD_READ_HOOKS.items()))

        def read(**options):
            if custom:
                return read_override(bound_reader, **options)
            if self.client is None:
                raise RuntimeError('bars_batch requires a client')
            return self._read_bars_all('bars_batch', kwargs={}, **options)

        return run_bars_batch(self, symbols, read, parallel, frequency, page_size, max_pages, sort,
                              max_workers, max_retries, total_timeout)

    def stock_count(self, market=MARKET_SH):
        """
        获取市场股票数量

        :param market: 股票市场代码 sh 上海， sz 深圳
        :return: pd.dataFrame or None
        """
        if market not in [0, 1, 2]:
            raise MootdxValidationException('市场代码错误')

        result = self.client.get_security_count(market=market)

        return result

    def stocks(self, market=MARKET_SH):
        """
        获取股票列表

        :param market: 股票市场
        :return:
        """

        if market not in [0, 1]:
            raise MootdxValidationException('市场代码错误, 目前只支持沪深市场')

        counts = self.stock_count(market=market)
        stocks = None

        if counts > 0:
            for start in tqdm(range(0, counts, 1000), ascii=True):
                result = self.client.get_security_list(market=market, start=start)
                stocks = pandas.concat([stocks, to_data(result)], ignore_index=True) if start > 1 else to_data(result)

        return stocks

    def stock_all(self):
        stocks = None

        for m in [0, 1]:
            stocks = pandas.concat([stocks, self.stocks(m)], ignore_index=True)

        return stocks

    def index_bars(self, symbol='000001', frequency=9, start=0, offset=800, **kwargs):
        """
        获取指数k线

        :param symbol: 股票代码
        :param frequency: 数据频次
        :param start: 开始位置
        :param offset: 获取数量
        :return:
        """

        frequency = get_frequency(frequency)
        offset = (offset, 800)[offset > 800]

        market = (MARKET_SZ, MARKET_SH)[symbol[:2] in ['00', '88', '99']]
        result = self.client.get_index_bars(int(frequency), int(market), str(symbol), int(start), int(offset))

        return to_data(result, symbol=symbol, client=self, **kwargs)

    def index_bars_all(self, symbol='000001', frequency=9, page_size=800, max_pages=200, sort=True, *,
                       max_retries=None, total_timeout=None, **kwargs):
        """
        分页获取指数全量 K 线数据。

        :param symbol: 指数代码
        :param frequency: K 线频率
        :param page_size: 每页数量，最大 800
        :param max_pages: 最大页数
        :param sort: 是否按时间升序排序
        :param max_retries: 网络故障时额外整轮读取次数；默认随 auto_retry 开关取 2 或 0
        :param total_timeout: 连接和所有分页共用的秒数预算
        :return: pd.DataFrame
        """

        page_size = self._page_size(page_size)
        frequency = get_frequency(frequency)
        market = (MARKET_SZ, MARKET_SH)[symbol[:2] in ['00', '88', '99']]

        def fetch(conn, start):
            return conn.get_index_bars(int(frequency), int(market), str(symbol), start, page_size)

        pages = self._read_pages('index_bars_all', symbol, fetch, page_size, max_pages, max_retries, total_timeout)
        results = [row for page in pages for row in page]
        data = to_data(results, symbol=symbol, client=self, **kwargs)

        if sort and not data.empty:
            return data.sort_index()

        return data

    def minute(self, symbol=None, **kwargs):
        """
        获取实时分时数据

        :param symbol: 股票代码
        :return: pd.DataFrame
        """

        today = datetime.now().strftime('%Y%m%d')
        return self.minutes(symbol=symbol, date=today, **kwargs)

    def minutes(self, symbol=None, date='20191023', **kwargs):
        """
        分时历史数据

        :param symbol:  股票代码
        :param date:    查询日期
        :return: pd.dataFrame or None
        """

        market = get_stock_market(symbol)

        if market not in [0, 1]:
            raise MootdxValidationException('市场代码错误, 目前只支持沪深市场')

        result = self.client.get_history_minute_time_data(market=market, code=symbol, date=date)

        return to_data(result, symbol=symbol, client=self, **kwargs)

    def minutes_recent(self, symbol, days=5, **kwargs):
        """Get recent multi-day minute time data."""

        adapter = getattr(self, 'enhanced', None)
        if adapter is not None and hasattr(adapter, 'minutes_recent'):
            try:
                data = adapter.minutes_recent(symbol=symbol, days=days, **kwargs)
            except Exception as exc:
                logger.debug('enhanced minutes_recent failed: %s', exc)
            else:
                if isinstance(data, pd.DataFrame) and not data.empty:
                    return data

        days = int(days)
        if days <= 0:
            raise ValueError('days must be positive')

        options = dict(kwargs)
        end = pd.to_datetime(options.pop('end', datetime.now().date()))
        max_search_days = int(options.pop('max_search_days', days * 3 + 10))
        parts = []

        for offset in range(max_search_days):
            date = (end - timedelta(days=offset)).strftime('%Y%m%d')
            try:
                data = self.minutes(symbol=symbol, date=date, **options)
            except Exception as exc:
                logger.debug('minutes_recent fallback failed for %s %s: %s', symbol, date, exc)
                continue

            if data.empty:
                continue

            if 'date' not in data.columns:
                data = data.assign(date=date)
            if 'code' not in data.columns:
                data = data.assign(code=str(symbol))
            parts.append(data)

            if len(parts) >= days:
                break

        if not parts:
            return to_data(None)

        return pd.concat(reversed(parts)).sort_index()

    def minute_extra(self, symbol, date=None, **kwargs):
        """Get minute auxiliary chart data when available."""

        return self._enhanced_adapter().minute_extra(symbol=symbol, date=date, **kwargs)

    def mini_chart(self, symbol, date=None, **kwargs):
        """Get sampled mini chart data when available."""

        return self._enhanced_adapter().mini_chart(symbol=symbol, date=date, **kwargs)

    def transaction(self, symbol='', start=0, offset=800, **kwargs):
        """
        查询分笔成交

        :param symbol:  股票代码
        :param start:   起始位置
        :param offset:  结束位置
        :return: pd.dataFrame or None
        """

        market = get_stock_market(symbol)

        result = self.client.get_transaction_data(int(market), symbol, start, offset)

        return to_data(result, symbol=symbol, client=self, **kwargs)

    def transactions(self, symbol='', start=0, offset=800, date='20170209', **kwargs):
        """
        查询历史分笔成交

        :param symbol:  股票代码
        :param start:   起始位置
        :param offset:  获取数量
        :param date:    查询日期
        :return: pd.dataFrame or None
        """

        result = self._transaction_page(self.client, symbol, start, offset, date)
        return self._transaction_data(result, symbol, start, date, **kwargs)

    @staticmethod
    def _transaction_page(conn, symbol, start, offset, date):
        market = get_stock_market(symbol, string=False)

        if market not in [0, 1]:
            raise MootdxValidationException('市场代码错误, 目前只支持沪深市场')

        return conn.get_history_transaction_data(
            market=market, code=symbol, start=start, count=offset, date=int(date)
        )

    def _transaction_data(self, result, symbol, start, date, **kwargs):
        data = to_data(result, symbol=symbol, client=self, **kwargs)

        if data.empty:
            return data

        date = str(date)
        data = data.assign(
            date=date,
            datetime=pd.to_datetime(date + ' ' + data['time']),
            code=str(symbol),
            order=range(start, start + len(data.index)),
        )
        return data.set_index('datetime', drop=False, inplace=False)

    def transactions_all(self, symbol='', date='20170209', page_size=800, max_pages=100, sort=True, *,
                         max_retries=None, total_timeout=None, **kwargs):
        """
        分页获取指定日期全日历史分笔成交。

        :param symbol: 股票代码
        :param date: 查询日期
        :param page_size: 每页数量，最大 800
        :param max_pages: 最大页数
        :param sort: 是否按时间升序排序
        :param max_retries: 网络故障时额外整轮读取次数；默认随 auto_retry 开关取 2 或 0
        :param total_timeout: 连接和所有分页共用的秒数预算
        :return: pd.DataFrame
        """

        page_size = self._page_size(page_size)
        custom = getattr(self.transactions, '__func__', None) is not StdQuotes.transactions

        def fetch(conn, start):
            if custom:
                return self.transactions(symbol=symbol, start=start, offset=page_size, date=date, **kwargs)
            return self._transaction_page(conn, symbol, start, page_size, date)

        pages = self._read_pages('transactions_all', symbol, fetch, page_size, max_pages, max_retries,
                                 total_timeout, custom=custom)
        results = pages if custom else [
            self._transaction_data(page, symbol, i * page_size, date, **kwargs) for i, page in enumerate(pages)
        ]
        if not results:
            return to_data(None)

        data = pd.concat(results)

        if sort and not data.empty:
            return data.sort_index()

        return data

    def F10C(self, symbol=''):  # noqa
        """
        查询公司信息目录

        :param symbol: 股票代码
        :return: pd.dataFrame or None
        """

        market = int(get_stock_market(symbol))

        if market not in [0, 1]:
            raise MootdxValidationException('市场代码错误, 目前只支持沪深市场')

        result = self.client.get_company_info_category(market, symbol)

        return result

    def F10(self, symbol='', name=''):  # noqa
        """
        读取公司信息详情

        :param name: 公司 F10 标题
        :param symbol: 股票代码
        :return: pd.dataFrame or None
        """

        result = {}
        market = int(get_stock_market(symbol, string=False))

        if market not in [0, 1]:
            raise MootdxValidationException('市场代码错误, 目前只支持沪深市场')

        category = self.client.get_company_info_category(market, symbol)

        if not category:
            return None

        if name:
            for x in category:
                if x['name'] == name:
                    return self.client.get_company_info_content(
                        market=market,
                        code=symbol,
                        filename=x['filename'],
                        start=x['start'],
                        length=x['length'],
                    )

        for x in category:
            result[x['name']] = self.client.get_company_info_content(
                market=market, code=symbol, filename=x['filename'], start=x['start'], length=x['length']
            )

        return result

    def _f10_content(self, symbol, row):
        # An overridden catalog or body may use a different data source.
        reader = getattr(self.client, 'get_company_info_content', None)
        if (getattr(self.F10, '__func__', None) is not StdQuotes.F10
                or getattr(self.F10C, '__func__', None) is not StdQuotes.F10C
                or not callable(reader) or not isinstance(row.filename, str) or not row.filename
                or pd.isna(row.start) or pd.isna(row.length)):
            return self.F10(symbol=symbol, name=row.section)
        return reader(market=int(get_stock_market(symbol)), code=symbol, filename=row.filename,
                      start=int(row.start), length=int(row.length))

    def f10_client(self, cache=None, ttl=300):
        """Return a structured wrapper around the legacy F10 endpoints."""
        from mootdx.f10 import F10Client

        return F10Client(self, cache=cache, ttl=ttl)

    def f10_sections(self, symbol='', names=None, cache=None, ttl=300):
        return self.f10_client(cache=cache, ttl=ttl).sections(symbol, names=names)

    def f10_profile(self, symbol='', cache=None, ttl=300):
        return self.f10_client(cache=cache, ttl=ttl).profile(symbol)

    def f10_topics(self, symbol='', cache=None, ttl=300):
        return self.f10_client(cache=cache, ttl=ttl).topics(symbol)

    def f10_financials(self, symbol='', cache=None, ttl=300):
        return self.f10_client(cache=cache, ttl=ttl).financials(symbol)

    def xdxr(self, symbol='', **kwargs):
        """
        读取除权除息信息

        :param symbol: 股票代码
        :return: pd.dataFrame or None
        """

        market = get_stock_market(symbol)
        result = self.client.get_xdxr_info(int(market), symbol)

        return to_data(result, symbol=symbol, client=self, **kwargs)

    def finance(self, symbol='000001', **kwargs):
        """
        读取财务信息

        :param symbol: 股票代码
        :return:
        """

        market = get_stock_market(symbol)
        result = self.client.get_finance_info(market=market, code=symbol)

        return to_data(result, symbol=symbol, client=self, **kwargs)

    def gbbq(self, symbol=None, filepath=None, **kwargs):
        """Read GBBQ share-capital change records."""

        return self._enhanced_adapter().gbbq(symbol=symbol, filepath=filepath, **kwargs)

    def shares_at(self, symbol, date, **kwargs):
        """Estimate share capital at a date from GBBQ records."""

        return self._enhanced_adapter().shares_at(symbol=symbol, date=date, **kwargs)

    def turnover(self, symbol, date=None, volume=None, **kwargs):
        """Calculate turnover rate from volume and float shares."""

        return self._enhanced_adapter().turnover(symbol=symbol, date=date, volume=volume, **kwargs)

    def finance_batch(self, symbols, batch_size=80, **kwargs):
        """Batch query basic finance snapshots."""

        if not symbols:
            return to_data(None)

        if type(symbols) is str:
            symbols = [symbols]

        batch_size = self._page_size(batch_size, maximum=80)
        parts = []

        for start in range(0, len(symbols), batch_size):
            batch = symbols[start:start + batch_size]
            for symbol in batch:
                try:
                    data = self.finance(symbol=symbol, **kwargs)
                except ValidationException:
                    data = to_data(None)
                if data.empty:
                    continue
                if 'code' not in data.columns:
                    data = data.assign(code=str(symbol))
                parts.append(data)

        if not parts:
            return to_data(None)

        return pd.concat(parts, ignore_index=True)

    def k(self, symbol='', begin=None, end=None, **kwargs):
        """
        读取k线信息

        :param symbol:  股票代码
        :param begin:   开始日期
        :param end:     截止日期
        :return: pd.dataFrame or None
        """

        result = self.get_k_data(symbol, begin, end)
        return to_data(result, symbol=symbol, **kwargs)

    def ohlc(self, **kwargs):
        return self.k(**kwargs)

    def get_k_data(self, code, start_date, end_date):
        # 开始时间离现在有几天
        first = (pd.to_datetime(end_date) - pd.to_datetime(datetime.now().date())).days
        first = (abs(first), 0)[first >= 0]

        # 结束时间离现在有几天
        last = (pd.to_datetime(start_date) - pd.to_datetime(datetime.now().date())).days
        last = (abs(last), 0)[last >= 0]

        # 去除节假日
        first -= int(first / 2.8)  # 非交易日大概是全年的1/3
        last -= int(last / 3.5)  # 非交易日大概是全年的1/3

        temp = []
        market = get_stock_market(code)

        for i in range(math.ceil((last - first) / 800)):
            data = self.client.get_security_bars(9, market, code, (first + i * 800), 800)
            temp.append(self.client.to_df(data))

        data = pd.concat(temp)
        data = data.assign(date=data['datetime'].apply(lambda x: str(x)[0:10])).assign(code=str(code))
        data = data.set_index('date', drop=False, inplace=False)
        data = data.drop(['year', 'month', 'day', 'hour', 'minute', 'datetime'], axis=1)
        data = data.loc[(data.date >= start_date) & (data.date < end_date)]
        data = data.sort_index()

        return data

    def index(self, symbol='000001', frequency=9, start=0, offset=800, **kwargs):
        """
        获取指数k线

        K线种类:
        - 0 5分钟K线
        - 1 15分钟K线
        - 2 30分钟K线
        - 3 1小时K线
        - 4 日K线
        - 5 周K线
        - 6 月K线
        - 7 1分钟
        - 8 1分钟K线
        - 9 日K线
        - 10 季K线
        - 11 年K线

        :param symbol:      股票代码
        :param frequency:   数据频次
        :param market:      证券市场
        :param start:       开始位置
        :param offset:      每次获取条数
        :return: pd.dataFrame or None
        """
        frequency = get_frequency(frequency)

        offset = (offset, 800)[offset > 800]
        market = (MARKET_SZ, MARKET_SH)[symbol[:2] in ['00', '88', '99']]
        result = self.client.get_index_bars(int(frequency), int(market), str(symbol), int(start), int(offset))

        return to_data(result, symbol=symbol, client=self, **kwargs)

    def block(self, tofile='block.dat', **kwargs):
        """
        获取证券板块信息

        :param tofile: 保存文件
        :return: pd.dataFrame or None
        """

        result = self.client.get_and_parse_block_info(tofile)
        return to_data(result, **kwargs)


_STANDARD_BARS_ALL = StdQuotes.bars_all
_STANDARD_READ_HOOKS = {name: getattr(StdQuotes, name) for name in
                        ('_read_bars_all', '_read_pages', '_page_client', '_page_size')}


class ExtQuotes(BaseQuotes):
    """扩展市场实时行情"""

    # server = ("112.74.214.43", 7727)

    def __init__(self, server: list = None, bestip=False, timeout=15, **kwargs):
        """
        构造函数

        :param bestip:  最优服务器IP
        :param timeout: 超时时间
        :param kwargs:  可变参数
        """
        super().__init__(bestip=bestip, timeout=timeout, server=server, **kwargs)
        self.server and config.set('BESTIP', {'EX': self.server})

        logger.warning('目前扩展市场行情接口已经失效, 后期有望修复.')

        try:
            config.get('SERVER').get('EX')[0]
        except ValueError as ex:
            logger.warning(ex)
        finally:
            default = config.get('SERVER').get('EX')[0]
            self.server = config.get('BESTIP').get('EX', default)

        for x in ['verbose', 'server', 'quiet']:
            if x in kwargs.keys():
                del kwargs[x]

        try:
            self.client = TdxExHq_API(raise_exception=False, auto_retry=True, **kwargs)
            self.client.connect(*self.server)
        except Exception:  # noqa
            logger.error('服务器连接超时.')

        global instance
        instance = self

    @staticmethod
    def validate(market, symbol):
        """
        验证股票市场

        :param market: 股票市场
        :param symbol: 股票代码
        :return: tuple
        """

        if not market:
            if len(symbol.split('#')) > 1:
                market = symbol.split('#')[0]
                symbol = symbol.split('#')[1]

        if not market:
            raise ValueError('市场参数错误, 市场参数不能为空.')

        return int(market), symbol

    @retry(
        wait=wait_random(min=1, max=10),
        stop=stop_after_attempt(3),
        retry_error_callback=return_last_value,
        retry=(retry_if_exception_type() | retry_if_result(check_empty)),
    )
    def markets(self, **kwargs):
        """
        获取实时市场列表

        :return: pd.dataFrame or None
        """

        result = self.client.get_markets()
        return to_data(result, **kwargs)

    @retry(
        wait=wait_random(min=1, max=10),
        stop=stop_after_attempt(3),
        retry_error_callback=return_last_value,
        retry=(retry_if_exception_type() | retry_if_result(check_empty)),
    )
    def instrument(self, start=0, offset=800, **kwargs):
        """
        查询代码列表

        :param start:   开始位置
        :param offset:  获取数量
        :return:
        """

        result = self.client.get_instrument_info(start=start, count=offset)
        return to_data(result, **kwargs)

    @retry(
        wait=wait_random(min=1, max=10),
        stop=stop_after_attempt(3),
        retry_error_callback=return_last_value,
        retry=(retry_if_exception_type() | retry_if_result(check_empty)),
    )
    def instrument_count(self):
        """
        市场商品数量

        :return:
        """

        result = self.client.get_instrument_count()

        return result

    @retry(
        wait=wait_random(min=1, max=10),
        stop=stop_after_attempt(3),
        retry_error_callback=return_last_value,
        retry=(retry_if_exception_type() | retry_if_result(check_empty)),
    )
    def instruments(self, **kwargs):
        """
        查询所有代码列表

        :return:
        """

        result = []

        count = self.client.get_instrument_count()
        pages = math.ceil(count / 100)

        for page in tqdm(range(0, pages), ascii=True):
            result += self.client.get_instrument_info(page * 100, 100)

        return to_data(result, **kwargs)

    @retry(
        wait=wait_random(min=1, max=10),
        stop=stop_after_attempt(3),
        retry_error_callback=return_last_value,
        retry=(retry_if_exception_type() | retry_if_result(check_empty)),
    )
    def quote(self, market='', symbol='', **kwargs):
        """
        查询五档行情

        :param market: 市场ID
        :param symbol: 证券代码
        :return:
        """

        market, symbol = self.validate(market, symbol)
        result = self.client.get_instrument_quote(market, symbol)

        return to_data(result, symbol=symbol, client=self, **kwargs)

    @retry(
        wait=wait_random(min=1, max=10),
        stop=stop_after_attempt(3),
        retry_error_callback=return_last_value,
        retry=(retry_if_exception_type() | retry_if_result(check_empty)),
    )
    def minute(self, market='', symbol='', **kwargs):
        """
        查询分时行情

        :param market: 市场ID
        :param symbol: 证券代码
        :return:
        """

        market, symbol = self.validate(market, symbol)
        result = self.client.get_minute_time_data(market, symbol)

        return to_data(result, symbol=symbol, client=self, **kwargs)

    @retry(
        wait=wait_random(min=1, max=10),
        stop=stop_after_attempt(3),
        retry_error_callback=return_last_value,
        retry=(retry_if_exception_type() | retry_if_result(check_empty)),
    )
    def minutes(self, market=None, symbol='', date='', **kwargs):
        """
        查询历史分时行情

        :param market:  市场ID
        :param symbol:  证券代码
        :param date:    查询日期
        :return:
        """

        market, symbol = self.validate(market, symbol)
        result = self.client.get_history_minute_time_data(market, symbol, date)

        return to_data(result, symbol=symbol, client=self, **kwargs)

    @retry(
        wait=wait_random(min=1, max=10),
        stop=stop_after_attempt(3),
        retry_error_callback=return_last_value,
        retry=(retry_if_exception_type() | retry_if_result(check_empty)),
    )
    def bars(self, frequency='', market='', symbol='', start=0, offset=800, **kwargs):
        """
        查询k线数据

        :param frequency: 数据频次, K线周期
        :param market: 市场ID
        :param symbol: 证券代码
        :param start:  起始位置
        :param offset: 获取数量
        :return:
        """

        frequency = get_frequency(frequency)
        market, symbol = self.validate(market, symbol)
        result = self.client.get_instrument_bars(
            category=frequency, market=market, code=symbol, start=start, count=offset
        )

        return to_data(result, symbol=symbol, **kwargs)

    @retry(
        wait=wait_random(min=1, max=10),
        stop=stop_after_attempt(3),
        retry_error_callback=return_last_value,
        retry=(retry_if_exception_type() | retry_if_result(check_empty)),
    )
    def transaction(self, market=None, symbol='', start=0, offset=800, **kwargs):
        """
        查询分笔成交

        :param market: 市场ID
        :param symbol: 证券代码
        :param start:  开始位置
        :param offset: 获取数量
        :return:
        """

        market, symbol = self.validate(market, symbol)
        result = self.client.get_transaction_data(market=market, code=symbol, start=start, count=offset)

        return to_data(result, symbol=symbol, client=self, **kwargs)

    @retry(
        wait=wait_random(min=1, max=10),
        stop=stop_after_attempt(3),
        retry_error_callback=return_last_value,
        retry=(retry_if_exception_type() | retry_if_result(check_empty)),
    )
    def transactions(self, market=None, symbol='', date='', start=0, offset=800, **kwargs):
        """
        查询历史分笔成交

        :param market:  市场ID
        :param symbol:  证券代码
        :param date:    查询日期
        :param start:   开始位置
        :param offset:  获取数量
        :return:
        """

        market, symbol = self.validate(market, symbol)
        result = self.client.get_history_transaction_data(
            market=market, code=symbol, date=int(date), start=start, count=offset
        )

        return to_data(result, symbol=symbol, client=self, **kwargs)
