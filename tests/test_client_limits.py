"""The real HTTP client against a small server on this machine."""
import asyncio
import http.server
import threading

import httpx
import pytest

import fetcher


@pytest.fixture()
def server():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/big":
                self.send_response(200)
                self.end_headers()
                try:
                    for _ in range(40):
                        self.wfile.write(b"x" * 500_000)
                except OSError:
                    pass
            else:
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"hello")

        def log_message(self, *_):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def _get(monkeypatch, url, **kw):
    async def go():
        monkeypatch.setattr(fetcher, "_client", None)
        c = fetcher.client()
        try:
            return await c.get(url, **kw)
        finally:
            await c.aclose()
            monkeypatch.setattr(fetcher, "_client", None)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    return asyncio.run(go())


def test_pages_have_a_size_limit(monkeypatch, server):
    assert _get(monkeypatch, server + "/small").text == "hello"
    with pytest.raises(fetcher.TooLarge) as e:
        _get(monkeypatch, server + "/big")
    assert fetcher.explain(exc=e.value) == "the page is too large"
    assert len(_get(monkeypatch, server + "/big", extensions={"large": True}).content) == 20_000_000


def test_a_store_cannot_redirect_into_the_local_network():
    def answer(status, url, to=None):
        r = httpx.Response(status, request=httpx.Request("GET", url), headers={"location": to} if to else {}, content=b"")
        r.next_request = httpx.Request("GET", to) if to else None
        return r
    for to in ("http://127.0.0.1/", "http://192.168.1.1/admin", "http://localhost:81/", "http://[::1]/", "http://169.254.169.254/x", "http://nas.local/"):
        with pytest.raises(httpx.ConnectError):
            asyncio.run(fetcher._check_response(answer(302, "https://store.ro/s", to)))
    asyncio.run(fetcher._check_response(answer(302, "https://store.ro/s", "https://www.store.ro/s")))
    asyncio.run(fetcher._check_response(answer(302, "http://192.168.1.5/s", "http://192.168.1.5/t")))  # the user's own shop at home


def test_a_cancelled_wait_gives_the_place_back():
    async def go():
        settings = {"per_host_concurrency": 1, "per_host_interval": 5}
        (await fetcher._polite_slot("cancel.ro", settings)).release()
        t = asyncio.ensure_future(fetcher._polite_slot("cancel.ro", settings))
        await asyncio.sleep(0.05)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        assert not fetcher._host_sem["cancel.ro"].locked()
    asyncio.run(go())
