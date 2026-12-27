import pandas as pd
import pytest
from tdxpy.exceptions import TdxFunctionCallError, ValidationException
from tdxpy.parser.base import ResponseHeaderRecvFails

from mootdx.quotes import StdQuotes


COLUMNS = ['position', 'symbol', 'market', 'code', 'kind', 'message']


def echo(batch):
    return [dict(market=m, code=c, price=i + 1, bid1=1, bid_vol1=2) for i, (m, c) in enumerate(batch)]


class Quotes(StdQuotes):
    def __init__(self, reply=echo):
        self.calls = []
        self.reply = reply
        self.client = self

    def close(self):
        pass

    def get_security_quotes(self, batch):
        self.calls.append(batch)
        return self.reply(batch)


@pytest.mark.parametrize('count', [0, 1, 80, 81, 240])
def test_collect_preflight_and_batches(count):
    symbols = ['000001'] * count
    if count == 240:
        symbols[87] = 'bad'
    client = Quotes()
    data, errors = client.quotes_batch(symbols, 1000, on_error='collect')
    assert isinstance(data, pd.DataFrame) and list(errors.columns) == COLUMNS
    assert len(data) + len(errors) == count
    if count == 240:
        assert len(data) == 239 and errors.position.tolist() == [87]
        assert [len(batch) for batch in client.calls] == [80, 79, 80]
    else:
        assert errors.empty and [len(b) for b in client.calls] == [min(80, count-i) for i in range(0, count, 80)]


def test_mixed_markets_and_unparseable():
    client = Quotes()
    data, errors = client.quotes_batch(['sH000001', 'Sz000001', '８０００００', 123, '830001'], on_error='collect')
    assert client.calls == [[[1, '000001'], [0, '000001']]]
    assert data.market.tolist() == [1, 0]
    assert errors.kind.tolist() == ['invalid_symbol', 'invalid_symbol', 'unsupported_market']
    assert errors.position.tolist() == [2, 3, 4]
    assert errors.iloc[:2][['market', 'code']].isna().all().all()
    with pytest.raises(ValueError):
        client.quotes_batch(('000001',), on_error='skip')


@pytest.mark.parametrize('all_bad', [True, False])
def test_only_explicit_symbol_errors_split(all_bad):
    def reject(batch):
        if all_bad or [0, '000003'] in batch:
            error = ValidationException('private details')
            error.field = 'symbol'
            raise error
        return echo(batch)

    client = Quotes(reject)
    data, errors = client.quotes_batch(['000001', '000002', '000003', '000004'], on_error='collect')
    assert len(client.calls) == (7 if all_bad else 5)
    assert len(data) + len(errors) == 4
    assert errors.position.tolist() == (list(range(4)) if all_bad else [2])
    assert set(errors.kind) == {'invalid_symbol'}
    assert 'private' not in errors.to_string()


@pytest.mark.parametrize('failure,kind', [(None, 'no_response'), ([], 'missing'), (TimeoutError(), 'transport'),
                                          (ValidationException(), 'request'), (ResponseHeaderRecvFails(), 'protocol'),
                                          ([{'market': 0}], 'protocol'), (echo([[1, '600036']]), 'protocol'),
                                          (echo([[0, '000001']] * 3), 'protocol')])
def test_failed_batch_not_split_and_next_batch_retained(failure, kind):
    def reply(batch):
        if len(batch) == 1:
            return echo(batch)
        if isinstance(failure, Exception):
            raise failure
        return failure

    client = Quotes(reply)
    data, errors = client.quotes_batch(['000001'] * 2 + ['600036'], 2, on_error='collect')
    assert len(client.calls) == 2 and data.code.tolist() == ['600036']
    assert errors.position.tolist() == [0, 1] and errors.kind.tolist() == [kind, kind]


def test_wrapped_network_failure_and_unknown_error():
    error = TdxFunctionCallError('read')
    error.original_exception = ConnectionResetError()

    def fail(batch):
        raise error

    client = Quotes(fail)
    data, errors = client.quotes_batch(['000001'] * 4, on_error='collect')
    assert data.empty and errors.kind.tolist() == ['transport'] * 4 and len(client.calls) == 1
    error = KeyError('bug')
    with pytest.raises(KeyError):
        client.quotes_batch('000001', on_error='skip')


def test_raise_stops_and_validates_policy():
    from mootdx.exceptions import QuoteBatchError

    client = Quotes(lambda batch: None)
    with pytest.raises(ValueError):
        client.quotes_batch('000001', on_error='ignore')
    with pytest.raises(QuoteBatchError) as exc:
        client.quotes_batch(['wrong', '000001'], on_error='raise')
    assert exc.value.errors[0]['position'] == 0 and not client.calls
    with pytest.raises(QuoteBatchError):
        client.quotes_batch(['000001'] * 81, on_error='raise')
    assert len(client.calls) == 1


def test_response_order_consumes_each_occurrence_once():
    def reply(batch):
        rows = echo(batch)
        return [rows[1], rows[0], rows[3]]

    data, errors = Quotes(reply).quotes_batch(['000001', '600036', '000001', '000002'], on_error='collect')
    assert data.price.tolist() == [1, 2, 4]
    assert errors.position.tolist() == [2] and errors.kind.tolist() == ['missing']


def test_legacy_preserves_partial_and_validation_behaviour(caplog):
    client = Quotes(lambda batch: echo(batch[:1]))
    assert len(client.quotes_batch(['000001'] * 4, 2)) == 2
    assert 'missing' in caplog.text
    caplog.clear()

    def invalid(batch):
        raise ValidationException()

    assert Quotes(invalid).quotes_batch('000001').empty and 'request' in caplog.text
    assert Quotes(lambda batch: None).quotes_batch('000001').empty and 'no_response' in caplog.text


@pytest.mark.parametrize('method', ['quote_depth', 'shortline_indicators'])
def test_derived_interfaces(method, caplog):
    client = Quotes()
    with pytest.raises(ValueError, match='quotes_batch'):
        getattr(client, method)(['000001'], on_error='collect')
    assert not client.calls
    data = getattr(client, method)(['000001', 'bad'], on_error='skip')
    assert data.code.tolist() == ['000001'] and 'invalid_symbol' in caplog.text
    with pytest.raises(RuntimeError):
        getattr(client, method)(['bad'], on_error='raise')


def test_default_does_not_forward_new_keyword_to_custom_client():
    class OldClient:
        def quotes_batch(self, symbols, batch_size):
            assert symbols == ['000001'] and batch_size == 80
            return pd.DataFrame()

    from mootdx.shortline import shortline_indicators

    assert shortline_indicators(OldClient(), '000001').empty


def test_wrapped_programming_error_is_not_a_bad_symbol():
    def fail(batch):
        exc = TdxFunctionCallError('wrapped')
        exc.original_exception = KeyError('bug')
        raise exc

    with pytest.raises(TdxFunctionCallError):
        Quotes(fail).quotes_batch('000001', on_error='skip')


@pytest.mark.parametrize('field', ['symbol', 'code'])
def test_field_failure_needs_single_item_evidence(field):
    from mootdx.exceptions import QuoteBatchError

    def reject(batch):
        if [1, '600036'] in batch:
            error = ValidationException('private details')
            error.field = field
            raise error
        return echo(batch)

    symbols = ['000001', '600036']
    assert Quotes(reject).quotes_batch(symbols[0], on_error='raise').code.tolist() == symbols[:1]
    client = Quotes(reject)
    with pytest.raises(QuoteBatchError) as exc:
        client.quotes_batch(symbols + ['000002'], 2, on_error='raise')
    err = exc.value
    assert len(client.calls) == 1 and len(err.errors) == 1
    assert list(err.errors[0]) == COLUMNS
    assert err.errors[0]['kind'] == 'request'
    assert all(err.errors[0][k] is None for k in COLUMNS[:4])
    assert err.batch_positions == (0, 1) and '(0, 1)' in str(err)
    assert 'position None' not in str(err) and 'private' not in str(err.errors)
    with pytest.raises(QuoteBatchError) as exc:
        Quotes(reject).quotes_batch(symbols[1], on_error='raise')
    record = exc.value.errors[0]
    assert (record['position'], record['symbol'], record['kind']) == (0, '600036', 'invalid_symbol')
    assert exc.value.batch_positions is None
    for policy in ('skip', 'collect'):
        client = Quotes(reject)
        data = client.quotes_batch(symbols, on_error=policy)
        if policy == 'collect':
            data, errors = data
            assert list(errors.columns) == COLUMNS and errors.position.tolist() == [1]
            assert errors.kind.tolist() == ['invalid_symbol']
        assert len(client.calls) == 3 and data.code.tolist() == symbols[:1]


@pytest.mark.parametrize('failure,kind', [
    (None, 'no_response'), (TimeoutError(), 'transport'), (ValidationException(), 'request'),
    (ResponseHeaderRecvFails(), 'protocol'), ([{'market': 0}], 'protocol'),
])
def test_raise_batch_positions_are_absolute(failure, kind):
    from mootdx.exceptions import QuoteBatchError

    def reply(batch):
        if len(client.calls) == 1:
            return echo(batch)
        if isinstance(failure, Exception):
            raise failure
        return failure

    client = Quotes(reply)
    with pytest.raises(QuoteBatchError) as exc:
        client.quotes_batch(['000001'] * 5, 2, on_error='raise')
    err = exc.value
    assert len(client.calls) == 2 and len(err.errors) == 1
    assert all(err.errors[0][k] is None for k in COLUMNS[:4])
    assert err.errors[0]['kind'] == kind and kind in str(err)
    assert err.batch_positions == (2, 3) and '(2, 3)' in str(err)


@pytest.mark.parametrize('returned', [0, 1])
def test_raise_missing_is_still_item_specific(returned):
    from mootdx.exceptions import QuoteBatchError

    client = Quotes(lambda batch: echo(batch[:returned]))
    with pytest.raises(QuoteBatchError) as exc:
        client.quotes_batch(['000001'] * 2, on_error='raise')
    err = exc.value
    assert err.errors[0]['position'] == returned and err.errors[0]['kind'] == 'missing'
    assert err.batch_positions is None and QuoteBatchError(err.errors).batch_positions is None
    assert len(client.calls) == 1


@pytest.mark.parametrize('wrapped', [False, True])
@pytest.mark.parametrize('size', [1, 2])
@pytest.mark.parametrize('policy', ['collect', 'skip', 'raise', 'legacy'])
def test_quote_decompression_failure(monkeypatch, caplog, wrapped, size, policy):
    import zlib
    from unittest.mock import Mock

    from tdxpy.hq import TdxHq_API

    from mootdx.exceptions import QuoteBatchError

    call = Mock(side_effect=[zlib.error('broken stream'), echo([[1, '600036']])])
    client = Quotes(call)
    if wrapped:
        client.client = TdxHq_API(raise_exception=True, auto_retry=False)
        monkeypatch.setattr('tdxpy.hq.GetSecurityQuotesCmd.call_api', call)
    symbols = ['000001'] * size + ['600036']
    if policy == 'legacy':
        with pytest.raises(TdxFunctionCallError if wrapped else zlib.error):
            client.quotes_batch(symbols, size, on_error=policy)
        assert call.call_count == 1
    elif policy == 'raise':
        with pytest.raises(QuoteBatchError) as exc:
            client.quotes_batch(symbols, size, on_error=policy)
        assert call.call_count == 1 and exc.value.errors[0]['kind'] == 'protocol'
        assert exc.value.errors[0]['position'] == (0 if size == 1 else None)
        assert exc.value.batch_positions == (None if size == 1 else (0, 1))
    else:
        data = client.quotes_batch(symbols, size, on_error=policy)
        if policy == 'collect':
            data, errors = data
            assert errors.position.tolist() == list(range(size)) and errors.kind.tolist() == ['protocol'] * size
        else:
            assert 'protocol' in caplog.text
        assert call.call_count == 2 and data.code.tolist() == ['600036']
