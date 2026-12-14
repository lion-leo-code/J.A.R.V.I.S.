"""start-up stays cheap: nothing expensive is built until it is needed."""

import httpx

from jarvis.core.lazyhttp import LazyClient
from jarvis.core.secrets import MemoryStore
from jarvis.google.api import GoogleApi
from jarvis.google.auth import GoogleAuth
from jarvis.maps.geo import Maps


def test_a_lazy_client_is_built_once_on_first_use():
    made = []

    def factory():
        made.append(1)
        return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="ok")))

    lazy = LazyClient(factory)
    assert made == [] and not lazy.built
    assert lazy.get("https://example.test/").text == "ok" and lazy.get("https://example.test/").text == "ok"
    assert made == [1] and lazy.built


def test_closing_an_unused_lazy_client_builds_nothing():
    made = []
    lazy = LazyClient(lambda: made.append(1))  # type: ignore[arg-type,return-value]
    lazy.close()
    assert made == []


def test_google_and_maps_do_not_build_http_clients_at_start(tmp_path):
    auth = GoogleAuth(MemoryStore(), tmp_path / "client.json")
    api, maps = GoogleApi(auth), Maps()
    for owner in (auth, api, maps):
        assert isinstance(owner._http, LazyClient) and not owner._http.built


def test_the_application_builds_no_http_client_for_google_or_maps(qapp, tmp_path, monkeypatch):
    from jarvis.app import Application
    from test_commands import FakeHardware

    monkeypatch.setenv("JARVIS_HOME", str(tmp_path))
    app = Application(qapp, mock=True, hardware=FakeHardware(), secrets=MemoryStore())
    try:
        assert not app.google._http.built
    finally:
        app.shutdown()
        app.window.close()


def test_font_lookups_are_cached(qapp):
    from jarvis.ui import fonts

    fonts.load_fonts()
    fonts.make_font("body", 14)
    assert fonts._installed is not None
    cached = fonts._installed
    fonts.make_font("display", 20, 500)
    assert fonts._installed is cached
    fonts.load_fonts()  # loading again resets the cache so new fonts are seen
    assert fonts._installed is None
