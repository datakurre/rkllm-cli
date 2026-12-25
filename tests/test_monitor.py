from rkllm.cli import cli
from rkllm.monitor import _health_poll_interval
from rkllm.monitor import collect_snapshot
from rkllm.monitor import parse_meminfo
from rkllm.monitor import parse_npu_load
from rkllm.monitor import parse_proc_status
from rkllm.monitor import render_dashboard
from typer.testing import CliRunner


def test_parse_meminfo():
    raw = """\
MemTotal:       16384000 kB
MemFree:         2000000 kB
MemAvailable:    6291456 kB
SwapTotal:       4194304 kB
SwapFree:        4000000 kB
"""
    mem = parse_meminfo(raw)
    assert mem.total_kb == 16384000
    assert mem.available_kb == 6291456
    assert mem.used_kb == 16384000 - 6291456
    assert mem.swap_used_kb == 194304


def test_parse_npu_load_multi_and_single():
    assert parse_npu_load("NPU load:  Core0:  85%, Core1:  84%, Core2:  86%,") == [
        ("Core0", 85),
        ("Core1", 84),
        ("Core2", 86),
    ]
    assert parse_npu_load("NPU load:  12%") == [("NPU", 12)]


def test_parse_proc_status():
    raw = """\
Name:\trkllm
Threads:\t12
VmHWM:\t 9437184 kB
VmRSS:\t 8388608 kB
VmSwap:\t       0 kB
"""
    assert parse_proc_status(raw) == (8388608, 9437184, 0, 12)


def test_collect_and_render_dashboard(tmp_path):
    proc_root = tmp_path / "proc"
    sys_root = tmp_path / "sys"
    proc_root.mkdir()
    (proc_root / "meminfo").write_text(
        "MemTotal: 16777216 kB\nMemAvailable: 8388608 kB\nSwapTotal: 2097152 kB\nSwapFree: 2097152 kB\n"
    )
    (proc_root / "uptime").write_text("3661.5 7200.0\n")
    (proc_root / "loadavg").write_text("1.25 0.90 0.75 1/200 1234\n")
    (proc_root / "stat").write_text("cpu  1000 0 500 8500 0 0 0 0\n")

    pid_dir = proc_root / "4321"
    pid_dir.mkdir()
    (pid_dir / "cmdline").write_bytes(b"rkllm\x00serve\x00./Qwen3.5-9B.rkllm\x00")
    (pid_dir / "status").write_text(
        "VmRSS:\t6291456 kB\nVmHWM:\t7340032 kB\nVmSwap:\t0 kB\nThreads:\t8\n"
    )

    npu_debug = sys_root / "kernel" / "debug" / "rknpu"
    npu_debug.mkdir(parents=True)
    (npu_debug / "version").write_text("RKNPU driver: v0.9.8\n")
    (npu_debug / "load").write_text("NPU load:  Core0: 70%, Core1: 71%, Core2: 69%,\n")

    devfreq = sys_root / "class" / "devfreq" / "fdab0000.npu"
    devfreq.mkdir(parents=True)
    (devfreq / "cur_freq").write_text("1000000000\n")
    (devfreq / "max_freq").write_text("1000000000\n")
    (devfreq / "governor").write_text("performance\n")

    tz = sys_root / "class" / "thermal" / "thermal_zone0"
    tz.mkdir(parents=True)
    (tz / "type").write_text("npu-thermal\n")
    (tz / "temp").write_text("54200\n")

    snap, _ = collect_snapshot(
        prev_cpu=(9000, 8000),
        health_url=None,
        proc_root=proc_root,
        sys_root=sys_root,
    )
    snap.server_health = {
        "status": "ok",
        "model": "Qwen/Qwen3.5-9B",
        "busy": True,
        "queued": 1,
        "max_context_len": 16384,
        "chat_template": "chatml",
        "checkpoint": True,
        "webui": True,
    }

    output = render_dashboard(snap, interval=1.0, color=False)
    assert "RAM" in output
    assert "Core0" in output
    assert "1000/1000 MHz" in output
    assert "gov=performance" in output
    assert "npu-thermal: 54.2°C" in output
    assert "Qwen/Qwen3.5-9B" in output
    assert "BUSY, queued=1" in output
    assert "PID 4321" in output


def test_render_dashboard_token_stats_and_adaptive_polling(tmp_path):
    proc_root = tmp_path / "proc"
    sys_root = tmp_path / "sys"
    proc_root.mkdir()
    (proc_root / "meminfo").write_text(
        "MemTotal: 16777216 kB\nMemAvailable: 8388608 kB\n"
    )
    snap, _ = collect_snapshot(
        health_url=None,
        proc_root=proc_root,
        sys_root=sys_root,
    )

    # Active + last + totals
    snap.server_health = {
        "status": "ok",
        "model": "Qwen/Qwen3.5-9B",
        "busy": True,
        "queued": 0,
        "max_context_len": 16384,
        "chat_template": "chatml",
        "checkpoint": True,
        "webui": True,
        "stats": {
            "active": {
                "model": "Qwen/Qwen3.5-9B",
                "phase": "generate",
                "prompt_tokens": None,
                "prompt_chars": 1420,
                "completion_tokens": 84,
                "elapsed_ms": 8500.0,
                "ttft_ms": 1400.0,
                "generate_time_ms": 7100.0,
                "generate_tokens_per_sec": 11.8,
            },
            "last": {
                "model": "Qwen/Qwen3.5-9B",
                "status": "ok",
                "prompt_tokens": 1024,
                "completion_tokens": 312,
                "prefill_time_ms": 11100.0,
                "prefill_tokens_per_sec": 92.4,
                "generate_time_ms": 25800.0,
                "generate_tokens_per_sec": 12.1,
                "kv_cache_size": 1336,
                "memory_usage_mb": 6400.0,
            },
            "totals": {
                "requests": 14,
                "aborted": 1,
                "errors": 0,
                "prompt_tokens": 18420,
                "completion_tokens": 4190,
                "avg_prefill_tokens_per_sec": 88.2,
                "avg_generate_tokens_per_sec": 11.9,
            },
        },
    }
    out = render_dashboard(snap, interval=1.0, color=False)
    assert "[BUSY:GEN, queued=0]" in out
    assert "Active  in ~355 tok (1,420 ch)  out 84 tok" in out
    assert "11.8 tok/s, TTFT 1.4s, elapsed 8.5s" in out
    assert "Last    in 1,024 tok (92.4 tok/s, 11.1s)" in out
    assert "out 312 tok (12.1 tok/s, 25.8s)" in out
    assert "kv 1,336/16,384 (8%)" in out
    assert "Totals  14 reqs (1 abort)  in 18,420 tok  out 4,190 tok" in out
    assert "avg 88.2 / 11.9 tok/s" in out

    # Cached tokens displayed in Last, Totals, and Server line
    snap.server_health["prefix_cache"] = True
    snap.server_health["prompt_cache"] = {"entries": 3}
    snap.server_health["stats"]["last"]["cached_tokens"] = 768
    snap.server_health["stats"]["totals"]["cached_tokens"] = 12300
    out_cached = render_dashboard(snap, interval=1.0, color=False)
    assert "cache=3" in out_cached
    assert "Last    in 1,024 tok (768 cached, 92.4 tok/s, 11.1s)" in out_cached
    assert "in 18,420 tok (12,300 cached, 67%)" in out_cached

    # Idle with no requests yet
    snap.server_health = {
        "status": "ok",
        "model": "Qwen/Qwen3.5-9B",
        "busy": False,
        "queued": 0,
        "max_context_len": 16384,
        "chat_template": "chatml",
        "checkpoint": False,
        "webui": False,
        "stats": {
            "active": None,
            "last": None,
            "totals": {
                "requests": 0,
                "aborted": 0,
                "errors": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "avg_prefill_tokens_per_sec": 0.0,
                "avg_generate_tokens_per_sec": 0.0,
            },
        },
    }
    out_idle = render_dashboard(snap, interval=1.0, color=False)
    assert "[IDLE, queued=0]" in out_idle
    assert "Tokens  no requests yet" in out_idle

    # Adaptive health polling speeds up while busy and stays at health_interval when idle
    assert _health_poll_interval(None, interval=1.0, health_interval=5.0) == 5.0
    assert (
        _health_poll_interval(snap.server_health, interval=1.0, health_interval=5.0)
        == 5.0
    )
    assert (
        _health_poll_interval(
            {"busy": True, "queued": 0}, interval=1.0, health_interval=5.0
        )
        == 1.0
    )
    assert (
        _health_poll_interval(
            {"busy": False, "queued": 1}, interval=0.5, health_interval=5.0
        )
        == 0.5
    )


def test_top_cli_help_and_once():
    runner = CliRunner()
    res = runner.invoke(cli, ["top", "--help"])
    assert res.exit_code == 0
    assert "--interval" in res.output
    assert "--url" in res.output
    assert "--health-interval" in res.output
    assert "--once" in res.output

    once_res = runner.invoke(cli, ["top", "--once", "--url", ""])
    assert once_res.exit_code == 0
    assert "RKLLM Monitor" in once_res.output
    assert "Memory" in once_res.output
