"""Collect complete rounds without mutating the caller's connection."""

from collections.abc import Mapping
from contextlib import suppress
from math import isfinite
from numbers import Real
from socket import timeout as SocketTimeout
from time import monotonic

from pandas import DataFrame, notna
from pandas.api.types import is_scalar
from tdxpy.exceptions import TdxConnectionError, TdxFunctionCallError
from tdxpy.parser.base import ResponseRecvFails

from mootdx.exceptions import PaginationError


TRANSPORT_ERRORS = (TimeoutError, SocketTimeout, ConnectionError, TdxConnectionError, ResponseRecvFails)


BAR_FIELDS = ('open', 'high', 'low', 'close', 'price', 'vol', 'volume', 'amount')


def _present(value):
    return is_scalar(value) and notna(value) and (not isinstance(value, str) or bool(value.strip()))


def _bar_records(page, time_key):
    """Return row records or None. Never feed column labels to the formatter."""
    if isinstance(page, DataFrame):
        if not len(page.columns) or not page.columns.is_unique:
            return None
        page = page.to_dict(orient='records')
    for row in page:
        if not isinstance(row, Mapping):
            return None
        # to_data uses date in preference to datetime for the final index.
        key = 'date' if 'date' in row else 'datetime'
        if time_key is not None and key != time_key:
            return None
        time_key = key
        if not _present(row.get(key)):
            return None
        if key == 'date' and 'datetime' in row and not _present(row['datetime']):
            return None
        if not any(_present(row[k]) for k in BAR_FIELDS if k in row):
            return None
    return page


def is_transport(error):
    if isinstance(error, TdxFunctionCallError):
        error = error.original_exception
    return isinstance(error, TRANSPORT_ERRORS)


def _disconnect(client):
    # tdxpy clears client.client in finally, even if shutdown failed before close.
    sock = getattr(client, 'client', None)
    try:
        client.disconnect()
    except (OSError, TdxConnectionError):
        if sock is None or sock is client:
            return
        if getattr(sock, '_closed', False) is True or getattr(sock, 'closed', False) is True:
            return
        with suppress(OSError, TdxConnectionError):
            sock.close()


def read_pages(operation, symbol, fetch, *, client, page_size, max_pages, max_retries, total_timeout,
               timeout, server, factory):
    if max_retries is None:
        max_retries = 2 if getattr(client, 'auto_retry', False) else 0
    if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
        raise ValueError('max_retries must be a non-negative integer')
    timeout = timeout or 15
    if total_timeout is None:
        total_timeout = max(60, 3 * timeout)
    if (isinstance(total_timeout, bool) or not isinstance(total_timeout, Real)
            or not isfinite(total_timeout) or total_timeout <= 0):
        raise ValueError('total_timeout must be positive and finite')
    if max_pages is not None and max_pages <= 0:
        raise RuntimeError(f'{operation} reached max_pages before the server returned a short page')
    deadline = monotonic() + total_timeout
    attempts = 1 + max_retries if factory else 1

    def remaining():
        left = deadline - monotonic()
        if left <= 0:
            raise PaginationError(operation, symbol, start, attempt, 'deadline')
        return min(timeout, left)

    for attempt in range(1, attempts + 1):
        pages = []
        time_key = None
        start = 0
        remaining()
        conn = factory() if factory else client
        try:
            if factory:
                ip, port = server
                if not conn.connect(ip, int(port), time_out=remaining()):
                    raise TdxConnectionError('connect failed')
                remaining()
            while max_pages is None or len(pages) < max_pages:
                if operation == 'bars_batch' and start > 65535:
                    raise PaginationError(operation, symbol, start, attempt, 'offset_limit')
                limit = remaining()
                if factory:
                    conn.client.settimeout(limit)
                page = fetch(conn, start)
                remaining()
                if page is None:
                    raise PaginationError(operation, symbol, start, attempt, 'no_response')
                if not isinstance(page, (list, tuple, DataFrame)):
                    raise PaginationError(operation, symbol, start, attempt, 'invalid_response')
                if len(page):
                    if operation in ('bars_batch', 'bars_all', 'index_bars_all'):
                        page = _bar_records(page, time_key)
                        if page is None:
                            raise PaginationError(operation, symbol, start, attempt, 'invalid_response')
                        time_key = 'date' if 'date' in page[0] else 'datetime'
                    pages.append(page)
                if len(page) < page_size:
                    break
                start += page_size
            else:
                if operation == 'bars_batch':
                    raise PaginationError(operation, symbol, start, attempt, 'max_pages')
                raise RuntimeError(f'{operation} reached max_pages before the server returned a short page')
        except TRANSPORT_ERRORS + (TdxFunctionCallError,) as error:
            if not is_transport(error):
                raise
            remaining()
            if attempt == attempts:
                raise PaginationError(operation, symbol, start, attempt, 'transport') from error
            continue
        finally:
            if factory:
                _disconnect(conn)
        remaining()
        return pages
