from rkllm.cli import cli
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
