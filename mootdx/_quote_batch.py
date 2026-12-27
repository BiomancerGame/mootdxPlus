"""Bounded isolation for quote batches; never infer bad symbols from missing rows."""

import re
from collections import Counter, defaultdict, deque
from collections.abc import Mapping
from struct import error as StructError
from typing import NamedTuple, Optional
from zlib import error as ZlibError

import pandas as pd
from tdxpy.exceptions import TdxFunctionCallError, ValidationException
from tdxpy.parser.base import ResponseHeaderRecvFails, SendRequestPkgFails

from mootdx._pagination import TRANSPORT_ERRORS, is_transport
from mootdx.exceptions import QuoteBatchError
from mootdx.logger import logger
from mootdx.utils import get_stock_market, get_stock_markets


COLUMNS = ['position', 'symbol', 'market', 'code', 'kind', 'message']
MESSAGES = {
    'invalid_symbol': 'Invalid security symbol',
    'unsupported_market': 'Market not supported by this endpoint',
    'missing': 'Requested quote missing from response',
    'no_response': 'No response',
    'protocol': 'Invalid quote response',
    'transport': 'Connection failed',
    'request': 'Quote request failed',
}
PROTOCOL_ERRORS = (ResponseHeaderRecvFails, StructError, UnicodeError, ZlibError)
REQUEST_ERRORS = (ValidationException, TdxFunctionCallError, SendRequestPkgFails)


class _Item(NamedTuple):
    position: int
    symbol: object
    market: Optional[int] = None
    code: Optional[str] = None

    def failure(self, kind):
        return dict(self._asdict(), kind=kind, message=MESSAGES[kind])


def validate_policy(policy, derived=False):
    if policy not in ('legacy', 'raise', 'skip', 'collect'):
        raise ValueError('on_error must be legacy, raise, skip or collect')
    if derived and policy == 'collect':
        raise ValueError("use quotes_batch with on_error='collect'")


def _parse(position, symbol):
    if not isinstance(symbol, str) or not re.fullmatch(r'(?:sh|sz)?[0-9]{6}', symbol, re.I | re.ASCII):
        return _Item(position, symbol), 'invalid_symbol'
    market = get_stock_market(symbol.lower())
    return _Item(position, symbol, market, symbol[-6:]), None if market in (0, 1) else 'unsupported_market'


def _request(client, items, isolate):
    """Yield disjoint leaves. A split always creates exactly two nonempty children."""
    try:
        rows = client.get_security_quotes([[item.market, item.code] for item in items])
    except TRANSPORT_ERRORS + PROTOCOL_ERRORS + REQUEST_ERRORS as exc:
        cause = exc.original_exception if isinstance(exc, TdxFunctionCallError) else exc
        # tdxpy also wraps decoder ValueError in ValidationException. Require a
        # field-specific diagnostic from the provider, not a generic message.
        if isinstance(cause, ValidationException) and getattr(cause, 'field', None) in ('code', 'symbol'):
            if isolate and len(items) > 1:
                middle = len(items) // 2
                yield from _request(client, items[:middle], isolate)
                yield from _request(client, items[middle:], isolate)
                return
            kind = 'invalid_symbol' if len(items) == 1 else 'request'
        elif is_transport(exc):
            kind = 'transport'
        elif isinstance(cause, PROTOCOL_ERRORS):
            kind = 'protocol'
        elif cause is None or isinstance(cause, REQUEST_ERRORS):
            kind = 'request'
        else:
            raise
        yield items, None, kind
    else:
        yield items, rows, 'no_response' if rows is None else None


def _match(items, rows):
    queues = defaultdict(deque)
    for item in items:
        queues[item.market, item.code].append(item.position)
    matched = {}
    if not isinstance(rows, (list, tuple)):
        return None
    for row in rows:
        if not isinstance(row, Mapping):
            return None
        market, code = row.get('market'), row.get('code')
        if type(market) is not int or not isinstance(code, str) or not queues.get((market, code)):
            return None
        matched[queues[market, code].popleft()] = row
    return matched


def checked_quotes(client, symbols, size, policy):
    success, errors = [], []

    def fail(item, kind):
        record = item.failure(kind)
        if policy == 'raise':
            raise QuoteBatchError([record])
        errors.append(record)

    for start in range(0, len(symbols), size):
        batch = []
        for pos, symbol in enumerate(symbols[start:start + size], start):
            item, kind = _parse(pos, symbol)
            if kind:
                fail(item, kind)
            else:
                batch.append(item)
        if not batch:
            continue
        for items, rows, kind in _request(client, batch, policy != 'raise'):
            matched = None if kind else _match(items, rows)
            if matched is None and policy == 'raise' and len(items) > 1:
                # A failed request identifies the batch, not its first security.
                kind = kind or 'protocol'
                record = dict(position=None, symbol=None, market=None, code=None, kind=kind, message=MESSAGES[kind])
                raise QuoteBatchError([record], batch_positions=tuple(item.position for item in items))
            for item in items:
                if matched is None:
                    fail(item, kind or 'protocol')
                elif item.position not in matched:
                    fail(item, 'missing')
                else:
                    success.append(matched[item.position])
    if errors and policy == 'skip':
        logger.warning('quotes_batch skipped: %s', dict(Counter(e['kind'] for e in errors)))
    if policy == 'collect':
        errors.sort(key=lambda error: error['position'])
        return success, pd.DataFrame(errors, columns=COLUMNS)
    return success, None


def legacy_quotes(client, symbols, size):
    """Keep all legacy rows as received, only diagnosing detectable losses."""
    results = []
    issues = Counter()
    for start in range(0, len(symbols), size):
        try:
            markets = get_stock_markets(symbols[start:start + size])
            rows = client.get_security_quotes(markets)
        except ValidationException:
            issues['request'] += 1
            results = []
            break
        if rows is None:
            issues['no_response'] += len(markets)
            continue
        if rows:
            results.extend(rows)
        expected = Counter(map(tuple, markets))
        for row in rows or []:
            if isinstance(row, Mapping) and type(row.get('market')) is int and isinstance(row.get('code'), str):
                expected[row['market'], row['code']] -= 1
        missing = sum(count for count in expected.values() if count > 0)
        if missing:
            issues['missing'] += missing
    if issues:
        logger.warning('quotes_batch legacy: %s', dict(issues))
    return results
