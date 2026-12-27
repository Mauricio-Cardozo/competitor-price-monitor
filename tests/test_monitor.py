import json
from pathlib import Path

import pytest
import requests

import monitor

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text())


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


def fake_get(routes):
    """routes: {url substring: FakeResponse}; anything else is a 404."""
    def get(self, url, **kwargs):
        assert kwargs.get("timeout") == 20
        for fragment, response in routes.items():
            if fragment in url:
                return response
        return FakeResponse(404)
    return get


@pytest.fixture
def client():
    return monitor.Client(delay=0, sleep=lambda s: None)


# ------------------------------------------------------------------ parsers

def test_parse_shopify_one_row_per_variant():
    rows = monitor.parse_shopify(load("shopify_products.json"), "acme.com", scraped_at="t")
    assert len(rows) == 3
    assert set(rows[0]) == set(monitor.COLUMNS) - {"full_catalog"}


def test_parse_shopify_names_prices_and_urls():
    rows = monitor.parse_shopify(load("shopify_products.json"), "acme.com", scraped_at="t")
    assert rows[0]["name"] == "Wool Runner - 8"
    assert rows[2]["name"] == "Gift Card"  # Default Title: no suffix
    assert rows[0]["price"] == 98.0 and isinstance(rows[0]["price"], float)
    assert rows[0]["compare_at_price"] == 120.0
    assert rows[1]["compare_at_price"] == ""
    assert rows[0]["url"] == "https://acme.com/products/wool-runner"
    assert rows[0]["variant_id"] == 2001 and rows[0]["sku"] == "WR-8"
    assert rows[0]["in_stock"] is True and rows[1]["in_stock"] is False
    assert rows[0]["platform"] == "shopify" and rows[0]["currency"] == ""


def test_parse_woocommerce_converts_minor_units():
    rows = monitor.parse_woocommerce(load("woo_products.json"), "shop.example.com", scraped_at="t")
    assert len(rows) == 2
    assert rows[0]["price"] == 19.99
    assert rows[0]["compare_at_price"] == 24.99
    assert rows[1]["compare_at_price"] == ""  # regular == price
    assert rows[0]["currency"] == "USD" and rows[0]["variant_id"] == ""
    assert rows[0]["url"] == "https://shop.example.com/product/ceramic-mug/"
    assert rows[1]["in_stock"] is False


def test_parse_woocommerce_other_minor_unit():
    data = [{"id": 1, "name": "X", "prices": {"price": "1999", "regular_price": "1999", "currency_code": "JPY", "currency_minor_unit": 0}}]
    assert monitor.parse_woocommerce(data, "s")[0]["price"] == 1999


# ------------------------------------------------------------------ helpers

def test_normalize_base_and_domain():
    assert monitor.normalize_base("Www.Allbirds.com/collections/x") == "https://www.allbirds.com"
    assert monitor.store_domain("https://www.allbirds.com") == "allbirds.com"


def test_read_stores_file(tmp_path):
    f = tmp_path / "stores.txt"
    f.write_text("# comment\nhttps://a.com\n\nhttps://b.com  # inline\n")
    assert monitor.read_stores_file(f) == ["https://a.com", "https://b.com"]


# --------------------------------------------------------- detect_platform

def test_detect_shopify(monkeypatch, client):
    monkeypatch.setattr(requests.Session, "get", fake_get({"/products.json": FakeResponse(200, {"products": []})}))
    assert monitor.detect_platform("https://s.com", client) == "shopify"


def test_detect_woocommerce(monkeypatch, client):
    monkeypatch.setattr(requests.Session, "get", fake_get({"/wc/store/v1/products": FakeResponse(200, [])}))
    assert monitor.detect_platform("https://s.com", client) == "woocommerce"


def test_detect_unsupported(monkeypatch, client):
    monkeypatch.setattr(requests.Session, "get", fake_get({}))
    assert monitor.detect_platform("https://s.com", client) == "unsupported"


def test_detect_ignores_html_200(monkeypatch, client):
    monkeypatch.setattr(requests.Session, "get", fake_get({"/products.json": FakeResponse(200, None, "<html>")}))
    assert monitor.detect_platform("https://s.com", client) == "unsupported"


# ---------------------------------------------------- robots, retries, delay

def test_robots_disallow_raises(monkeypatch, client):
    robots = FakeResponse(200, text="User-agent: *\nDisallow: /products.json\n")
    monkeypatch.setattr(requests.Session, "get", fake_get({"/robots.txt": robots, "/products.json": FakeResponse(200, {"products": []})}))
    with pytest.raises(monitor.RobotsDisallowed):
        monitor.detect_platform("https://s.com", client)


def test_robots_allows_by_default(monkeypatch, client):
    monkeypatch.setattr(requests.Session, "get", fake_get({"/robots.txt": FakeResponse(404)}))
    assert client.allowed("https://s.com/products.json?limit=1")


def test_retries_on_429_then_succeeds(monkeypatch):
    waits, calls = [], []
    client = monitor.Client(delay=0, sleep=waits.append)

    def get(self, url, **kwargs):
        calls.append(url)
        return FakeResponse(429) if len(calls) < 3 else FakeResponse(200, {"ok": 1})

    monkeypatch.setattr(requests.Session, "get", get)
    assert client.get("https://s.com/x").status_code == 200
    assert len(calls) == 3
    assert waits == [2, 4]  # growing wait


def test_gives_up_after_max_retries(monkeypatch):
    calls = []
    client = monitor.Client(delay=0, sleep=lambda s: None)
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **kw: calls.append(url) or FakeResponse(503))
    assert client.get("https://s.com/x").status_code == 503
    assert len(calls) == monitor.MAX_RETRIES + 1


def test_user_agent_is_honest(client):
    assert client.session.headers["User-Agent"].startswith("CompetitorPriceMonitor/1.0")


# ------------------------------------------------------------- pagination

class StubClient:
    def __init__(self, pages):
        self.pages, self.urls = pages, []

    def get_json(self, url):
        self.urls.append(url)
        page = int(url.rsplit("page=", 1)[1])
        return self.pages[page - 1] if page <= len(self.pages) else {"products": []}


def test_fetch_shopify_paginates_until_empty():
    product = lambda i: {"id": i, "variants": []}
    stub = StubClient([{"products": [product(1), product(2)]}, {"products": [product(3)]}])
    data, full = monitor.fetch_shopify("https://s.com", stub, limit=200)
    assert full
    assert [p["id"] for p in data["products"]] == [1, 2, 3]
    assert "limit=200&page=1" in stub.urls[0]


def test_fetch_shopify_respects_limit():
    product = lambda i: {"id": i, "variants": []}
    stub = StubClient([{"products": [product(i) for i in range(5)]}, {"products": [product(i) for i in range(5, 10)]}])
    data, full = monitor.fetch_shopify("https://s.com", stub, limit=3)
    assert len(data["products"]) == 3 and not full
    assert len(stub.urls) == 1


def test_failed_page_is_not_a_full_catalog(capsys):
    stub = StubClient([{"products": [{"id": 1, "variants": []}]}, None])
    data, full = monitor.fetch_shopify("https://s.com", stub, limit=200)
    assert len(data["products"]) == 1 and not full
    assert "page 2" in capsys.readouterr().err


def test_scrape_store_marks_full_catalog(monkeypatch, client):
    pages = {"page=1": FakeResponse(200, load("woo_products.json")), "page=2": FakeResponse(200, []),
             "per_page=1": FakeResponse(200, [])}
    monkeypatch.setattr(requests.Session, "get", fake_get(pages))
    platform, rows = monitor.scrape_store("https://s.com", client, limit=50)
    assert platform == "woocommerce"
    assert [r["full_catalog"] for r in rows] == [True, True]


def test_html_entities_in_names_are_decoded():
    woo = monitor.parse_woocommerce([{"id": 1, "name": "Father&#8217;s Day &#038; more"}], "s")
    shopify = monitor.parse_shopify({"products": [{"title": "Salt &amp; Pepper", "variants": [{}]}]}, "s")
    assert (woo[0]["name"], shopify[0]["name"]) == ("Father’s Day & more", "Salt & Pepper")
