import pytest

from mootdx.cache import TTLCache
from mootdx.f10 import F10Client
from mootdx.quotes import StdQuotes


class FakeQuotes:
    def __init__(self):
        self.category_calls = 0
        self.content_calls = []

    def F10C(self, symbol):  # noqa: N802
        self.category_calls += 1
        return [
            {'name': '公司概况', 'filename': '001.txt', 'start': 0, 'length': 10},
            {'name': '核心题材', 'filename': '001.txt', 'start': 10, 'length': 10},
            {'name': '财务分析', 'filename': '001.txt', 'start': 20, 'length': 10},
        ]

    def F10(self, symbol, name):  # noqa: N802
        self.content_calls.append(name)
        return f'{name}内容'


def test_f10_catalog_sections_and_alias_helpers():
    quotes = FakeQuotes()
    client = F10Client(quotes)

    assert client.catalog('1')['section'].tolist() == ['公司概况', '核心题材', '财务分析']
    assert client.profile('000001')['content'].tolist() == ['公司概况内容']
    assert client.topics('000001')['section'].tolist() == ['核心题材']
    assert client.financials('000001')['section'].tolist() == ['财务分析']


def test_f10_sections_cache_and_unknown_section():
    quotes = FakeQuotes()
    client = F10Client(quotes, cache=TTLCache(60))

    first = client.sections('000001', names=['公司概况'])
    second = client.sections('000001', names=['公司概况'])
    assert first.equals(second)
    assert quotes.content_calls == ['公司概况']
    with pytest.raises(ValueError, match='unknown F10'):
        client.section('000001', '不存在')


def test_f10_alias_without_matching_section_returns_fixed_empty_frame():
    client = F10Client(FakeQuotes())
    client.PROFILE_ALIASES = ('未配置栏目',)

    result = client.profile('000001')
    assert result.empty
    assert result.columns.tolist() == ['code', 'section', 'content', 'source', 'fetched_at']


def test_std_quotes_f10_wrapper_uses_structured_client():
    class OfflineQuotes(StdQuotes):
        def __init__(self):
            self.client = None

        def F10C(self, symbol):  # noqa: N802
            return [{'name': '公司概况'}]

        def F10(self, symbol, name):  # noqa: N802
            return '公司概况内容'

    result = OfflineQuotes().f10_profile('000001')
    assert result['section'].tolist() == ['公司概况']


class NativeF10:
    def __init__(self):
        self.calls = []
        self.rows = [dict(name=f'栏目{i}', filename='a.txt', start=i * 10, length=10) for i in range(10)]

    def get_company_info_category(self, market, code):
        self.calls.append('catalog')
        return self.rows

    def get_company_info_content(self, market, code, filename, start, length):
        assert (market, code, filename, length) == (0, '000001', 'a.txt', 10)
        self.calls.append(start)
        return str(start)


@pytest.fixture
def native_f10():
    quotes = StdQuotes.__new__(StdQuotes)
    quotes.client = NativeF10()
    return quotes


def test_single_catalog_ten_contents_and_cache_expiry(native_f10, monkeypatch):
    clock = [1.0]
    monkeypatch.setattr('mootdx.cache.timed.time.monotonic', lambda: clock[0])
    client = native_f10.f10_client(cache=TTLCache(), ttl=5)
    first = client.sections('000001')
    expected = ['catalog'] + list(range(0, 100, 10))
    assert native_f10.client.calls == expected
    first.loc[0, 'content'] = 'changed'
    assert client.sections('000001').content.tolist() == [str(i) for i in expected[1:]]
    assert native_f10.client.calls == expected
    clock[0] += 5
    client.sections('000001')
    assert native_f10.client.calls == expected * 2


def test_alias_duplicates_and_first_match(native_f10):
    source = native_f10.client
    source.rows[1]['name'] = source.rows[2]['name'] = '公司概况'
    assert native_f10.f10_profile('000001').content.tolist() == ['10', '10']
    assert source.calls == ['catalog', 10, 10]
    selected = native_f10.f10_sections('000001', ['栏目3', '公司概况', '栏目3'])
    assert selected.content.tolist() == ['30', '10', '30']
    assert source.calls[3:] == ['catalog', 30, 10, 30]


def test_unknown_before_body_and_empty_catalog(native_f10):
    with pytest.raises(ValueError, match='unknown F10'):
        native_f10.f10_sections('000001', ['栏目1', '不存在'])
    assert native_f10.client.calls == ['catalog']
    native_f10.client.rows = []
    data = native_f10.f10_sections('000001')
    assert data.empty and list(data) == ['code', 'section', 'content', 'source', 'fetched_at']
    assert native_f10.client.calls == ['catalog', 'catalog']


def test_f10_respects_override_even_with_metadata(native_f10):
    native_f10.F10 = lambda symbol, name: 'custom'
    assert native_f10.f10_sections('000001', '栏目1').content.tolist() == ['custom']
    assert native_f10.client.calls == ['catalog']


def test_f10_respects_catalog_override(native_f10):
    native_f10.F10C = lambda symbol: [dict(name='栏目1', filename='wrong', start=99, length=1)]
    assert native_f10.f10_sections('000001').content.tolist() == ['10']
    assert native_f10.client.calls == ['catalog', 10]


def test_metadata_missing_uses_legacy_body(native_f10):
    source = native_f10.client
    original = source.get_company_info_category

    def partial(market, code):
        if source.calls:
            return original(market, code)
        source.calls.append('partial')
        return [{'name': '栏目1'}]

    source.get_company_info_category = partial
    assert native_f10.f10_sections('000001').content.tolist() == ['10']
    assert source.calls == ['partial', 'catalog', 10]


def test_read_failure_never_retries_via_fallback(native_f10):
    def fail(**kwargs):
        native_f10.client.calls.append('failed')
        raise TimeoutError()

    native_f10.client.get_company_info_content = fail
    with pytest.raises(TimeoutError):
        native_f10.f10_sections('000001', '栏目1')
    assert native_f10.client.calls == ['catalog', 'failed']
