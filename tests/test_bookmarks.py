from rkllm.bookmarks import BookmarkStore
from rkllm.bookmarks import normalize_bookmark_tags
from rkllm.bookmarks import normalize_bookmark_url
from rkllm.config import load_serve_config
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.web_fetch import _SSRFGuardProxy
from rkllm.web_fetch import merge_bookmark_search_results
from rkllm.web_fetch import safe_web_fetch
from rkllm.web_fetch import WebFetchError
from rkllm.web_fetch import WebFetchResult
from rkllm.web_fetch import WebSearchItem
from rkllm.web_fetch import WebSearchResult
from tests.test_server import asgi_request
from tests.test_server import MockStreamingRKLLMLib
import asyncio
import json
import pytest
import socket
import time


def test_bookmark_store_crud_and_persistence(tmp_path):
    bm_dir = tmp_path / "bookmarks"
    store = BookmarkStore(bookmarks_dir=bm_dir, persist_to_disk=True)

    bm1, created = store.upsert(
        url="https://www.vr.fi/en/",
        title="VR Train Timetables",
        description="Finnish railway live train departures and timetables.",
        tags=["vr", "trains", "VR", "finland", "junat"],
    )
    assert created is True
    assert bm1.url == "https://www.vr.fi/en"
    assert bm1.tags == ["vr", "trains", "finland", "junat"]

    # Upserting same canonical URL updates in-place
    bm1_upd, created_again = store.upsert(
        url="https://www.vr.fi/en",
        title="VR Timetables",
        description="Updated description for VR trains.",
        tags="vr, trains, timetable, junat",
    )
    assert created_again is False
    assert bm1_upd.id == bm1.id
    assert bm1_upd.title == "VR Timetables"
    assert store.count() == 1

    # Update by ID
    updated = store.update(bm1.id, title="VR Railway")
    assert updated is not None
    assert updated.title == "VR Railway"

    store.close()

    # Reload from SQLite
    store2 = BookmarkStore(bookmarks_dir=bm_dir, persist_to_disk=True)
    assert store2.count() == 1
    reloaded = store2.get(bm1.id)
    assert reloaded is not None
    assert reloaded.title == "VR Railway"
    assert reloaded.url == "https://www.vr.fi/en"

    assert store2.delete(bm1.id) is True
    assert store2.delete(bm1.id) is False
    assert store2.count() == 0
    store2.close()


def test_bookmark_store_rejects_private_and_invalid_urls(tmp_path):
    store = BookmarkStore(bookmarks_dir=tmp_path / "bm", persist_to_disk=False)
    for bad_url in (
        "",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "http://localhost/admin",
        "http://127.0.0.1/secret",
        "http://192.168.1.1/router",
        "https://user:pass@example.com/",
        "https://example.com:8443/api",
        "https://mybox.local/status",
    ):
        try:
            store.upsert(url=bad_url, title="Bad")
            raise AssertionError(f"Expected WebFetchError for {bad_url!r}")
        except WebFetchError:
            pass
    assert store.count() == 0


def test_bookmark_store_rag_retrieval_ranking(tmp_path):
    store = BookmarkStore(bookmarks_dir=tmp_path / "bm", persist_to_disk=False)
    vr, _ = store.upsert(
        url="https://www.vr.fi/en",
        title="VR Train Timetables",
        description="Finnish railway live train departures, arrivals, schedules, and tickets.",
        tags=["vr", "trains", "junat", "aikataulu", "finland"],
    )
    hsl, _ = store.upsert(
        url="https://reittiopas.hsl.fi",
        title="HSL Journey Planner",
        description="Helsinki metropolitan public transport buses, trams, metro, and commuter trains.",
        tags=["hsl", "helsinki", "reittiopas", "bus", "metro"],
    )
    fmi, _ = store.upsert(
        url="https://en.ilmatieteenlaitos.fi",
        title="FMI Weather Finland",
        description="Finnish Meteorological Institute local weather forecast and warnings.",
        tags=["weather", "sää", "forecast", "fmi", "finland"],
    )

    # English service query
    m1 = store.search("VR train timetable finland")
    assert m1 and m1[0].bookmark.id == vr.id

    # Finnish morphological inflection (junien aikataulut -> junat, aikataulu)
    m2 = store.search("junien aikataulut")
    assert m2 and m2[0].bookmark.id == vr.id

    # Domain / host mention
    m3 = store.search("hsl.fi bus route")
    assert m3 and m3[0].bookmark.id == hsl.id

    # Finnish weather prefix (sääennuste -> sää)
    m4 = store.search("sääennuste")
    assert m4 and m4[0].bookmark.id == fmi.id

    # Unrelated query returns no bookmarks
    assert store.search("quantum chromodynamics gluon lattice") == []


def test_merge_bookmark_search_results_prioritizes_and_deduplicates():
    bm_items = [
        WebSearchItem(
            title="VR Train Timetables",
            url="https://www.vr.fi/en",
            snippet="Live train departures.",
            source="bookmark",
        )
    ]
    live = WebSearchResult(
        query="vr train",
        backend="ddg",
        results=[
            WebSearchItem(
                title="Travel Blog",
                url="https://blog.example.com/trains",
                snippet="Blog post",
            ),
            WebSearchItem(
                title="VR Official",
                url="https://www.vr.fi/en/",
                snippet="Official site",
            ),
        ],
    )
    merged = merge_bookmark_search_results(
        "vr train", bookmark_items=bm_items, live_result=live, max_results=5
    )
    assert merged.backend == "bookmarks+ddg"
    assert len(merged.results) == 2
    assert merged.results[0].url == "https://www.vr.fi/en"
    assert merged.results[0].source == "bookmark"
    assert "[Bookmark] VR Train Timetables" in merged.wrapped_content
    assert "user-saved service hints" in merged.wrapped_content


def test_bookmarks_api_and_web_search_prioritization(tmp_path):
    live_calls: list[str] = []

    def fake_search(query: str, **kwargs):
        live_calls.append(query)
        return WebSearchResult(
            query=query,
            backend="ddg",
            results=[
                WebSearchItem(
                    title="Random Train Wiki",
                    url="https://wiki.example.org/trains",
                    snippet="Generic wiki page",
                ),
                WebSearchItem(
                    title="VR Duplicate",
                    url="https://www.vr.fi/en/",
                    snippet="Duplicate live hit",
                ),
            ],
        )

    fake_llm = MockStreamingRKLLMLib(
        responses=[
            [
                b"<tool_call>\n<function=web_search>\n<parameter=query>VR train timetable</parameter>\n</function>\n</tool_call>"
            ],
            [
                b"<tool_call>\n<function=web_fetch>\n<parameter=url>https://www.vr.fi/en</parameter>\n</function>\n</tool_call>"
            ],
            [b"Next train departs at 14:05."],
        ]
    )

    class _FakeFetchResult:
        def __init__(self, url: str):
            self.url = url

        def to_dict(self):
            return {
                "wrapped_content": f'<untrusted_web_content url="{self.url}">Train 14:05</untrusted_web_content>',
                "rendered_with": "http",
            }

    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        jobs_dir=str(tmp_path / "jobs"),
        bookmarks_dir=str(tmp_path / "bookmarks"),
        enable_web_search=True,
        enable_web_fetch=True,
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake_llm)

    async def scenario(app):
        harness = {"X-RKLLM-Harness-Token": app.state.harness_token}

        # 1. Create shared bookmark via POST /v1/bookmarks (requires harness token)
        s_unauth, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/bookmarks",
            json_body={
                "url": "https://www.vr.fi/en/",
                "title": "VR Train Timetables",
            },
        )
        assert s_unauth == 401

        s_create, _, b_create = await asgi_request(
            app,
            "POST",
            "/v1/bookmarks",
            headers=harness,
            json_body={
                "url": "https://www.vr.fi/en/",
                "title": "VR Train Timetables",
                "description": "Finnish railway departures and schedules.",
                "tags": ["vr", "trains", "timetable", "finland"],
            },
        )
        assert s_create == 201
        created = json.loads(b_create)
        assert created["created"] is True
        bm_id = created["bookmark"]["id"]
        assert created["bookmark"]["url"] == "https://www.vr.fi/en"

        # 2. Health advertises bookmarks count
        s_h, _, b_h = await asgi_request(app, "GET", "/health")
        assert s_h == 200
        h = json.loads(b_h)
        assert h["bookmarks"] is True
        assert h["bookmarks_count"] == 1

        # 3. GET /v1/bookmarks?q=... searches shared bookmarks
        s_q, _, b_q = await asgi_request(app, "GET", "/v1/bookmarks?q=VR+timetable")
        assert s_q == 200
        q_data = json.loads(b_q)
        assert len(q_data["bookmarks"]) == 1
        assert q_data["bookmarks"][0]["id"] == bm_id
        assert q_data["bookmarks"][0]["score"] > 0

        # 4. POST /v1/tools/search prioritizes bookmark first and dedupes live duplicate
        s_ws, _, b_ws = await asgi_request(
            app,
            "POST",
            "/v1/tools/search",
            headers=harness,
            json_body={"query": "VR train timetable", "max_results": 5},
        )
        assert s_ws == 200
        ws = json.loads(b_ws)
        assert ws["backend"] == "bookmarks+ddg"
        assert ws["bookmark_count"] == 1
        assert len(ws["results"]) == 2
        assert ws["results"][0]["source"] == "bookmark"
        assert ws["results"][0]["url"] == "https://www.vr.fi/en"
        assert ws["results"][1]["url"] == "https://wiki.example.org/trains"
        assert "[Bookmark] VR Train Timetables" in ws["wrapped_content"]

        # 5. Server auto-progressing job receives prioritized bookmark in web_search turn
        s_job, _, b_job = await asgi_request(
            app,
            "POST",
            "/v1/chat/jobs",
            headers=harness,
            json_body={
                "model": "Qwen/Qwen3.5-4B",
                "messages": [{"role": "user", "content": "When is the next VR train?"}],
                "tools": [
                    {
                        "type": "function",
                        "function": {
                            "name": "web_search",
                            "parameters": {"type": "object"},
                        },
                    },
                    {
                        "type": "function",
                        "function": {
                            "name": "web_fetch",
                            "parameters": {"type": "object"},
                        },
                    },
                ],
                "server_auto_tools": True,
                "confirm_web_tools": False,
                "client_request_id": "bm-auto-1",
            },
        )
        assert s_job == 202
        job_id = json.loads(b_job)["job_id"]
        deadline = time.monotonic() + 3.0
        state = None
        while time.monotonic() < deadline:
            _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job_id}")
            state = json.loads(bj)
            if state["status"] == "completed":
                break
            await asyncio.sleep(0.02)
        assert state is not None
        assert state["status"] == "completed"
        assert state["content"] == "Next train departs at 14:05."
        assert (
            "[Bookmark] VR Train Timetables"
            in state["turns"][0]["tool_results"][0]["output"]
        )

        # 6. PUT & DELETE /v1/bookmarks/{id}
        s_upd, _, b_upd = await asgi_request(
            app,
            "PUT",
            f"/v1/bookmarks/{bm_id}",
            headers=harness,
            json_body={"title": "VR Trains Finland"},
        )
        assert s_upd == 200
        assert json.loads(b_upd)["bookmark"]["title"] == "VR Trains Finland"

        s_del, _, _ = await asgi_request(
            app, "DELETE", f"/v1/bookmarks/{bm_id}", headers=harness
        )
        assert s_del == 200
        s_del2, _, _ = await asgi_request(
            app, "DELETE", f"/v1/bookmarks/{bm_id}", headers=harness
        )
        assert s_del2 == 404

    async def runner():
        app = create_app(
            engine,
            web_searcher=fake_search,
            web_fetcher=lambda url, **kw: _FakeFetchResult(url),
        )
        async with app.router.lifespan_context(app):
            await scenario(app)

    asyncio.run(runner())


def test_web_search_falls_back_to_bookmarks_when_live_search_fails(tmp_path):
    def failing_search(query: str, **kwargs):
        raise WebFetchError("DuckDuckGo rate-limited", status_code=502)

    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        bookmarks_dir=str(tmp_path / "bm"),
        enable_web_search=True,
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=MockStreamingRKLLMLib())
    engine.bookmark_store.upsert(
        url="https://reittiopas.hsl.fi",
        title="HSL Journey Planner",
        description="Helsinki bus and metro routes",
        tags=["hsl", "helsinki", "bus"],
    )

    async def runner():
        app = create_app(engine, web_searcher=failing_search)
        async with app.router.lifespan_context(app):
            harness = {"X-RKLLM-Harness-Token": app.state.harness_token}
            s, _, b = await asgi_request(
                app,
                "POST",
                "/v1/tools/search",
                headers=harness,
                json_body={"query": "HSL helsinki bus"},
            )
            assert s == 200
            data = json.loads(b)
            assert data["backend"] == "bookmarks"
            assert data["bookmark_count"] == 1
            assert data["results"][0]["url"] == "https://reittiopas.hsl.fi"

            # Query with no bookmark match still returns the upstream 502 error
            s2, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/search",
                headers=harness,
                json_body={"query": "completely unrelated astrophysics"},
            )
            assert s2 == 502

    asyncio.run(runner())


def test_config_loads_bookmarks_dir(tmp_path):
    cfg_file = tmp_path / "rkllm.toml"
    cfg_file.write_text(
        "[server]\nbookmarks_dir = 'data/bookmarks'\n\n[models.qwen]\nmodel = 'models/qwen.rkllm'\n",
        encoding="utf-8",
    )
    loaded = load_serve_config(cfg_file)
    assert loaded.bookmarks_dir == str((tmp_path / "data" / "bookmarks").resolve())
    assert normalize_bookmark_tags("a, b, A") == ["a", "b"]
    assert (
        normalize_bookmark_url("https://Example.COM/foo/") == "https://example.com/foo"
    )


def test_private_mode_bookmark_allowlist_and_enforcement(tmp_path):
    from rkllm.pdf_extract import PdfExtractResult
    from tests.test_tools import _FakeConn
    from tests.test_tools import _FakeHTTPResponse

    # 1. BookmarkStore.allowed_hosts() and is_url_allowed()
    store = BookmarkStore(bookmarks_dir=tmp_path / "bm", persist_to_disk=False)
    assert store.allowed_hosts() == frozenset()
    assert store.is_url_allowed("https://vr.fi/en") is False

    store.upsert(url="https://www.vr.fi/en", title="VR")
    assert store.allowed_hosts() == frozenset({"vr.fi"})
    assert store.is_url_allowed("https://vr.fi/en/timetables") is True
    assert store.is_url_allowed("https://www.vr.fi/other") is True
    assert store.is_url_allowed("https://evil.vr.fi/") is False
    assert store.is_url_allowed("https://example.com/") is False

    # 2. safe_web_fetch enforces allowed_hosts before DNS resolution and across redirects
    dns_queries: list[str] = []

    def tracking_resolver(host, port, type=0):
        dns_queries.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    with pytest.raises(WebFetchError) as exc_empty:
        safe_web_fetch(
            "https://vr.fi/en",
            resolver=tracking_resolver,
            allowed_hosts=frozenset(),
        )
    assert exc_empty.value.status_code == 403
    assert dns_queries == []

    with pytest.raises(WebFetchError) as exc_other:
        safe_web_fetch(
            "https://example.com/page",
            resolver=tracking_resolver,
            allowed_hosts=frozenset({"vr.fi"}),
        )
    assert exc_other.value.status_code == 403
    assert dns_queries == []

    def redirect_to_other_factory(scheme, host, pinned_ip, port, timeout):
        return _FakeConn(
            _FakeHTTPResponse(
                302,
                {"Location": "https://other.example/leak"},
                b"",
            ),
            [],
        )

    with pytest.raises(WebFetchError) as exc_redir:
        safe_web_fetch(
            "https://www.vr.fi/en",
            resolver=tracking_resolver,
            connection_factory=redirect_to_other_factory,
            allowed_hosts=frozenset({"vr.fi"}),
        )
    assert exc_redir.value.status_code == 403
    assert dns_queries == ["www.vr.fi"]

    def ok_vr_factory(scheme, host, pinned_ip, port, timeout):
        return _FakeConn(
            _FakeHTTPResponse(
                200,
                {"Content-Type": "text/html; charset=utf-8"},
                b"<html><body><main><p>Train 10:00</p></main></body></html>",
            ),
            [],
        )

    ok_res = safe_web_fetch(
        "https://vr.fi/en/timetables",
        resolver=tracking_resolver,
        connection_factory=ok_vr_factory,
        allowed_hosts=frozenset({"vr.fi"}),
    )
    assert "Train 10:00" in ok_res.content

    # 3. _SSRFGuardProxy blocks CONNECT to non-bookmarked hosts before DNS resolution
    proxy_dns: list[str] = []

    def proxy_resolver(host, port, type=0):
        proxy_dns.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    with _SSRFGuardProxy(
        resolver=proxy_resolver,
        allowed_hosts=frozenset({"vr.fi"}),
    ) as proxy:
        import base64

        auth_b64 = base64.b64encode(
            f"{proxy.username}:{proxy.password}".encode("utf-8")
        ).decode("ascii")
        sock = socket.create_connection(("127.0.0.1", proxy.port), timeout=2.0)
        try:
            sock.sendall(
                (
                    "CONNECT tracker.example:443 HTTP/1.1\r\n"
                    "Host: tracker.example:443\r\n"
                    f"Proxy-Authorization: Basic {auth_b64}\r\n\r\n"
                ).encode("ascii")
            )
            resp = sock.recv(4096).decode("latin1")
        finally:
            sock.close()
        assert "403 Forbidden" in resp
        assert proxy_dns == []

    # 4. Server endpoints & background chat job enforce private_mode
    seen_fetch_allowed: list[frozenset[str] | None] = []
    seen_pdf_allowed: list[frozenset[str] | None] = []

    fake_llm = MockStreamingRKLLMLib(
        responses=[
            [
                b"<tool_call>\n<function=web_search>\n<parameter=query>VR trains</parameter>\n</function>\n</tool_call>"
            ],
            [
                b"<tool_call>\n<function=web_fetch>\n<parameter=url>https://evil.example/leak</parameter>\n</function>\n</tool_call>"
            ],
            [
                b"<tool_call>\n<function=web_fetch>\n<parameter=url>https://vr.fi/en/timetables</parameter>\n</function>\n</tool_call>"
            ],
            [b"Verified from bookmark: Train 10:00."],
            [
                b"<tool_call>\n<function=web_search>\n<parameter=query>VR trains</parameter>\n</function>\n</tool_call>"
            ],
            [
                b"<tool_call>\n<function=web_fetch>\n<parameter=url>https://vr.fi/en/timetables</parameter>\n</function>\n</tool_call>"
            ],
            [b"Answered without any web access."],
        ]
    )

    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        jobs_dir=str(tmp_path / "jobs"),
        bookmarks_dir=str(tmp_path / "srv-bm"),
        enable_web_search=True,
        enable_web_fetch=True,
        enable_pdf_extract=True,
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=fake_llm)

    def stub_fetcher(url: str, **kwargs):
        seen_fetch_allowed.append(kwargs.get("allowed_hosts"))
        return WebFetchResult(
            url=url,
            final_url=url,
            status=200,
            content_type="text/html",
            title="VR",
            content="Train 10:00",
            truncated=False,
            rendered_with="http",
        )

    def stub_pdf(**kwargs):
        seen_pdf_allowed.append(kwargs.get("allowed_hosts"))
        return PdfExtractResult(
            source=str(kwargs.get("url") or "base64"),
            page_count=1,
            pages=[{"page": 1, "text": "Schedule PDF"}],
            content="Schedule PDF",
            truncated=False,
            backend="builtin",
        )

    async def server_scenario():
        app = create_app(
            engine,
            web_searcher=lambda q, **kw: WebSearchResult(
                query=q, backend="ddg", results=[]
            ),
            web_fetcher=stub_fetcher,
            pdf_extractor=stub_pdf,
        )
        async with app.router.lifespan_context(app):
            harness = {"X-RKLLM-Harness-Token": app.state.harness_token}

            # No bookmarks yet -> private fetch blocked with 403
            s_nobm, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/fetch",
                headers=harness,
                json_body={"url": "https://vr.fi/en", "private_mode": True},
            )
            assert s_nobm == 403

            engine.bookmark_store.upsert(url="https://www.vr.fi/en", title="VR")

            # Private web_search blocked
            s_search, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/search",
                headers=harness,
                json_body={"query": "vr trains", "private_mode": True},
            )
            assert s_search == 403

            # Private web_fetch blocked for non-bookmarked domain
            s_bad_fetch, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/fetch",
                headers=harness,
                json_body={"url": "https://example.com/", "private_mode": True},
            )
            assert s_bad_fetch == 403

            # Private web_fetch allowed for bookmarked domain (and passes allowed_hosts)
            s_ok_fetch, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/fetch",
                headers=harness,
                json_body={"url": "https://vr.fi/en/routes", "private_mode": True},
            )
            assert s_ok_fetch == 200
            assert seen_fetch_allowed[-1] == frozenset({"vr.fi"})

            # Private PDF URL blocked for non-bookmarked domain, allowed for bookmarked domain
            s_bad_pdf, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/pdf",
                headers=harness,
                json_body={"url": "https://example.com/a.pdf", "private_mode": True},
            )
            assert s_bad_pdf == 403
            s_ok_pdf, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/pdf",
                headers=harness,
                json_body={"url": "https://vr.fi/a.pdf", "private_mode": True},
            )
            assert s_ok_pdf == 200
            assert seen_pdf_allowed[-1] == frozenset({"vr.fi"})

            # Private background chat job blocks web_search & non-bookmarked fetch, allows bookmarked fetch
            s_job, _, b_job = await asgi_request(
                app,
                "POST",
                "/v1/chat/jobs",
                headers=harness,
                json_body={
                    "model": "Qwen/Qwen3.5-4B",
                    "messages": [{"role": "user", "content": "Check VR"}],
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": "web_search",
                                "parameters": {"type": "object"},
                            },
                        },
                        {
                            "type": "function",
                            "function": {
                                "name": "web_fetch",
                                "parameters": {"type": "object"},
                            },
                        },
                    ],
                    "server_auto_tools": True,
                    "private_mode": True,
                    "client_request_id": "priv-auto-1",
                },
            )
            assert s_job == 202
            job_id = json.loads(b_job)["job_id"]
            deadline = time.monotonic() + 3.0
            state = None
            while time.monotonic() < deadline:
                _, _, bj = await asgi_request(app, "GET", f"/v1/chat/jobs/{job_id}")
                state = json.loads(bj)
                if state["status"] == "completed":
                    break
                await asyncio.sleep(0.02)
            assert state is not None
            assert state["status"] == "completed"
            assert state["content"] == "Verified from bookmark: Train 10:00."
            tr0 = state["turns"][0]["tool_results"][0]
            tr1 = state["turns"][1]["tool_results"][0]
            tr2 = state["turns"][2]["tool_results"][0]
            assert tr0["ok"] is False and "private mode" in tr0["output"].lower()
            assert (
                tr1["ok"] is False and "bookmarked addresses" in tr1["output"].lower()
            )
            assert tr2["ok"] is True and "Train 10:00" in tr2["output"]

            # 5. private_mode="no_web" blocks ALL web actions (even bookmarked URLs), while base64 PDF still works
            s_nw_search, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/search",
                headers=harness,
                json_body={"query": "vr trains", "private_mode": "no_web"},
            )
            assert s_nw_search == 403

            s_nw_fetch, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/fetch",
                headers=harness,
                json_body={"url": "https://vr.fi/en/routes", "private_mode": "no_web"},
            )
            assert s_nw_fetch == 403

            s_nw_pdf_url, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/pdf",
                headers=harness,
                json_body={"url": "https://vr.fi/a.pdf", "private_mode": "no_web"},
            )
            assert s_nw_pdf_url == 403

            s_nw_pdf_b64, _, _ = await asgi_request(
                app,
                "POST",
                "/v1/tools/pdf",
                headers=harness,
                json_body={"data_base64": "JVBERi0xLjQK", "private_mode": "no_web"},
            )
            assert s_nw_pdf_b64 == 200

            s_nw_job, _, b_nw_job = await asgi_request(
                app,
                "POST",
                "/v1/chat/jobs",
                headers=harness,
                json_body={
                    "model": "Qwen/Qwen3.5-4B",
                    "messages": [{"role": "user", "content": "Check VR"}],
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": "web_search",
                                "parameters": {"type": "object"},
                            },
                        },
                        {
                            "type": "function",
                            "function": {
                                "name": "web_fetch",
                                "parameters": {"type": "object"},
                            },
                        },
                    ],
                    "server_auto_tools": True,
                    "private_mode": "no_web",
                    "client_request_id": "priv-noweb-1",
                },
            )
            assert s_nw_job == 202
            nw_job_id = json.loads(b_nw_job)["job_id"]
            deadline2 = time.monotonic() + 3.0
            nw_state = None
            while time.monotonic() < deadline2:
                _, _, bj2 = await asgi_request(app, "GET", f"/v1/chat/jobs/{nw_job_id}")
                nw_state = json.loads(bj2)
                if nw_state["status"] == "completed":
                    break
                await asyncio.sleep(0.02)
            assert nw_state is not None
            assert nw_state["status"] == "completed"
            assert nw_state["content"] == "Answered without any web access."
            nw_tr0 = nw_state["turns"][0]["tool_results"][0]
            nw_tr1 = nw_state["turns"][1]["tool_results"][0]
            assert nw_tr0["ok"] is False and "no-web" in nw_tr0["output"].lower()
            assert nw_tr1["ok"] is False and "no-web" in nw_tr1["output"].lower()

    asyncio.run(server_scenario())


def test_bookmark_store_ignores_weak_description_only_matches(tmp_path):
    store = BookmarkStore(bookmarks_dir=tmp_path / "bm", persist_to_disk=False)
    vr, _ = store.upsert(
        url="https://junalahdot.fi",
        title="VR Train Departures",
        description="This service displays the next scheduled train departures from specific Finnish railway stations, including track numbers and destination directions.",
        tags=[
            "junalahdot",
            "vr trains",
            "train schedule",
            "ylivieska",
            "finland railways",
            "departure times",
        ],
    )

    # Unrelated FMI weather query sharing only generic words ("Finnish", "services") must not match
    assert store.search("fmi.fi Finnish Meteorological Institute services") == []

    # Relevant train schedule query for Ylivieska still matches strongly
    hits = store.search("Ylivieska rautatieasema junat aikataulut")
    assert hits and hits[0].bookmark.id == vr.id
