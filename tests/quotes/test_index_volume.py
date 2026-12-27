"""Characterize the wrapper, not the exchange unit of decoded index volumes."""

from pathlib import Path
from struct import Struct

import pandas as pd
import pytest

from mootdx.quotes import StdQuotes


@pytest.mark.parametrize('symbol,market', [('000001', 1), ('399001', 0), ('399006', 0), ('000300', 1)])
@pytest.mark.parametrize('frequency,category', [('day', 9), ('week', 5), ('5m', 0), ('30m', 2)])
def test_index_page_and_full_preserve_decoded_values(symbol, market, frequency, category):
    rows = [dict(datetime='2021-05-14 15:00', vol=123.5, amount=98.25),
            dict(datetime='2021-05-07 15:00', vol=0, amount=0)]

    class Source:
        def get_index_bars(self, freq, exchange, code, start, count):
            assert (freq, exchange, code) == (category, market, symbol)
            return rows[start:start + count]

    quotes = StdQuotes.__new__(StdQuotes)
    quotes.client = Source()
    single = quotes.index_bars(symbol, frequency)
    full = quotes.index_bars_all(symbol, frequency, page_size=1, sort=False)
    pd.testing.assert_frame_equal(single, full)
    assert full.vol.tolist() == full.volume.tolist() == [123.5, 0]
    assert full.amount.tolist() == [98.25, 0]


def test_local_sh_index_daily_reference_only():
    path = Path(__file__).parents[1] / 'fixtures/vipdoc/sh/lday/sh000001.day'
    record = Struct('<IIIIIfII')
    raw = path.read_bytes()
    assert len(raw) % record.size == 0
    sample = next(r for r in record.iter_unpack(raw) if r[0] == 20210514)
    assert sample[5:7] == (411116929024.0, 336982309)
