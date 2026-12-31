from rkllm.cli import cli
from rkllm.config import ConfigError
from rkllm.config import load_serve_config
from rkllm.config import normalize_cors_origins
from rkllm.config import validate_cors_settings
from rkllm.server import create_app
from rkllm.server import RKLLMServerEngine
from rkllm.server import ServerConfig
from test_server import asgi_request
from test_server import MockStreamingRKLLMLib
from test_server import run_with_engine
from test_tools import MockRKNNLib
from typer.testing import CliRunner
import json
import pytest


def test_load_toml_config_defaults_overrides_and_relative_paths(tmp_path):
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    qwen_file = models_dir / "qwen35-9b.rkllm"
    qwen_file.write_bytes(b"rkllm")
    vision_file = models_dir / "qwen35-vision.rknn"
    vision_file.write_bytes(b"rknn")

    cfg_file = tmp_path / "rkllm.toml"
    cfg_file.write_text(
        """
[server]
host = "0.0.0.0"
port = 9090
default_model = "Qwen/Qwen3.5-9B"
perf = true
trace_file = "./traces/requests.jsonl"
auto_prompt_cache = true
prompt_cache_dir = "./prompt-cache"
prompt_cache_max_mb = 2048
prompt_cache_min_chars = 512

[defaults]
max_context_len = 16384
cpu_order = "4,5,6,7"
temperature = 0.7

[models."Qwen/Qwen3.5-9B"]
model = "./models/qwen35-9b.rkllm"
vision_model = "./models/qwen35-vision.rknn"
chat_template = "chatml"
prefix_cache = true
checkpoint = true
checkpoint_start_pos = 128
checkpoint_max_count = 6
checkpoint_tail_overwrite = false

[models."google/gemma-4-12B-it"]
model = "c01zaut/gemma-4-12B-it-rk3588"
chat_template = "gemma4"
prefix_cache = false
cpu_order = [4, 5, 6, 7]
max_context_len = 8192
""",
        encoding="utf-8",
    )

    cfg = load_serve_config(cfg_file)
    assert cfg.host == "0.0.0.0"
    assert cfg.port == 9090
    assert cfg.perf is True
    assert cfg.trace_file == str((tmp_path / "traces" / "requests.jsonl").resolve())
    assert cfg.auto_prompt_cache is True
    assert cfg.prompt_cache_dir == str((tmp_path / "prompt-cache").resolve())
    assert cfg.prompt_cache_max_mb == 2048
    assert cfg.prompt_cache_min_chars == 512
    assert cfg.default_model == "Qwen/Qwen3.5-9B"
    assert list(cfg.models.keys()) == ["Qwen/Qwen3.5-9B", "google/gemma-4-12B-it"]

    qwen = cfg.models["Qwen/Qwen3.5-9B"]
    assert qwen.model_path == str(qwen_file.resolve())
    assert qwen.vision_model_path == str(vision_file.resolve())
    assert qwen.max_context_len == 16384
    assert qwen.enabled_cpus_order == [4, 5, 6, 7]
    assert qwen.temperature == pytest.approx(0.7)
    assert qwen.prefix_cache is True
    assert qwen.checkpoint is True
    assert qwen.checkpoint_start_pos == 128
    assert qwen.checkpoint_max_count == 6
    assert qwen.checkpoint_tail_overwrite is False

    gemma = cfg.models["google/gemma-4-12B-it"]
    # Non-local HF repo ID is preserved untouched
    assert gemma.model_path == "c01zaut/gemma-4-12B-it-rk3588"
    assert gemma.chat_template == "gemma4"
    assert gemma.max_context_len == 8192
    assert gemma.prefix_cache is False
    assert gemma.checkpoint is False
    assert gemma.enabled_cpus_order == [4, 5, 6, 7]


def test_load_array_toml_and_json_configs(tmp_path):
    toml_path = tmp_path / "list.toml"
    toml_path.write_text(
        """
[[models]]
id = "m1"
model = "./a.rkllm"

[[models]]
id = "m2"
model = "./b.rkllm"
checkpoint = true
""",
        encoding="utf-8",
    )
    c1 = load_serve_config(toml_path)
    assert c1.default_model == "m1"
    assert list(c1.models.keys()) == ["m1", "m2"]
    assert c1.models["m2"].checkpoint is True

    json_path = tmp_path / "cfg.json"
    json_path.write_text(
        json.dumps(
            {
                "server": {"default_model": "m2"},
                "models": {
                    "m1": {"model": "./a.rkllm"},
                    "m2": {"model": "./b.rkllm"},
                },
            }
        ),
        encoding="utf-8",
    )
    c2 = load_serve_config(json_path)
    assert c2.default_model == "m2"
    assert set(c2.models.keys()) == {"m1", "m2"}


def test_load_config_validation_errors(tmp_path):
    with pytest.raises(ConfigError):
        load_serve_config(tmp_path / "missing.toml")

    bad_default = tmp_path / "bad_default.toml"
    bad_default.write_text(
        """
[server]
default_model = "unknown"

[models.a]
model = "./a.rkllm"
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="default_model"):
        load_serve_config(bad_default)

    bad_tpl = tmp_path / "bad_tpl.toml"
    bad_tpl.write_text(
        """
[models.a]
model = "./a.rkllm"
chat_template = "bogus"
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="Unsupported chat template"):
        load_serve_config(bad_tpl)


def test_server_model_switching_via_select_and_openai_model_field(tmp_path):
    cfg_path = tmp_path / "rkllm.toml"
    cfg_path.write_text(
        """
[server]
default_model = "Qwen/Qwen3.5-9B"

[defaults]
cpu_order = "4,5,6,7"

[models."Qwen/Qwen3.5-9B"]
model = "./qwen35-9b.rkllm"
vision_model = "./qwen35-vision.rknn"
chat_template = "chatml"
checkpoint = true
max_context_len = 16384

[models."google/gemma-4-12B-it"]
model = "./gemma4-12b.rkllm"
chat_template = "gemma4"
checkpoint = false
max_context_len = 8192
""",
        encoding="utf-8",
    )
    file_cfg = load_serve_config(cfg_path)
    first = file_cfg.models["Qwen/Qwen3.5-9B"]

    fake_llm = MockStreamingRKLLMLib(
        responses=[[b"From Qwen."], [b"From Gemma."], [b"Back on Qwen."]]
    )
    fake_rknn = MockRKNNLib(width=32, height=32, tokens=4, channels=2, n_outputs=1)

    server_cfg = ServerConfig(
        model_path=first.model_path,
        model_name=first.model_name,
        api_key="tok-switch",
        models=file_cfg.models,
    )
    engine = RKLLMServerEngine(
        server_cfg,
        rkllm_lib=fake_llm,
        rknn_lib=fake_rknn,
    )
    app = create_app(engine)
    auth = {"Authorization": "Bearer tok-switch"}

    async def scenario(_unused):
        # 1. Initial health & /v1/models list both configured models
        s_h_min, _, b_h_min = await asgi_request(app, "GET", "/health")
        assert s_h_min == 200
        assert "model" not in json.loads(b_h_min)

        s_h, _, b_h = await asgi_request(app, "GET", "/health", headers=auth)
        assert s_h == 200
        h = json.loads(b_h)
        assert h["model"] == "Qwen/Qwen3.5-9B"
        assert h["models"] == ["Qwen/Qwen3.5-9B", "google/gemma-4-12B-it"]
        assert h["chat_template"] == "chatml"
        assert h["checkpoint"] is True
        assert h["max_context_len"] == 16384
        assert h["vision"] is True
        assert fake_llm.init_param.extend_param.base_domain_id == 1
        assert fake_rknn.inits == 1

        s_m, _, b_m = await asgi_request(app, "GET", "/v1/models", headers=auth)
        assert s_m == 200
        m_data = json.loads(b_m)["data"]
        assert [m["id"] for m in m_data] == [
            "Qwen/Qwen3.5-9B",
            "google/gemma-4-12B-it",
        ]
        assert m_data[0]["active"] is True
        assert m_data[0]["vision"] is True
        assert m_data[1]["active"] is False
        assert m_data[1]["vision"] is False

        # 2. /v1/models/select enforces auth, same-origin, and 404 on unknown
        s_noauth, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/models/select",
            json_body={"model": "google/gemma-4-12B-it"},
        )
        assert s_noauth == 401

        s_xorigin, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/models/select",
            headers={**auth, "Origin": "https://evil.example"},
            json_body={"model": "google/gemma-4-12B-it"},
        )
        assert s_xorigin == 403

        s_unknown, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/models/select",
            headers=auth,
            json_body={"model": "nonexistent"},
        )
        assert s_unknown == 404

        # 3. Chat completion on initial model
        s_c1, _, b_c1 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            headers=auth,
            json_body={
                "model": "Qwen/Qwen3.5-9B",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )
        assert s_c1 == 200
        assert json.loads(b_c1)["choices"][0]["message"]["content"] == "From Qwen."
        assert "<|im_start|>user\nHi" in fake_llm.runs[-1]["prompt"]

        # 4. Automatic switch via OpenAI `model` field in /v1/chat/completions
        s_c2, _, b_c2 = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            headers=auth,
            json_body={
                "model": "google/gemma-4-12B-it",
                "messages": [{"role": "user", "content": "Hello Gemma"}],
            },
        )
        assert s_c2 == 200
        resp2 = json.loads(b_c2)
        assert resp2["model"] == "google/gemma-4-12B-it"
        assert resp2["choices"][0]["message"]["content"] == "From Gemma."
        # Previous Qwen RKLLM & RKNN handles were released before loading Gemma
        assert fake_llm.destroyed == 1
        assert fake_rknn.destroys == 1
        assert fake_llm.init_param.extend_param.base_domain_id == 0
        assert "<|turn>user\nHello Gemma<turn|>" in fake_llm.runs[-1]["prompt"]

        s_h2, _, b_h2 = await asgi_request(app, "GET", "/health", headers=auth)
        assert s_h2 == 200
        h2 = json.loads(b_h2)
        assert h2["model"] == "google/gemma-4-12B-it"
        assert h2["chat_template"] == "gemma4"
        assert h2["checkpoint"] is False
        assert h2["max_context_len"] == 8192
        assert h2["vision"] is False

        # 5. Unknown model in multi-model /v1/chat/completions returns 404
        s_badm, _, _ = await asgi_request(
            app,
            "POST",
            "/v1/chat/completions",
            headers=auth,
            json_body={
                "model": "does-not-exist",
                "messages": [{"role": "user", "content": "Hi"}],
            },
        )
        assert s_badm == 404

        # 6. Explicit switch back via POST /v1/models/select
        s_sel, _, b_sel = await asgi_request(
            app,
            "POST",
            "/v1/models/select",
            headers={
                **auth,
                "Host": "127.0.0.1:8080",
                "Origin": "http://127.0.0.1:8080",
            },
            json_body={"model": "Qwen/Qwen3.5-9B"},
        )
        assert s_sel == 200
        sel_h = json.loads(b_sel)
        assert sel_h["model"] == "Qwen/Qwen3.5-9B"
        assert sel_h["vision"] is True
        assert fake_llm.destroyed == 2
        assert fake_rknn.inits == 2

    run_with_engine(engine, scenario)


def test_auto_checkpoint_and_thinking_sampling_overrides_in_config(tmp_path):
    cfg_file = tmp_path / "auto.toml"
    cfg_file.write_text(
        """
[defaults]
temperature = 0.4
presence_penalty = 0.0
thinking_temperature = 0.7
thinking_top_p = 0.9
thinking_top_k = 30
thinking_presence_penalty = 1.5

[models."Qwen/Qwen3.5-4B"]
model = "./qwen35-4b.rkllm"

[models."ornith-ai/Ornith-1.5-9B"]
model = "./ornith-9b.rkllm"

[models."Qwen/Qwen3.5-9B"]
model = "./qwen35-9b.rkllm"
checkpoint = false
thinking_presence_penalty = 1.2

[models."google/gemma-4-12B-it"]
model = "./gemma4.rkllm"
""",
        encoding="utf-8",
    )
    cfg = load_serve_config(cfg_file)
    # Qwen3.5 and Ornith auto-enable checkpointing unless explicitly disabled
    assert cfg.models["Qwen/Qwen3.5-4B"].checkpoint is True
    assert cfg.models["ornith-ai/Ornith-1.5-9B"].checkpoint is True
    assert cfg.models["Qwen/Qwen3.5-9B"].checkpoint is False
    # Non-Qwen3.5 models stay False by default
    assert cfg.models["google/gemma-4-12B-it"].checkpoint is False

    q4 = cfg.models["Qwen/Qwen3.5-4B"]
    assert q4.temperature == pytest.approx(0.4)
    assert q4.presence_penalty == pytest.approx(0.0)
    assert q4.thinking_temperature == pytest.approx(0.7)
    assert q4.thinking_top_p == pytest.approx(0.9)
    assert q4.thinking_top_k == 30
    assert q4.thinking_presence_penalty == pytest.approx(1.5)
    assert cfg.models["Qwen/Qwen3.5-9B"].thinking_presence_penalty == pytest.approx(1.2)


def test_serve_cli_has_config_option():
    runner = CliRunner()
    res = runner.invoke(cli, ["serve", "--help"], env={"COLUMNS": "140"})
    assert res.exit_code == 0
    assert "--config" in res.output
    assert "-c" in res.output
    assert "--thinking-presence-penalty" in res.output
    assert "--thinking-temperature" in res.output
    assert "--webui-title" in res.output
    assert "--web-search" in res.output
    assert "--web-search-backend" in res.output
    assert "--web-search-searxng-url" in res.output


def test_serve_config_web_search_options(tmp_path):
    cfg_file = tmp_path / "rkllm.toml"
    cfg_file.write_text(
        """
[server]
web_search = true
web_search_backend = "browser"
web_search_browser_engines = ["google_web", "bing_web"]
web_search_region = "fi-fi"
web_search_searxng_url = "http://127.0.0.1:8888"
web_search_brave_api_key = "brave-tok"

[models.demo]
model = "./demo.rkllm"
""",
        encoding="utf-8",
    )
    cfg = load_serve_config(cfg_file)
    assert cfg.web_search is True
    assert cfg.web_search_backend == "browser"
    assert cfg.web_search_browser_engines == ("google_web", "bing_web")
    assert cfg.web_search_region == "fi-fi"
    assert cfg.web_search_searxng_url == "http://127.0.0.1:8888"
    assert cfg.web_search_brave_api_key == "brave-tok"

    bad_cfg = tmp_path / "bad-search.toml"
    bad_cfg.write_text(
        """
[server]
web_search_backend = "invalid"

[models.demo]
model = "./demo.rkllm"
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_serve_config(bad_cfg)

    bad_eng_cfg = tmp_path / "bad-search-engines.toml"
    bad_eng_cfg.write_text(
        """
[server]
web_search_browser_engines = ["unknown_engine"]

[models.demo]
model = "./demo.rkllm"
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_serve_config(bad_eng_cfg)


def test_serve_config_webui_title(tmp_path):
    cfg_file = tmp_path / "rkllm.toml"
    cfg_file.write_text(
        """
[server]
webui_title = "Mind2 Assistant"

[models."Qwen/Qwen3.5-4B"]
model = "./qwen35-4b.rkllm"
""",
        encoding="utf-8",
    )
    cfg = load_serve_config(cfg_file)
    assert cfg.webui_title == "Mind2 Assistant"


def test_serve_config_and_cli_tls_options(tmp_path):
    cert = tmp_path / "certs" / "server.pem"
    key = tmp_path / "certs" / "server-key.pem"
    cert.parent.mkdir()
    cert.write_text("CERT", encoding="utf-8")
    key.write_text("KEY", encoding="utf-8")

    cfg_file = tmp_path / "rkllm.toml"
    cfg_file.write_text(
        """
[server]
tls_cert = "certs/server.pem"
tls_key = "certs/server-key.pem"

[models.demo]
model = "./demo.rkllm"
""",
        encoding="utf-8",
    )
    cfg = load_serve_config(cfg_file)
    assert cfg.tls_cert == str(cert.resolve())
    assert cfg.tls_key == str(key.resolve())

    runner = CliRunner()
    res_help = runner.invoke(cli, ["serve", "--help"], env={"COLUMNS": "140"})
    assert res_help.exit_code == 0
    assert "--tls-cert" in res_help.output
    assert "--tls-key" in res_help.output
    assert "--offline" in res_help.output
    assert "--models-dir" in res_help.output

    # Providing only --tls-cert without --tls-key fails fast
    mfile = tmp_path / "demo.rkllm"
    mfile.write_bytes(b"rkllm")
    res_err = runner.invoke(cli, ["serve", str(mfile), "--tls-cert", str(cert)])
    assert res_err.exit_code != 0
    assert "Both --tls-cert and --tls-key must be provided together." in res_err.output


def test_serve_config_and_cli_cors_options(tmp_path):
    mfile = tmp_path / "demo.rkllm"
    mfile.write_bytes(b"rkllm")

    # 1. Explicit normalized origins + credentials + methods/headers/max_age
    cfg_explicit = tmp_path / "cors_explicit.toml"
    cfg_explicit.write_text(
        """
[server]
cors_origins = ["https://App.Example.ts.net:443/", "http://localhost:3000/"]
cors_allow_credentials = true
cors_allow_methods = ["get", "post", "options"]
cors_allow_headers = ["Authorization", "Content-Type"]
cors_max_age = 1200

[models.demo]
model = "./demo.rkllm"
""",
        encoding="utf-8",
    )
    parsed = load_serve_config(cfg_explicit)
    assert parsed.cors_origins == ["https://app.example.ts.net", "http://localhost:3000"]
    assert parsed.cors_allow_credentials is True
    assert parsed.cors_allow_methods == ["GET", "POST", "OPTIONS"]
    assert parsed.cors_allow_headers == ["Authorization", "Content-Type"]
    assert parsed.cors_max_age == 1200

    # 2. Empty list disables CORS completely
    cfg_disabled = tmp_path / "cors_disabled.toml"
    cfg_disabled.write_text(
        """
[server]
cors_origins = []

[models.demo]
model = "./demo.rkllm"
""",
        encoding="utf-8",
    )
    assert load_serve_config(cfg_disabled).cors_origins == []

    # 3. Reject invalid origin values and credentials + wildcard
    for bad in [
        'cors_origins = ["null"]',
        'cors_origins = ["https://example.com/subpath"]',
        'cors_origins = ["https://user:pass@example.com"]',
        'cors_origins = ["*", "https://example.com"]',
        "cors_allow_credentials = true",
        'cors_origins = ["*"]\ncors_allow_credentials = true',
        "cors_max_age = -5",
    ]:
        bad_file = tmp_path / "bad_cors.toml"
        bad_file.write_text(
            f"[server]\n{bad}\n\n[models.demo]\nmodel = './demo.rkllm'\n",
            encoding="utf-8",
        )
        with pytest.raises(ConfigError):
            load_serve_config(bad_file)

    assert normalize_cors_origins("none") == []
    with pytest.raises(ConfigError):
        validate_cors_settings(None, allow_credentials=True)

    # 4. CLI flags help & CLI rejects --cors-allow-credentials without explicit --cors-origin
    runner = CliRunner()
    res_help = runner.invoke(cli, ["serve", "--help"], env={"COLUMNS": "140"})
    assert res_help.exit_code == 0
    assert "--cors-origin" in res_help.output
    assert "--cors-allow-credentials" in res_help.output
    assert "--cors-max-age" in res_help.output

    res_bad_cli = runner.invoke(
        cli, ["serve", str(mfile), "--cors-allow-credentials"]
    )
    assert res_bad_cli.exit_code != 0
    assert "wildcard" in res_bad_cli.output.lower()
