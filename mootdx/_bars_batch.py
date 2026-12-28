"""Per-position collection for ordinary, unadjusted security bars."""

import re
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from math import isfinite
from numbers import Real
from struct import error as StructError
from zlib import error as ZlibError

from pandas import DataFrame
from tdxpy.exceptions import TdxFunctionCallError, ValidationException
from tdxpy.parser.base import ResponseHeaderRecvFails, SendRequestPkgFails

from mootdx._pagination import TRANSPORT_ERRORS, is_transport
from mootdx.exceptions import PaginationError
from mootdx.utils import FREQUENCY, get_frequency


_PAGE_REASONS = {'transport', 'deadline', 'no_response', 'invalid_response', 'max_pages', 'offset_limit'}
_CODEC_ERRORS = (StructError, UnicodeError, ZlibError)
_PROTOCOL = (ResponseHeaderRecvFails,) + _CODEC_ERRORS
_REQUEST = (ValidationException, SendRequestPkgFails)


def _integer(value, low=0, high=None):
    return isinstance(value, int) and not isinstance(value, bool) and value >= low and (high is None or value <= high)


def _validate_options(owner, frequency, page_size, max_pages, sort, max_workers, max_retries, total_timeout):
    if not (_integer(frequency, 0, len(FREQUENCY) - 1) or isinstance(frequency, str) and frequency in FREQUENCY):
        raise ValueError('unknown frequency')
    if not _integer(page_size, 1) or max_pages is not None and not _integer(max_pages, 1):
        raise ValueError('page_size and max_pages must be positive integers (max_pages may be None)')
    if not isinstance(sort, bool) or not _integer(max_workers, 1, 16):
        raise ValueError('sort must be boolean and max_workers must be an integer from 1 to 16')
    if max_retries is None:
        max_retries = 2 if getattr(owner.client, 'auto_retry', False) else 0
    if not _integer(max_retries):
        raise ValueError('max_retries must be a non-negative integer')
    if total_timeout is None:
        total_timeout = max(60, 3 * (owner.timeout or 15))
    if isinstance(total_timeout, bool) or not isinstance(total_timeout, Real):
        raise ValueError('total_timeout must be positive and finite')
    try:
        total_timeout = float(total_timeout)
    except OverflowError as exc:
        raise ValueError('total_timeout is too large') from exc
    if not isfinite(total_timeout) or total_timeout <= 0:
        raise ValueError('total_timeout must be positive and finite')
    return dict(frequency=get_frequency(frequency), page_size=owner._page_size(page_size), max_pages=max_pages,
                sort=sort, max_retries=max_retries, total_timeout=total_timeout)


def _error(kind, start=None, attempt=None):
    return dict(kind=kind, start=start, attempt=attempt)


def _prepare_items(symbols):
    if isinstance(symbols, str):
        symbols = [symbols]
    elif not isinstance(symbols, list):
        raise ValueError('symbols must be a string or list')
    results = []
    for pos, symbol in enumerate(list(symbols)):
        valid = isinstance(symbol, str) and re.fullmatch('[0-9]{6}', symbol)
        results.append(dict(position=pos, symbol=symbol, data=None, error=None if valid else _error('invalid_symbol')))
    return results


class _ReadFailure(Exception):
    def __init__(self, detail):
        super().__init__(detail['kind'])
        self.detail = detail


def read_request(reader, *args, wire=True, **kwargs):
    """Bare codec errors identify protocol failures only at the wire boundary."""
    try:
        return reader(*args, **kwargs)
    except PaginationError as exc:
        if exc.reason not in _PAGE_REASONS:
            raise
        raise _ReadFailure(_error(exc.reason, exc.start, exc.attempt)) from exc
    except TRANSPORT_ERRORS + _PROTOCOL + _REQUEST + (TdxFunctionCallError,) as exc:
        cause = exc.original_exception if isinstance(exc, TdxFunctionCallError) else exc
        if is_transport(exc):
            kind = 'transport'
        elif not wire and isinstance(exc, _CODEC_ERRORS):
            # Custom bars_all includes post-processing; its raw codec errors are ambiguous.
            raise
        elif isinstance(cause, _PROTOCOL):
            kind = 'protocol'
        elif isinstance(cause, _REQUEST) or cause is None:
            kind = 'request'
        else:
            raise
        raise _ReadFailure(_error(kind)) from exc


def read_override(reader, **options):
    """Snapshot a possibly reusable custom frame before the next position is read."""
    data = read_request(reader, wire=False, **options)
    if not isinstance(data, DataFrame):
        raise TypeError('bars reader must return a pandas DataFrame')
    return data.copy(deep=True)


def _read_one(reader, symbol, options):
    try:
        data = reader(symbol=symbol, **options)
    except _ReadFailure as exc:
        return None, exc.detail
    if not isinstance(data, DataFrame):
        raise TypeError('bars reader must return a pandas DataFrame')
    return data, None


def run_bars_batch(owner, symbols, reader, parallel, frequency, page_size, max_pages, sort,
                   max_workers, max_retries, total_timeout):
    options = _validate_options(owner, frequency, page_size, max_pages, sort, max_workers, max_retries, total_timeout)
    results = _prepare_items(symbols)
    items = (item for item in results if item['error'] is None)
    width = min(max_workers, sum(item['error'] is None for item in results)) if parallel else 1
    if width <= 1:
        for item in items:
            item['data'], item['error'] = _read_one(reader, item['symbol'], options)
        return results

    pending = {}
    with ThreadPoolExecutor(max_workers=width) as pool:
        try:
            while True:
                while len(pending) < width:
                    item = next(items, None)
                    if item is None:
                        break
                    future = pool.submit(_read_one, reader, item['symbol'], options)
                    pending[future] = item
                if not pending:
                    break
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in sorted(done, key=lambda f: pending[f]['position']):
                    item = pending.pop(future)
                    item['data'], item['error'] = future.result()
        finally:
            for future in pending:
                future.cancel()
    return results
