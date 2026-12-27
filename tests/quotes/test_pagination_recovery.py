import pandas as pd
import pytest
from tdxpy.exceptions import TdxConnectionError, TdxFunctionCallError, ValidationException
from tdxpy.parser.base import ResponseHeaderRecvFails, ResponseRecvFails

from mootdx.exceptions import PaginationError
from mootdx.quotes import StdQuotes


OPERATIONS = ['bars_all', 'index_bars_all', 'transactions_all']


def rows(*prices):
    return [{'datetime': '2024-01-01', 'time': '09:30', 'price': n} for n in prices]


class PageClient:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.starts = []

    def get_security_bars(self, category, market, code, start, count):
        self.starts.append(start)
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return reply

    get_index_bars = get_security_bars

    def get_history_transaction_data(self, market, code, start, count, date):
        return self.get_security_bars(None, market, code, start, count)


def injected(*replies):
    quotes = StdQuotes.__new__(StdQuotes)
    quotes.client = PageClient(replies)
    return quotes


@pytest.mark.parametrize('operation', OPERATIONS)
@pytest.mark.parametrize('prefix', [[], [rows(1, 2)]])
def test_none_is_not_an_empty_page(operation, prefix):
    quotes = injected(*prefix, None)
    with pytest.raises(PaginationError) as exc:
        getattr(quotes, operation)('000001', page_size=2)
    assert exc.value.reason == 'no_response'
    assert exc.value.operation == operation and exc.value.symbol == '000001'
    assert exc.value.start == 2 * len(prefix) and exc.value.attempt == 1


@pytest.mark.parametrize('operation', OPERATIONS)
def test_normal_end_and_limit(operation):
    assert getattr(injected([]), operation)().empty
    result = getattr(injected(rows(1, 2), []), operation)(page_size=2, sort=False)
    assert result.price.tolist() == [1, 2]
    if operation == 'transactions_all':
        assert result.order.tolist() == [0, 1] and result.index[0] == result.index[1]
    with pytest.raises(RuntimeError, match='reached max_pages'):
        getattr(injected(rows(1, 2)), operation)(page_size=2, max_pages=1)


@pytest.mark.parametrize('options', [{'max_retries': -1}, {'max_retries': True}, {'max_retries': 0.1},
                                     {'total_timeout': 0}, {'total_timeout': float('inf')},
                                     {'total_timeout': float('nan')}, {'total_timeout': True}])
def test_invalid_limits_before_io(options):
    quotes = injected([])
    with pytest.raises(ValueError):
        quotes.bars_all(**options)
    assert not quotes.client.starts


@pytest.fixture
def native(monkeypatch):
    from mootdx import quotes

    made = []
    replies = []
    stream = iter(replies)
    connect_errors = []

    class Native(PageClient):
        def __init__(self, **options):
            super().__init__(stream)
            self.options = options
            self.auto_retry = options['auto_retry']
            self.closed = False
            self.client = self
            self.timeouts = []
            made.append(self)

        def connect(self, ip, port, time_out):
            self.target = (ip, port)
            self.timeouts.append(time_out)
            if connect_errors:
                raise connect_errors.pop(0)
            return self

        def settimeout(self, value):
            self.timeouts.append(value)

        def disconnect(self):
            self.closed = True

        close = disconnect

    monkeypatch.setattr(quotes, 'TdxHq_API', Native)
    monkeypatch.setattr(quotes.config, 'setup', lambda: None)
    monkeypatch.setattr(quotes.config, 'set', lambda *args: None)
    monkeypatch.setattr(quotes.config, 'get', lambda key: {'HQ': [('host', '127.0.0.1', 7709)]}
                        if key == 'SERVER' else {'HQ': ('127.0.0.1', 7709)})
    client = StdQuotes(server=('127.0.0.1', 7709))
    return client, made, replies, connect_errors


@pytest.mark.parametrize('operation', OPERATIONS)
@pytest.mark.parametrize('wrapped', [False, True])
def test_restart_from_zero_and_discard_old_round(native, operation, wrapped):
    client, made, replies, _ = native
    error = TimeoutError()
    if wrapped:
        error = TdxFunctionCallError('read')
        error.original_exception = ResponseRecvFails()
    replies.extend([rows(1, 2), error, rows(3, 4), rows(5)])
    result = getattr(client, operation)(page_size=2, sort=False)
    assert result.price.tolist() == [3, 4, 5]
    assert [c.starts for c in made] == [[], [0, 2], [0, 2]]
    assert not made[0].closed
    for conn in made[1:]:
        assert conn.closed and conn.target == made[0].target
        assert conn.options == {'auto_retry': False, 'heartbeat': False, 'raise_exception': True}
    if operation == 'transactions_all':
        assert result.order.tolist() == [0, 1, 2]


@pytest.mark.parametrize('auto,explicit,rounds', [(True, None, 3), (False, None, 1), (True, 0, 1), (False, 1, 2)])
def test_connection_budget(native, auto, explicit, rounds):
    client, made, _, errors = native
    client.client.auto_retry = auto
    errors.extend([TdxConnectionError('offline') for _ in range(4)])
    with pytest.raises(PaginationError) as exc:
        client.bars_all(max_retries=explicit)
    assert exc.value.attempt == rounds and len(made) == rounds + 1
    assert all(conn.closed for conn in made[1:]) and not made[0].closed


@pytest.mark.parametrize('error', [ValidationException(), ResponseHeaderRecvFails(), OSError('other'), ValueError()])
def test_no_retry_non_transport(native, error):
    client, made, replies, _ = native
    replies.append(error)
    with pytest.raises(type(error)):
        client.index_bars_all()
    assert len(made) == 2 and made[-1].closed


def test_deadline_rejects_late_page(native, monkeypatch):
    client, made, replies, _ = native
    now = [1.0]
    monkeypatch.setattr('mootdx._pagination.monotonic', lambda: now[0])

    def late(*args):
        now[0] += 2
        return rows(1)

    monkeypatch.setattr(type(client.client), 'get_security_bars', late)
    with pytest.raises(PaginationError) as exc:
        client.bars_all(total_timeout=2)
    assert exc.value.reason == 'deadline'
    assert len(made) == 2 and made[1].timeouts == [2, 2] and made[1].closed


def test_override_stays_injected():
    client = injected(None)
    client.transactions = lambda **kwargs: pd.DataFrame({'price': [9]})
    assert client.transactions_all().price.tolist() == [9]
    assert not client.client.starts
    assert client.transactions().price.tolist() == [9]


def test_low_level_round_and_cleanup(native):
    client, made, replies, _ = native
    replies.extend([rows(1), ConnectionResetError(), rows(2), []])
    pages = client._read_pages('bars_all', '000001', lambda c, start: c.get_security_bars(9, 0, '000001', start, 1),
                               1, 2, 1, 10)
    assert pages == [rows(2)]
    assert [conn.closed for conn in made] == [False, True, True]
    assert [conn.starts for conn in made] == [[], [0, 1], [0, 1]]


@pytest.mark.parametrize('operation', OPERATIONS)
def test_persistent_disconnect_preserves_cause(native, operation):
    client, made, replies, _ = native
    replies.extend([ConnectionResetError() for _ in range(3)])
    with pytest.raises(PaginationError) as exc:
        getattr(client, operation)('000001')
    assert exc.value.attempt == 3 and exc.value.reason == 'transport'
    assert isinstance(exc.value.__cause__, ConnectionResetError)
    assert [conn.starts for conn in made] == [[], [0], [0], [0]]
    assert all(c.closed for c in made[1:])


def test_no_real_connection_after_client_replacement(native):
    client, made, _, _ = native
    client.client = PageClient([TimeoutError()])
    with pytest.raises(PaginationError) as exc:
        client.bars_all(max_retries=5)
    assert exc.value.attempt == 1 and len(made) == 1


def test_late_connect_stops_before_first_request(native, monkeypatch):
    client, made, _, _ = native
    now = [0]
    monkeypatch.setattr('mootdx._pagination.monotonic', lambda: now[0])

    def late_connect(self, ip, port, time_out):
        now[0] += time_out
        return self

    monkeypatch.setattr(type(client.client), 'connect', late_connect)
    with pytest.raises(PaginationError) as exc:
        client.transactions_all('000001', total_timeout=1)
    assert exc.value.reason == 'deadline'
    assert len(made) == 2 and not made[1].starts and made[1].closed


@pytest.mark.parametrize('page', [{}, '', False])
def test_unrecognized_raw_page_cannot_end_a_round(page):
    client = injected(rows(1), page)
    with pytest.raises(PaginationError) as exc:
        client.bars_all(page_size=1, max_pages=None)
    assert exc.value.start == 1 and exc.value.reason == 'invalid_response'


def test_deadline_is_shared_by_retries(native, monkeypatch):
    client, made, replies, _ = native
    now = [0]
    monkeypatch.setattr('mootdx._pagination.monotonic', lambda: now[0])

    def request(self, *args):
        now[0] += 2
        raise TimeoutError()

    monkeypatch.setattr(type(client.client), 'get_index_bars', request)
    with pytest.raises(PaginationError) as exc:
        client.index_bars_all(total_timeout=3)
    assert exc.value.reason == 'deadline' and exc.value.attempt == 2
    assert [conn.timeouts for conn in made[1:]] == [[3, 3], [1, 1]]


def test_cleanup_error_does_not_hide_page_failure(native, monkeypatch):
    client, made, replies, _ = native
    replies.append(ValueError('bad data'))

    def disconnect(self):
        self.closed = True
        raise TdxConnectionError('shutdown')

    monkeypatch.setattr(type(client.client), 'disconnect', disconnect)
    with pytest.raises(ValueError, match='bad data'):
        client.bars_all()
    assert len(made) == 2 and made[1].closed


@pytest.mark.parametrize('operation', OPERATIONS[:2])
@pytest.mark.parametrize('bad', [
    [{}], [None], ['close'], rows(1) + [{}], [{'datetime': '2024-01-01'}], [{'close': 1}],
    [{'datetime': ' ', 'close': 1}], [{'datetime': pd.NaT, 'close': 1}],
    [{'datetime': None, 'date': '2024-01-01', 'price': 1}],
    [{'datetime': '2024-01-01', 'close': float('nan'), 'vol': pd.NA}],
    [{'datetime': '2024-01-01', 'price': [1]}], [{'date': '2024-01-01', 'close': 1}],
    pd.DataFrame(index=[0]), pd.DataFrame({'close': [10], 'vol': [1]}),
    pd.DataFrame({'price': [1]}, index=pd.to_datetime(['2024-01-01'])),
    pd.DataFrame([['2024-01-01', 1, 2]], columns=['datetime', 'close', 'close']),
])
def test_bad_bar_page_rejects_entire_round(native, operation, bad, monkeypatch):
    client, made, replies, _ = native
    replies.extend([[{'datetime': '2024-01-01', 'close': n} for n in (1, 2)], bad])
    monkeypatch.setattr('mootdx.quotes.to_data', lambda *a, **kw: pytest.fail('formatted bad page'))
    with pytest.raises(PaginationError) as exc:
        getattr(client, operation)('000001', page_size=2)
    err = exc.value
    assert (err.operation, err.symbol, err.start, err.attempt, err.reason) == (
        operation, '000001', 2, 1, 'invalid_response')
    assert [c.starts for c in made] == [[], [0, 2]]


@pytest.mark.parametrize('operation', OPERATIONS[:2])
@pytest.mark.parametrize('retry', [False, True])
def test_bad_bar_first_page_context(native, operation, retry):
    client, made, replies, _ = native
    if retry:
        replies.extend([rows(1), ConnectionResetError()])
    replies.append([{}])
    with pytest.raises(PaginationError) as exc:
        getattr(client, operation)(page_size=1)
    assert (exc.value.start, exc.value.attempt, exc.value.reason) == (0, 1 + retry, 'invalid_response')
    assert len(made) == 2 + retry and made[-1].starts == [0]


@pytest.mark.parametrize('operation', OPERATIONS[:2])
@pytest.mark.parametrize('sort', [True, False])
def test_bar_frames_are_records(operation, sort, monkeypatch):
    from mootdx import quotes
    from unittest.mock import Mock

    frame = pd.DataFrame({'datetime': ['2024-01-02'], 'close': [10], 'vol': [0]})
    before = frame.copy()
    convert = Mock(wraps=quotes.to_data)
    monkeypatch.setattr(quotes, 'to_data', convert)
    client = injected(frame, ({'datetime': '2024-01-01', 'close': 9, 'vol': 1},), pd.DataFrame())
    result = getattr(client, operation)(page_size=1, sort=sort)
    assert result.close.tolist() == ([9, 10] if sort else [10, 9])
    assert result.volume.tolist() == ([1, 0] if sort else [0, 1])
    assert client.client.starts == [0, 1, 2]
    convert.assert_called_once()
    pd.testing.assert_frame_equal(frame, before)


@pytest.mark.parametrize('operation', OPERATIONS[:2])
def test_bar_short_date_page_and_empty_tuple(operation):
    assert getattr(injected(()), operation)().empty
    row = {'date': '2024-01-01', 'amount': 0}
    result = getattr(injected([row, row]), operation)(page_size=3)
    assert result.amount.tolist() == [0, 0] and not result.index.hasnans


@pytest.mark.parametrize('operation', OPERATIONS)
def test_refused_connection_closes_each_socket(monkeypatch, operation):
    from unittest.mock import Mock

    from tdxpy.hq import TdxHq_API

    sockets = []

    def socket_factory(*args):
        sock = Mock(_closed=False, closed=False)
        sock.connect.side_effect = ConnectionRefusedError()
        sock.shutdown.side_effect = OSError('not connected')
        sockets.append(sock)
        return sock

    monkeypatch.setattr('tdxpy.base_socket_client.TrafficStatSocket', socket_factory)
    client = StdQuotes.__new__(StdQuotes)
    client.client = client._native_client = TdxHq_API(auto_retry=True)
    client.server = ('127.0.0.1', 7709)
    with pytest.raises(PaginationError) as exc:
        getattr(client, operation)('000001')
    assert (exc.value.reason, exc.value.attempt, exc.value.start) == ('transport', 3, 0)
    assert isinstance(exc.value.__cause__, TdxConnectionError)
    assert isinstance(exc.value.__cause__.__context__, ConnectionRefusedError)
    assert len(sockets) == 3
    assert [s.shutdown.call_count for s in sockets] == [1, 1, 1]
    assert [s.close.call_count for s in sockets] == [1, 1, 1]


@pytest.mark.parametrize('failure', [OSError('close'), TdxConnectionError('close')])
def test_socket_cleanup_preserves_read_error(native, monkeypatch, failure):
    from unittest.mock import Mock

    client, made, replies, _ = native
    sock = Mock(_closed=False, closed=False)
    sock.close.side_effect = failure
    original = ValueError('bad data')
    replies.append(original)

    def connect(conn, *args, **kwargs):
        conn.client = sock
        return conn

    def disconnect(conn):
        conn.client = None
        raise TdxConnectionError('shutdown')

    monkeypatch.setattr(type(client.client), 'connect', connect)
    monkeypatch.setattr(type(client.client), 'disconnect', disconnect)
    with pytest.raises(ValueError) as exc:
        client.bars_all()
    assert exc.value is original and len(made) == 2 and made[1].client is None
    sock.close.assert_called_once_with()


def test_socket_cleanup_ownership_and_idempotence():
    from unittest.mock import Mock

    from tdxpy.hq import TdxHq_API

    from mootdx._pagination import _disconnect

    conn = TdxHq_API(raise_exception=True)
    sock = conn.client = Mock(_closed=False, closed=False)
    _disconnect(conn)
    _disconnect(conn)
    sock.close.assert_called_once_with()
    assert conn.client is None
    for sock in (Mock(_closed=True), Mock(closed=True)):
        conn = Mock(client=sock)
        conn.disconnect.side_effect = OSError('already closed')
        _disconnect(conn)
        sock.close.assert_not_called()
    conn.client = conn
    _disconnect(conn)
    conn.close.assert_not_called()
    client = injected([])
    client.client.disconnect = Mock()
    client.client.client = Mock()
    assert client.bars_all().empty
    client.client.disconnect.assert_not_called()
    client.client.client.close.assert_not_called()
