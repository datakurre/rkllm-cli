from rkllm.config import load_serve_config
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from rkllm.shortcuts import normalize_shortcut_capability
from rkllm.shortcuts import normalize_shortcut_requirement
from rkllm.shortcuts import ShortcutStore
from tests.test_server import asgi_request
from tests.test_server import MockStreamingRKLLMLib
import asyncio
import json
import pytest


def test_shortcut_store_crud_and_persistence(tmp_path):
    sc_dir = tmp_path / "shortcuts"
    store = ShortcutStore(shortcuts_dir=sc_dir, persist_to_disk=True)

    sc1 = store.create(
        title="VR Train Schedule",
        prompt="Fetch live schedule for train {{Train}} from {{Station}}.",
        requirement="text",
        capability="web_fetch",
        tags=["vr", "trains", "VR", "aikataulu"],
    )
    assert sc1.id.startswith("sc_")
    assert sc1.requirement == "text"
    assert sc1.capability == "web_fetch"
    assert sc1.tags == ["vr", "trains", "aikataulu"]
    assert store.count() == 1

    # Update shortcut and clear capability
    updated = store.update(
        sc1.id,
        title="VR Live Trains",
        requirement="input",
        capability=None,
        tags="vr, junat",
    )
    assert updated is not None
    assert updated.title == "VR Live Trains"
    assert updated.requirement == "text"
    assert updated.capability is None
    assert updated.tags == ["vr", "junat"]

    # Record use
    used = store.record_use(sc1.id)
    assert used is not None
    assert used.use_count == 1
    store.close()

    # Reload from SQLite on disk
    store2 = ShortcutStore(shortcuts_dir=sc_dir, persist_to_disk=True)
    assert store2.count() == 1
    loaded = store2.get(sc1.id)
    assert loaded is not None
    assert loaded.title == "VR Live Trains"
    assert loaded.use_count == 1
    assert loaded.tags == ["vr", "junat"]

    # Delete shortcut
    assert store2.delete(sc1.id) is True
    assert store2.delete(sc1.id) is False
    assert store2.count() == 0
    store2.close()


def test_shortcut_store_validation_and_limits(tmp_path):
    store = ShortcutStore(
        shortcuts_dir=tmp_path / "sc", max_shortcuts=2, persist_to_disk=False
    )

    with pytest.raises(ValueError):
        store.create(title="   ", prompt="Hello")
    with pytest.raises(ValueError):
        store.create(title="Valid", prompt="   ")

    sc1 = store.create(title="First", prompt="Prompt 1")
    store.create(title="Second", prompt="Prompt 2")
    with pytest.raises(OverflowError):
        store.create(title="Third", prompt="Prompt 3")

    with pytest.raises(ValueError):
        store.update(sc1.id, title="   ")
    with pytest.raises(ValueError):
        store.update(sc1.id, prompt="   ")

    assert normalize_shortcut_requirement("PHOTO") == "image"
    assert normalize_shortcut_requirement("file") == "attachment"
    assert normalize_shortcut_requirement("unknown") == "none"
    assert normalize_shortcut_capability("PYODIDE") == "pyodide"
    assert normalize_shortcut_capability("invalid") is None


def test_shortcut_store_hybrid_search_ranking(tmp_path):
    store = ShortcutStore(shortcuts_dir=tmp_path / "sc", persist_to_disk=False)
    store.create(
        title="Receipt OCR to CSV",
        prompt="Extract items and totals from the attached receipt photo.",
        requirement="image",
        tags=["receipt", "csv", "kuitti"],
    )
    store.create(
        title="Tampere Bus Departures",
        prompt="Fetch Nysse live bus times for {{Stop}}.",
        requirement="text",
        tags=["nysse", "tampere", "bussi"],
    )
    store.create(
        title="Weekly Python Plot",
        prompt="Plot weekly hours using matplotlib in Python.",
        requirement="none",
        tags=["python", "chart"],
    )

    matches_fi = store.search("kuitti", limit=5)
    assert len(matches_fi) >= 1
    assert matches_fi[0].shortcut.title == "Receipt OCR to CSV"

    matches_en = store.search("nysse tampere", limit=5)
    assert len(matches_en) >= 1
    assert matches_en[0].shortcut.title == "Tampere Bus Departures"

    # Unrelated query returns nothing
    assert store.search("quantum chromodynamics quarks", limit=5) == []


def test_shortcuts_api_endpoints_and_health(tmp_path):
    cfg = ServerConfig(
        model_path="/models/Qwen3.5-4B.rkllm",
        model_name="Qwen/Qwen3.5-4B",
        chat_template="chatml",
        jobs_dir=str(tmp_path / "jobs"),
        bookmarks_dir=str(tmp_path / "bookmarks"),
        shortcuts_dir=str(tmp_path / "shortcuts"),
        auto_prompt_cache=False,
    )
    engine = RKLLMServerEngine(cfg, rkllm_lib=MockStreamingRKLLMLib())
    app = create_app(engine)

    async def runner():
        harness = {"X-RKLLM-Harness-Token": app.state.harness_token}

        # 1. Creating without harness token is rejected
        s_unauth, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/shortcuts",
            json_body={"title": "Test", "prompt": "Say hi"},
        )
        assert s_unauth == 401

        # 2. Create shared shortcut
        s_create, _, b_create = await asgi_request(
            app,
            "POST",
            "/v1/shortcuts",
            headers=harness,
            json_body={
                "title": "Summarize PDF",
                "prompt": "Summarize {{Topic}} from the attached document.",
                "requirement": "attachment",
                "tags": ["pdf", "summary"],
            },
        )
        assert s_create == 201
        sc = json.loads(b_create)["shortcut"]
        sc_id = sc["id"]
        assert sc["title"] == "Summarize PDF"
        assert sc["requirement"] == "attachment"
        assert sc["tags"] == ["pdf", "summary"]

        # 3. Health reports shortcuts capability & count
        s_h, _, b_h = await asgi_request(app, "GET", "/health")
        assert s_h == 200
        h = json.loads(b_h)
        assert h["shortcuts"] is True
        assert h["shortcuts_count"] == 1

        # 4. List & search shortcuts
        s_list, _, b_list = await asgi_request(app, "GET", "/v1/shortcuts")
        assert s_list == 200
        assert len(json.loads(b_list)["shortcuts"]) == 1

        s_q, _, b_q = await asgi_request(app, "GET", "/v1/shortcuts?q=summarize+pdf")
        assert s_q == 200
        q_data = json.loads(b_q)
        assert len(q_data["shortcuts"]) == 1
        assert q_data["shortcuts"][0]["id"] == sc_id
        assert q_data["shortcuts"][0]["score"] > 0

        # 5. Record use & update shortcut
        s_use, _, b_use = await asgi_request(
            app,
            "POST",
            f"/v1/shortcuts/{sc_id}/use",
            headers=harness,
        )
        assert s_use == 200
        assert json.loads(b_use)["shortcut"]["use_count"] == 1

        s_upd, _, b_upd = await asgi_request(
            app,
            "PUT",
            f"/v1/shortcuts/{sc_id}",
            headers=harness,
            json_body={"title": "Summarize Document", "tags": ["docs", "pdf"]},
        )
        assert s_upd == 200
        assert json.loads(b_upd)["shortcut"]["title"] == "Summarize Document"

        # 6. Delete shortcut
        s_del, _, _ = await asgi_request(
            app,
            "DELETE",
            f"/v1/shortcuts/{sc_id}",
            headers=harness,
        )
        assert s_del == 200
        s_del2, _, _ = await asgi_request(
            app,
            "DELETE",
            f"/v1/shortcuts/{sc_id}",
            headers=harness,
        )
        assert s_del2 == 404

    asyncio.run(runner())


def test_config_loads_shortcuts_dir(tmp_path):
    cfg_file = tmp_path / "rkllm.toml"
    cfg_file.write_text(
        "[server]\nshortcuts_dir = 'data/shortcuts'\n\n[models.qwen]\nmodel = 'models/qwen.rkllm'\n",
        encoding="utf-8",
    )
    loaded = load_serve_config(cfg_file)
    assert loaded.shortcuts_dir == str((tmp_path / "data" / "shortcuts").resolve())
