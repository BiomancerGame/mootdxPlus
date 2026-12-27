"""Record routing and branch selection, without asserting a product or pricing rule."""

import pandas as pd
import pytest

from mootdx.tools import reversion
from mootdx.utils import adjust, get_stock_market


@pytest.mark.parametrize('method', ['qfq', 'hfq'])
@pytest.mark.parametrize('code,market,uses_etf_step', [
    ('159915', 'sz', True),
    ('160706', 'sz', True),  # LOF label in szm.tnf
    ('501018', 'sh', True),  # LOF label in shm.tnf
    ('510300', 'sh', True),
    ('520000', 'sh', False),  # candidate only; absent from local directory
    ('560000', 'sh', False),
    ('588000', 'sh', False),
    ('180101', 'sz', False),  # REIT label
    ('600036', 'sh', False),
])
def test_current_adjustment_dispatch(monkeypatch, code, market, uses_etf_step, method):
    assert get_stock_market(code, string=True) == market
    calls = []
    raw = pd.DataFrame({'close': [10.]})
    events = pd.DataFrame({'date': ['2021-05-14'], 'category': [11]})

    def etf(data, xdxr, adjust):
        assert xdxr is events
        calls.append(('etf', adjust))
        return data

    def factor(symbol, raw, method):
        assert symbol == code
        calls.append(('factor', method))
        return raw

    monkeypatch.setattr(adjust, 'get_xdxr', lambda symbol: events)
    monkeypatch.setattr(reversion, 'etf_reversion', etf)
    monkeypatch.setattr(reversion, 'factor_reversion', factor)
    assert adjust.to_adjust(raw, symbol=code, adjust=method) is raw
    assert calls == ([('etf', method)] if uses_etf_step else []) + [('factor', method)]
