import struct
import threading
import zlib

import pandas as pd
import pytest
from tdxpy.exceptions import TdxConnectionError, TdxFunctionCallError, ValidationException
from tdxpy.parser.base import ResponseHeaderRecvFails, ResponseRecvFails, SendRequestPkgFails

from mootdx.exceptions import PaginationError
from mootdx.quotes import StdQuotes


class PageClient:
    def __init__(self, replies):
        self.replies = replies
        self.starts = []
        self.closed = False
        self.client = self

    def get_security_bars(self, category, market, code, start, count):
        self.starts.append((code, start, count))
        value = self.replies[(code, start)]
        if isinstance(value, Exception):
            raise value
        return value

    def connect(self, host, port, time_out):
        return self

    def settimeout(self, value):
        pass

    def disconnect(self):
        self.closed = True


def row(day, price):
    return {'datetime': f'2024-01-{day:02d} 09:30', 'open': price, 'price': price, 'vol': 0}


def injected(replies):
    instance = StdQuotes.__new__(StdQuotes)
    instance.client = PageClient(replies)
    instance.timeout = 15
    instance.server = ('127.0.0.1', 7709)
    return instance


def test_batch_preserves_order_duplicates_and_empty():
    quotes = injected({
        ('000001', 0): [row(2, 2)],
        ('600036', 0): [],
    })
    results = quotes.bars_batch(['000001', '600036', '000001'], max_workers=1, sort=False)
    assert all(list(item) == ['position', 'symbol', 'data', 'error'] for item in results)
    assert results[0]['data'] is not results[2]['data']
    assert [item['position'] for item in results] == [0, 1, 2]
    assert [item['symbol'] for item in results] == ['000001', '600036', '000001']
    assert results[0]['data'].price.tolist() == [2]
    assert results[1]['data'].empty and results[1]['error'] is None
    assert results[2]['data'].price.tolist() == [2]
    assert [item['error'] for item in results] == [None, None, None]


def test_invalid_symbol_is_local_and_public_options_validate_first():
    quotes = injected({})
    result = quotes.bars_batch(['bad', '０００００１'])
    assert all(list(item['error']) == ['kind', 'start', 'attempt'] for item in result)
    assert [item['error']['kind'] for item in result] == ['invalid_symbol', 'invalid_symbol']
    with pytest.raises(ValueError):
        quotes.bars_batch([], max_workers=True)
    with pytest.raises(TypeError):
        quotes.bars_batch([], on_error='skip')


def test_native_parallel_reads_overlap_and_keep_per_item_results(monkeypatch):
    import mootdx.quotes as module

    made = []
    both_started = threading.Barrier(2)
    lock = threading.Lock()
    active = [0, 0]

    class Native(PageClient):
        def __init__(self, **kwargs):
            super().__init__({})
            self.options = kwargs
            made.append(self)

        def connect(self, host, port, time_out):
            return self

        def get_security_bars(self, category, market, code, start, count):
            with lock:
                active[0] += 1
                active[1] = max(active[0], active[1])
            try:
                both_started.wait(timeout=2)
                return [row(1, 1)]
            finally:
                with lock:
                    active[0] -= 1

    monkeypatch.setattr(module, 'TdxHq_API', Native)
    monkeypatch.setattr(module.config, 'setup', lambda: None)
    monkeypatch.setattr(module.config, 'set', lambda *args: None)
    monkeypatch.setattr(module.config, 'get', lambda key: {'HQ': [('host', '127.0.0.1', 7709)]}
                        if key == 'SERVER' else {'HQ': ('127.0.0.1', 7709)})
    quotes = StdQuotes(server=('127.0.0.1', 7709))
    main_client = quotes.client
    result = quotes.bars_batch(['000001', '600036'], max_workers=2, page_size=2)
    assert len(result) == 2 and all(item['error'] is None for item in result)
    assert active[1] == 2
    assert all(conn.closed for conn in made[1:])
    assert main_client is made[0] and not main_client.closed
    assert all(conn.options == {'heartbeat': False, 'auto_retry': False, 'raise_exception': True}
               for conn in made[1:])


def test_injected_client_never_reconnects():
    quotes = injected({
        ('000001', 0): [row(1, 10)],
        ('600036', 0): TimeoutError(),
    })
    # Injected clients do not have a recovery factory, so preserve the first failure.
    result = quotes.bars_batch(['000001', '600036'], max_workers=2, max_retries=3)
    assert result[0]['data'].price.tolist() == [10]
    assert result[1]['error']['kind'] == 'transport'
    assert result[1]['error'] == dict(kind='transport', start=0, attempt=1)


@pytest.mark.parametrize('options', [
    {'frequency': True}, {'frequency': 'dk'}, {'page_size': True}, {'page_size': 0},
    {'max_pages': False}, {'max_workers': 0}, {'max_workers': 17}, {'max_retries': True},
    {'total_timeout': True}, {'total_timeout': 0}, {'sort': 1},
])
def test_invalid_options_fail_before_page_io(options):
    quotes = injected({})
    with pytest.raises(ValueError):
        quotes.bars_batch(['000001'], **options)
    assert quotes.client.starts == []


def test_invalid_page_result_is_not_delivered():
    quotes = injected({('000001', 0): None})
    result = quotes.bars_batch('000001')
    assert result[0]['data'] is None
    assert result[0]['error']['kind'] == 'no_response'
    assert result[0]['error']['start'] == 0


def test_tdx_wrapped_transport_has_public_classification():
    wrapped = TdxFunctionCallError('calling function error')
    wrapped.original_exception = ResponseRecvFails()
    quotes = injected({('000001', 0): wrapped})
    result = quotes.bars_batch('000001')
    assert result[0]['error']['kind'] == 'transport'
    assert isinstance(quotes.client, PageClient)


def test_empty_input_has_no_side_effect():
    quotes = injected({})
    assert quotes.bars_batch([]) == []
    assert quotes.client.starts == []

@pytest.mark.parametrize('size,limit,stop,kind', [
    (2, 1, 2, 'max_pages'), (800, None, 65600, 'offset_limit'), (800, 82, 65600, 'max_pages'),
    (255, None, 65535, None),
])
def test_page_boundary(size, limit, stop, kind):
    full = [row(1, 1)] * size
    replies = {('000001', i): full for i in range(0, stop, size)}
    if kind is None:
        replies['000001', stop] = []
    q = injected(replies)
    item, = q.bars_batch('000001', page_size=size, max_pages=limit)
    if kind:
        assert item['error'] == dict(kind=kind, start=stop, attempt=1) and item['data'] is None
    else:
        assert item['error'] is None and len(item['data']) == stop
    assert max(start for code, start, count in q.client.starts) <= 65535


@pytest.mark.parametrize('bad,kind', [
    ([], None), (None, 'no_response'), (True, 'invalid_response'),
    ([{'price': 0}], 'invalid_response'), ([{'datetime': '2026-01-01'}], 'invalid_response'),
    ([{'date': '2026-01-01', 'price': 0}], 'invalid_response'),
    (pd.DataFrame([[1, 2]], columns=['price', 'price']), 'invalid_response'),
])
def test_invalid_second_page(bad, kind):
    q = injected({('000001', 0): [row(1, 1)], ('000001', 1): bad})
    item, = q.bars_batch('000001', page_size=1, max_retries=2)
    if kind:
        assert item['error'] == dict(kind=kind, start=1, attempt=1) and item['data'] is None
    else:
        assert item['error'] is None and len(item['data']) == 1
    assert len(q.client.starts) == 2


@pytest.mark.parametrize('wrap', [False, True])
@pytest.mark.parametrize('error,kind', [
    (ResponseHeaderRecvFails(), 'protocol'), (struct.error('private'), 'protocol'),
    (UnicodeError('private'), 'protocol'), (zlib.error('private'), 'protocol'),
    (ValidationException('private'), 'request'), (SendRequestPkgFails(), 'request'),
])
def test_known_request_errors(error, kind, wrap):
    if wrap:
        wrapped = TdxFunctionCallError('private')
        wrapped.original_exception = error
        error = wrapped
    q = injected({('000001', 0): error, ('600036', 0): []})
    a, b = q.bars_batch(['000001', '600036'])
    assert a['error'] == dict(kind=kind, start=None, attempt=None) and a['data'] is None
    assert b['error'] is None and b['data'].empty


@pytest.mark.parametrize('error', [
    OSError('unknown'), RuntimeError('bars_all reached max_pages before the server returned a short page'),
    PaginationError('custom', '000001', 0, 1, 'unknown'),
])
def test_unexpected_error_is_preserved(error):
    with pytest.raises(type(error)) as exc:
        injected({('000001', 0): error}).bars_batch('000001')
    assert exc.value is error


def test_wrapped_errors_and_date_failure():
    err = TdxFunctionCallError('call')
    q = injected({('000001', 0): err})
    assert q.bars_batch('000001')[0]['error']['kind'] == 'request'
    err.original_exception = KeyError('unknown')
    with pytest.raises(TdxFunctionCallError) as caught:
        q.bars_batch('000001')
    assert caught.value is err
    with pytest.raises(ValueError):
        injected({('000001', 0): [{'datetime': 'not-a-date', 'vol': 0}]}).bars_batch('000001')


@pytest.mark.parametrize('sort', [True, False])
def test_stock_frame_matches_single(sort):
    pages = {('000001', 0): pd.DataFrame([row(3, 0), row(2, 9)]), ('000001', 2): [row(2, 3)]}
    q = injected(pages)
    actual, = q.bars_batch('000001', sort=sort, page_size=2, max_pages=2)
    pd.testing.assert_frame_equal(actual['data'], q.bars_all('000001', sort=sort, page_size=2, max_pages=2))


@pytest.mark.parametrize('frequency,name', enumerate(
    ['5m', '15m', '30m', '1h', 'days', 'week', 'mon', 'ex_1m', '1m', 'day', '3mon', 'year']))
def test_route_and_frequency(frequency, name):
    q = injected({})
    calls = []
    q.client.get_security_bars = lambda *a: calls.append(a) or []
    for arg in (frequency, name):
        q.bars_batch(['000001', '600036', '830001'], frequency=arg, page_size=801)
    assert calls == [(frequency, m, c, 0, 800) for m, c in [(0, '000001'), (1, '600036'), (2, '830001')]] * 2


@pytest.mark.parametrize('bad', [None, ('000001',), iter(['000001'])])
def test_container(bad):
    with pytest.raises(ValueError):
        injected({}).bars_batch(bad)


@pytest.mark.parametrize('options', [
    dict(max_retries=-1), dict(total_timeout=10**1000), dict(total_timeout=float('nan')),
    dict(total_timeout=float('inf')), dict(frequency=-1), dict(frequency=12), dict(frequency='9'),
    dict(page_size='2'), dict(page_size=2.1),
])
def test_empty_input_still_validates(options):
    with pytest.raises(ValueError):
        injected({}).bars_batch([], **options)


def test_override_and_absent_client():
    q = injected({})
    q.client = None
    with pytest.raises(RuntimeError):
        q.bars_batch('000001')
    args = []
    def overridden(**kw):
        args.append((kw, threading.get_ident()))
        return pd.DataFrame([{'value': len(args)}])
    q.bars_all = overridden
    a, b = q.bars_batch(['000001'] * 2, frequency='day', page_size=999, max_workers=4)
    assert a['data'].value.tolist() == [1] and b['data'].value.tolist() == [2]
    assert args == [(dict(symbol='000001', frequency=9, page_size=800, max_pages=200, sort=True,
                          max_retries=0, total_timeout=60), threading.get_ident())] * 2
    q.bars_all = lambda **kw: 3
    with pytest.raises(TypeError):
        q.bars_batch('000001')
    q.bars_all = lambda: pd.DataFrame()
    with pytest.raises(TypeError):
        q.bars_batch('000001')


@pytest.fixture
def native(monkeypatch):
    """Construct the actual StdQuotes path, replacing only config and wire I/O."""
    from mootdx import quotes as mod

    class Backend:
        def __init__(self):
            self.made = []
            self.lock = threading.Lock()
            self.active = self.peak = 0
            self.fetch = lambda conn, category, market, code, start, count: []
            self.dial = lambda conn: conn

    state = Backend()

    class Wire:
        def __init__(self, **options):
            self.options = options
            self.auto_retry = options['auto_retry']
            self.client = self
            self.closed = False
            self.calls = []
            self.limits = []
            self.thread = threading.current_thread()
            with state.lock:
                self.main = not state.made
                state.made.append(self)
                if not self.main:
                    state.active += 1
                    state.peak = max(state.peak, state.active)

        def connect(self, host, port, time_out):
            self.limits.append(time_out)
            assert (host, port) == ('127.0.0.1', 7709)
            return state.dial(self)

        def settimeout(self, value):
            self.limits.append(value)

        def get_security_bars(self, *args):
            assert not self.main and not self.closed
            self.calls.append(args)
            return state.fetch(self, *args)

        def disconnect(self):
            with state.lock:
                assert not self.closed and not self.main
                self.closed = True
                state.active -= 1

    monkeypatch.setattr(mod, 'TdxHq_API', Wire)
    monkeypatch.setattr(mod.config, 'setup', lambda: None)
    monkeypatch.setattr(mod.config, 'set', lambda *args: None)
    monkeypatch.setattr(mod.config, 'get', lambda key: {'HQ': [('host', '127.0.0.1', 7709)]}
                        if key == 'SERVER' else {'HQ': ('127.0.0.1', 7709)})
    q = StdQuotes(server=('127.0.0.1', 7709))
    yield q, state
    assert mod.instance is q and q.client is state.made[0] and not q.client.closed
    assert not q.client.calls and q.client.limits == [15]
    assert state.active == 0
    for conn in state.made[1:]:
        assert conn.closed and conn.options == dict(auto_retry=False, heartbeat=False, raise_exception=True)
        assert conn.thread is threading.current_thread() or not conn.thread.is_alive()


@pytest.mark.parametrize('wrapped', [True, False])
@pytest.mark.parametrize('workers', [1, 2])
def test_failed_round_restarts_only_that_position(native, wrapped, workers):
    q, state = native
    rounds = []
    def fetch(conn, category, market, code, start, count):
        if code != '600036':
            return [row(1, 9)]
        if not start:
            if rounds:
                assert rounds[0].closed
            rounds.append(conn)
            return [row(1, len(rounds)), row(2, len(rounds))]
        if len(rounds) == 1:
            exc = TdxFunctionCallError('read') if wrapped else TimeoutError()
            if wrapped:
                exc.original_exception = ResponseRecvFails()
            raise exc
        return [row(3, 3)]
    state.fetch = fetch
    a, b, c = q.bars_batch(['000001', '600036', '000002'], max_workers=workers, page_size=2)
    assert [a['data'].price.tolist(), b['data'].price.tolist(), c['data'].price.tolist()] == [[9], [2, 2, 3], [9]]
    assert [[call[3] for call in conn.calls] for conn in rounds] == [[0, 2], [0, 2]]
    assert len(state.made) == 5 and state.peak <= workers


@pytest.mark.parametrize('auto,retries,n', [(True, None, 3), (False, None, 1), (True, 0, 1), (False, 1, 2)])
@pytest.mark.parametrize('raises', [True, False])
def test_dial_exhaustion_and_sibling_success(native, auto, retries, n, raises):
    q, state = native
    q.client.auto_retry = auto
    def dial(conn):
        if len(state.made) <= n + 1:
            if raises:
                raise TdxConnectionError('private')
            return False
        return conn
    state.dial = dial
    a, b = q.bars_batch(['000001', '600036'], max_retries=retries)
    assert a['error'] == dict(kind='transport', attempt=n, start=0)
    assert b['data'].empty and not b['error'] and len(state.made) == n + 2


@pytest.mark.parametrize('timeout,budget,expected', [(15, None, 60), (30, None, 90), (15, 2.5, 2.5)])
def test_deadline_is_per_position_not_per_round(native, monkeypatch, timeout, budget, expected):
    q, state = native
    from mootdx import _pagination
    clock = [0.0]
    q.timeout = timeout
    monkeypatch.setattr(_pagination, 'monotonic', lambda: clock[0])
    def fetch(conn, category, market, code, start, count):
        if code == '000001':
            if clock[0] == 0:
                clock[0] = expected - 0.25
                raise TimeoutError()
            assert conn.limits[-1] == 0.25
            clock[0] += 0.25
        else:
            assert conn.limits[-1] == min(timeout, expected)
        return []
    state.fetch = fetch
    a, b = q.bars_batch(['000001', '600036'], total_timeout=budget)
    assert a['error'] == dict(kind='deadline', start=0, attempt=2) and b['data'].empty


def test_slow_first_position_does_not_block_refilling(native):
    q, state = native
    first, third = threading.Event(), threading.Event()
    codes = ['00000' + str(i) for i in range(1, 8)]
    def fetch(conn, category, market, code, start, count):
        if code == codes[0]:
            first.set()
            assert third.wait(3), 'third position was not admitted while first was in flight'
        elif code == codes[1]:
            assert first.wait(3)
        elif code == codes[2]:
            third.set()
        return [row(1, int(code))]
    state.fetch = fetch
    try:
        results = q.bars_batch(codes, max_workers=2)
    finally:
        first.set()
        third.set()
    assert [r['data'].price.item() for r in results] == list(range(1, 8))
    assert state.peak == 2


@pytest.mark.parametrize('hook', ['_read_pages', '_page_client', 'subclass'])
def test_custom_read_chain_stays_on_caller_thread(native, hook):
    q, state = native
    if hook == 'subclass':
        class Custom(StdQuotes):
            pass
        q.__class__ = Custom
    else:
        setattr(q, hook, getattr(q, hook))
    q.bars_batch(['000001', '600036'], max_workers=4)
    assert all(conn.thread is threading.current_thread() for conn in state.made)


def test_scheduler_budget_and_exception_cleanup(monkeypatch):
    """Controlled futures make queue depth, cancellation and tied failures observable."""
    from concurrent.futures import Future
    from mootdx import _bars_batch as batch

    class Pool:
        def __init__(self, max_workers):
            assert max_workers == 2
            self.pending = []
            self.submitted = 0
            self.closed = False
            pools.append(self)

        def submit(self, fn, *args):
            self.submitted += 1
            if scenario == 'submit' and self.submitted == 2:
                raise RuntimeError('submit')
            future = Future()
            self.pending.append((future, fn, args))
            assert len(self.pending) <= 2
            return future

        def shutdown(self, wait):
            assert wait and all(f.cancelled() for f, _, _ in self.pending)
            self.closed = True

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.shutdown(True)

    def finish(pending, return_when):
        pool = pools[-1]
        assert set(pending) == {f for f, _, _ in pool.pending}
        done = set()
        for f, fn, args in reversed(pool.pending[:2 if scenario == 'tie' else 1]):
            pool.pending.remove((f, fn, args))
            if scenario == 'normal':
                f.set_result(fn(*args))
            else:
                f.set_exception(RuntimeError('first' if not pool.pending else 'second') if scenario == 'tie'
                                else RuntimeError('fail'))
            done.add(f)
        return done, set(pending) - done

    monkeypatch.setattr(batch, 'ThreadPoolExecutor', Pool, raising=False)
    monkeypatch.setattr(batch, 'wait', finish, raising=False)
    q = injected({('000001', 0): []})
    pools = []
    for scenario in ['normal', 'tie', 'fail', 'submit']:
        def call():
            return batch.run_bars_batch(q, ['000001'] * 7, lambda **kw: pd.DataFrame(), True,
                                        9, 800, 200, True, 2, 0, None)
        if scenario == 'normal':
            assert len(call()) == 7
        else:
            with pytest.raises(RuntimeError, match={'tie': 'first', 'fail': 'fail', 'submit': 'submit'}[scenario]):
                call()
        assert pools and pools[-1].closed and pools[-1].submitted == (7 if scenario == 'normal' else 2)


def test_fatal_error_waits_for_inflight_worker(native, monkeypatch):
    from mootdx import _bars_batch as batch

    q, state = native
    ready, closing = threading.Event(), threading.Event()
    err = RuntimeError('stop')
    original = batch.ThreadPoolExecutor

    class Pool(original):
        def shutdown(self, wait=True):
            closing.set()
            return super().shutdown(wait=wait)

    monkeypatch.setattr(batch, 'ThreadPoolExecutor', Pool)
    def fetch(conn, category, market, code, start, count):
        if code == '000001':
            assert ready.wait(3)
            raise err
        assert code == '600036'
        ready.set()
        assert closing.wait(3)
        return []
    state.fetch = fetch
    try:
        with pytest.raises(RuntimeError) as caught:
            q.bars_batch(['000001', '600036', '000002'], max_workers=2)
    finally:
        ready.set()
        closing.set()
    assert caught.value is err and state.active == 0 and len(state.made) == 3


def test_disconnect_failure_closes_saved_socket(monkeypatch):
    from unittest.mock import Mock
    from tdxpy.hq import TdxHq_API
    sock = Mock(_closed=False, closed=False)
    sock.connect.side_effect = ConnectionRefusedError()
    sock.shutdown.side_effect = OSError('shutdown')
    monkeypatch.setattr('tdxpy.base_socket_client.TrafficStatSocket', lambda *args: sock)
    q = StdQuotes.__new__(StdQuotes)
    q.client = q._native_client = TdxHq_API(auto_retry=False)
    q.server = ('127.0.0.1', 7709)
    item, = q.bars_batch('000001')
    assert item['error'] == dict(kind='transport', start=0, attempt=1)
    sock.close.assert_called_once_with()


def test_slow_positions_do_not_spend_queued_budget(native, monkeypatch):
    from mootdx import _pagination
    q, state = native
    first_two = threading.Barrier(2, action=lambda: clock.__setitem__(0, 4))
    clock = [0]
    monkeypatch.setattr(_pagination, 'monotonic', lambda: clock[0])
    def fetch(conn, category, market, code, start, count):
        if code != '000003':
            first_two.wait(timeout=3)
        return []
    state.fetch = fetch
    a, b, c = q.bars_batch(['000001', '000002', '000003'], total_timeout=3, max_workers=2)
    assert a['error']['kind'] == b['error']['kind'] == 'deadline'
    assert c['error'] is None and c['data'].empty


def test_bad_signature_and_class_hook(native, monkeypatch):
    q, state = native
    for kwargs in [{'adjust': 'qfq'}, {'on_error': 'skip'}, {'batch_timeout': 5}]:
        with pytest.raises(TypeError):
            q.bars_batch([], **kwargs)
    with pytest.raises(TypeError):
        q.bars_batch([], 9, 800, 200, True, 2)
    with pytest.raises(TypeError):
        q.bars_batch()
    hook = StdQuotes._page_client
    monkeypatch.setattr(StdQuotes, '_page_client', staticmethod(lambda: hook()))
    q.bars_batch(['000001'] * 2, max_workers=16)
    assert all(c.thread is threading.current_thread() for c in state.made)


def test_unparseable_result_is_not_a_wire_error(monkeypatch):
    from mootdx import quotes
    error = UnicodeError('formatter')
    def broken(*args, **kw):
        raise error
    monkeypatch.setattr(quotes, 'to_data', broken)
    with pytest.raises(UnicodeError) as caught:
        injected({('000001', 0): [row(1, 0)]}).bars_batch('000001')
    assert caught.value is error


def test_override_transport_is_unlocated():
    q = injected({})
    def disconnected(**kw):
        raise TimeoutError()
    q.bars_all = disconnected
    assert q.bars_batch('000001')[0]['error'] == dict(kind='transport', start=None, attempt=None)


@pytest.mark.parametrize('absent', [False, True])
def test_revision_v2_t17_delegate(absent, monkeypatch):
    q = injected({('000001', 0): [row(1, 11)]})
    other = injected({('000001', 0): [row(1, 22)]})
    local = q.client
    if absent:
        q.client = None
    q.bars_all = other.bars_all
    threads = []
    get = other.client.get_security_bars

    def track(*args):
        threads.append(threading.get_ident())
        return get(*args)

    other.client.get_security_bars = track
    monkeypatch.setattr('mootdx._bars_batch.ThreadPoolExecutor', lambda **kw: pytest.fail('opened pool'))
    a, bad, b = q.bars_batch(['000001', 'invalid', '000001'], max_workers=4)
    assert [a['data'].price.item(), b['data'].price.item()] == [22, 22]
    assert bad['error']['kind'] == 'invalid_symbol'
    assert local.starts == [] and not other.client.closed
    assert threads == [threading.get_ident()] * 2


@pytest.mark.parametrize('explicit', [True, False])
def test_revision_v2_t17_same_receiver(explicit):
    class Inherited(StdQuotes):
        pass

    q = injected({('000001', 0): [row(1, 11)]})
    if explicit:
        q.bars_all = q.bars_all
        # Explicitly installing even the same bound method selects bars_all semantics.
        with pytest.raises(RuntimeError, match='bars_all reached max_pages'):
            q.bars_batch('000001', page_size=1, max_pages=1)
    else:
        q.__class__ = Inherited
        item, = q.bars_batch('000001', page_size=1, max_pages=1)
        assert item['error']['kind'] == 'max_pages'


def test_revision_v2_t17_capture_once():
    q = injected({})
    calls = []

    def original(symbol, **kw):
        calls.append(symbol)
        q.bars_all = lambda **opts: pytest.fail('resolved override more than once')
        return pd.DataFrame()

    q.bars_all = original
    q.bars_batch(['000001', '600036'])
    assert calls == ['000001', '600036']


def test_revision_v2_t18_snapshot():
    q = injected({})
    scratch = pd.DataFrame({'price': pd.array([0], dtype='Int64')}, index=pd.Index([7], name='bar'))
    empty = scratch.iloc[:0].copy()
    values = iter([11, 22])

    def reader(symbol, **kw):
        if symbol == '600036':
            return empty
        scratch.at[7, 'price'] = next(values)
        return scratch

    q.bars_all = reader
    a, b, c = [item['data'] for item in q.bars_batch(['000001', '000001', '600036'])]
    assert [a.price.item(), b.price.item()] == [11, 22]
    assert len({id(a), id(b), id(scratch)}) == 3 and c is not empty
    pd.testing.assert_frame_equal(c, empty)
    pd.testing.assert_index_equal(a.index, scratch.index)
    assert a.dtypes.equals(scratch.dtypes)
    scratch.at[7, 'price'] = 44
    a.at[7, 'price'] = 99
    assert b.price.item() == 22 and scratch.price.item() == 44


@pytest.mark.parametrize('bad_type', [False, True])
def test_revision_v2_t18_output_failure(bad_type):
    calls = []
    error = TimeoutError('snapshot')

    class Broken(pd.DataFrame):
        def copy(self, deep=True):
            raise error

    def reader(symbol, **kw):
        calls.append(symbol)
        return None if bad_type else Broken()

    q = injected({})
    q.bars_all = reader
    with pytest.raises(TypeError if bad_type else TimeoutError) as caught:
        q.bars_batch(['000001', '600036'])
    assert bad_type or caught.value is error
    assert calls == ['000001']


def test_revision_v2_t18_standard_no_snapshot(monkeypatch):
    q = injected({('000001', 0): []})
    frame = pd.DataFrame()
    monkeypatch.setattr('mootdx.quotes.to_data', lambda *a, **kw: frame)
    assert q.bars_batch('000001')[0]['data'] is frame


def test_revision_v2_t19_date_decode():
    q = injected({('000001', 0): [b'\xff'], ('600036', 0): [b'2024-01-01']})
    errors = []
    cause = ValueError('date label')

    def reader(symbol, **kw):
        raw, = q.client.get_security_bars(9, 0, symbol, 0, 800)
        try:
            date = raw.decode('utf8')
        except UnicodeDecodeError as exc:
            errors.append(exc)
            raise exc from cause
        return pd.DataFrame({'date': [date]})

    q.bars_all = reader
    with pytest.raises(UnicodeDecodeError) as caught:
        q.bars_batch(['000001', '600036'])
    assert caught.value is errors[0] and caught.value.__cause__ is cause
    assert q.client.starts == [('000001', 0, 800)]


@pytest.mark.parametrize('error', [UnicodeError(), struct.error(), zlib.error()])
def test_revision_v2_t19_boundary(error):
    q = injected({('000001', 0): error, ('600036', 0): []})
    codes = ['000001', '600036']
    a, b = q.bars_batch(codes)
    assert a['error']['kind'] == 'protocol' and b['error'] is None
    calls = []

    def custom(symbol, **kw):
        calls.append(symbol)
        raise error

    q.bars_all = custom
    with pytest.raises(type(error)) as caught:
        q.bars_batch(codes)
    assert caught.value is error and calls == codes[:1]


def _wrapped(cause):
    exc = TdxFunctionCallError('wrapped')
    exc.original_exception = cause
    return exc


@pytest.mark.parametrize('error,kind', [
    (TimeoutError(), 'transport'), (_wrapped(TimeoutError()), 'transport'),
    (ResponseHeaderRecvFails(), 'protocol'), (ValidationException(), 'request'), (SendRequestPkgFails(), 'request'),
    (_wrapped(UnicodeError()), 'protocol'), (_wrapped(struct.error()), 'protocol'), (_wrapped(zlib.error()), 'protocol'),
    (_wrapped(ValidationException()), 'request'), (_wrapped(None), 'request'),
    (PaginationError('custom', '000001', 8, 2, 'deadline'), 'deadline'),
    (PaginationError('custom', '000001', 8, 2, 'unknown'), None), (_wrapped(ValueError('custom')), None),
])
def test_revision_v2_t20_isolation(error, kind):
    q = injected({})
    calls = []

    def custom(symbol, **options):
        calls.append(symbol)
        if symbol == '000001':
            raise error
        return pd.DataFrame()

    q.bars_all = custom
    codes = ['000001', '600036']
    if kind is None:
        with pytest.raises(type(error)) as caught:
            q.bars_batch(codes)
        assert caught.value is error and calls == codes[:1]
    else:
        a, b = q.bars_batch(codes, max_retries=2)
        coordinates = (8, 2) if kind == 'deadline' else (None, None)
        assert a['error'] == dict(kind=kind, start=coordinates[0], attempt=coordinates[1])
        assert a['data'] is None and b['error'] is None and calls == codes


@pytest.mark.parametrize('class_patch', [False, True], ids=['subclass', 'native-class-patch'])
def test_revision_v3_t21_proxy(class_patch, monkeypatch, request):
    original = StdQuotes.bars_all
    gets, calls = [], []

    class Proxy:
        def __init__(self, bound):
            self.bound = bound

        def __getattr__(self, name):
            return getattr(self.bound, name)

        def __call__(self, symbol, **options):
            calls.append((symbol, threading.get_ident()))
            return pd.DataFrame({'price': [22]})

    def getter(owner):
        gets.append(owner)
        return Proxy(original.__get__(owner))

    if class_patch:
        q, state = request.getfixturevalue('native')
        state.fetch = lambda *args: [row(1, 11)]
        monkeypatch.setattr(StdQuotes, 'bars_all', property(getter))
    else:
        class Subclass(StdQuotes):
            bars_all = property(getter)

        q = injected({('000001', 0): [row(1, 11)]})
        q.__class__ = Subclass

    monkeypatch.setattr('mootdx._bars_batch.ThreadPoolExecutor', lambda **kw: pytest.fail('unexpected pool'))
    assert q.bars_all('000001').price.item() == 22
    gets.clear()
    calls.clear()
    a, invalid, b = q.bars_batch(['000001', 'bad', '000001'], max_workers=4)
    assert [a['data'].price.item(), b['data'].price.item()] == [22, 22]
    assert invalid['error']['kind'] == 'invalid_symbol'
    assert gets == [q] and calls == [('000001', threading.get_ident())] * 2
    assert not q.client.closed
    if class_patch:
        assert state.made == [q.client] and not q.client.calls
    else:
        assert not q.client.starts


@pytest.mark.parametrize('descriptor', [False, True], ids=['inherited', 'property'])
def test_revision_v3_t22_return_bound(descriptor):
    class Inherited(StdQuotes):
        pass

    class WithProperty(StdQuotes):
        @property
        def bars_all(self):
            return super().bars_all

    q = injected({('000001', 0): [row(1, 11)]})
    q.__class__ = WithProperty if descriptor else Inherited
    options = dict(page_size=1, max_pages=1)
    with pytest.raises(RuntimeError, match='bars_all reached max_pages'):
        q.bars_all('000001', **options)
    if descriptor:
        with pytest.raises(RuntimeError, match='bars_all reached max_pages'):
            q.bars_batch('000001', **options)
    else:
        item, = q.bars_batch('000001', **options)
        assert item['error'] == dict(kind='max_pages', start=1, attempt=1)


def test_revision_v3_t23_lookup_error():
    gets = []
    error = TimeoutError('lookup')

    class Broken(StdQuotes):
        @property
        def bars_all(self):
            gets.append(self)
            raise error

    q = injected({})
    q.__class__ = Broken
    with pytest.raises(TimeoutError) as caught:
        q.bars_batch(['000001', '600036'], max_workers=4)
    assert caught.value is error and gets == [q] and not q.client.starts


def test_revision_v4_t24_self_replacing_descriptor():
    codes = ['000001', '600036']
    options = dict(page_size=1, max_pages=1)

    def fresh_quotes():
        lookups = []

        class LazyQuotes(StdQuotes):
            @property
            def bars_all(self):
                lookups.append(self)
                type(self).bars_all = StdQuotes.bars_all
                return super().bars_all

        quotes = injected({(code, 0): [row(1, 11)] for code in codes})
        quotes.__class__ = LazyQuotes
        return quotes, lookups

    direct, direct_lookups = fresh_quotes()
    reader = direct.bars_all
    with pytest.raises(RuntimeError, match='bars_all reached max_pages') as expected:
        for code in codes:
            reader(code, **options)
    first_request = [(codes[0], 0, 1)]
    assert direct_lookups == [direct] and direct.client.starts == first_request

    quotes, lookups = fresh_quotes()
    with pytest.raises(type(expected.value)) as caught:
        quotes.bars_batch(codes, max_workers=4, **options)
    assert type(caught.value) is type(expected.value) and str(caught.value) == str(expected.value)
    assert lookups == [quotes] and quotes.client.starts == first_request

    quotes.client.starts.clear()
    results = quotes.bars_batch(codes, max_workers=4, **options)
    assert [item['symbol'] for item in results] == codes
    assert all(item['data'] is None and item['error'] == dict(kind='max_pages', start=1, attempt=1)
               for item in results)
    assert lookups == [quotes] and quotes.client.starts == [(code, 0, 1) for code in codes]
