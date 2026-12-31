from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from typing import Any
import json
import os
import socket
import sys
import time
import urllib.request


@dataclass
class MemoryInfo:
    total_kb: int = 0
    available_kb: int = 0
    swap_total_kb: int = 0
    swap_free_kb: int = 0

    @property
    def used_kb(self) -> int:
        return max(0, self.total_kb - self.available_kb)

    @property
    def swap_used_kb(self) -> int:
        return max(0, self.swap_total_kb - self.swap_free_kb)


@dataclass
class NpuInfo:
    version: str | None = None
    core_loads: list[tuple[str, int]] = field(default_factory=list)
    load_permission_denied: bool = False
    cur_freq_hz: int | None = None
    max_freq_hz: int | None = None
    governor: str | None = None


@dataclass
class ProcessInfo:
    pid: int
    cmdline: str
    rss_kb: int = 0
    hwm_kb: int = 0
    swap_kb: int = 0
    threads: int = 0


@dataclass
class Snapshot:
    hostname: str
    timestamp: str
    uptime_s: float
    load_avg: tuple[float, float, float]
    memory: MemoryInfo
    cpu_percent: float | None
    npu: NpuInfo
    thermals: list[tuple[str, float]]
    processes: list[ProcessInfo]
    server_health: dict[str, Any] | None


def _read_text(path: Path) -> tuple[str | None, bool]:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip(), False
    except PermissionError:
        return None, True
    except OSError:
        return None, False


def parse_meminfo(text: str) -> MemoryInfo:
    vals: dict[str, int] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        parts = rest.strip().split()
        if parts and parts[0].isdigit():
            vals[key.strip()] = int(parts[0])
    total = vals.get("MemTotal", 0)
    available = vals.get(
        "MemAvailable",
        vals.get("MemFree", 0) + vals.get("Buffers", 0) + vals.get("Cached", 0),
    )
    return MemoryInfo(
        total_kb=total,
        available_kb=available,
        swap_total_kb=vals.get("SwapTotal", 0),
        swap_free_kb=vals.get("SwapFree", 0),
    )


def parse_npu_load(text: str) -> list[tuple[str, int]]:
    # Format: "NPU load:  Core0:  85%, Core1:  84%, Core2:  86%,"
    # or single-core: "NPU load:  12%"
    cleaned = text.strip()
    if ":" in cleaned and cleaned.lower().startswith("npu load"):
        cleaned = cleaned.split(":", 1)[1].strip()
    cores: list[tuple[str, int]] = []
    for part in cleaned.split(","):
        item = part.strip()
        if not item:
            continue
        if ":" in item:
            name, pct_str = item.split(":", 1)
            digits = pct_str.strip().rstrip("%").strip()
            if digits.isdigit():
                cores.append((name.strip(), int(digits)))
        else:
            digits = item.rstrip("%").strip()
            if digits.isdigit():
                cores.append(("NPU", int(digits)))
    return cores


def parse_proc_status(text: str) -> tuple[int, int, int, int]:
    rss = hwm = swap = threads = 0
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        parts = rest.strip().split()
        if not parts or not parts[0].isdigit():
            continue
        val = int(parts[0])
        if key == "VmRSS":
            rss = val
        elif key == "VmHWM":
            hwm = val
        elif key == "VmSwap":
            swap = val
        elif key == "Threads":
            threads = val
    return rss, hwm, swap, threads


def read_cpu_totals(proc_root: Path = Path("/proc")) -> tuple[int, int] | None:
    text, _ = _read_text(proc_root / "stat")
    if not text:
        return None
    for line in text.splitlines():
        if line.startswith("cpu "):
            fields = [int(x) for x in line.split()[1:] if x.isdigit()]
            if len(fields) >= 4:
                idle = fields[3] + (fields[4] if len(fields) > 4 else 0)
                total = sum(fields)
                return total, idle
    return None


def read_npu_info(sys_root: Path = Path("/sys")) -> NpuInfo:
    info = NpuInfo()
    debug_npu = sys_root / "kernel" / "debug" / "rknpu"

    ver_text, _ = _read_text(debug_npu / "version")
    if ver_text:
        info.version = ver_text

    load_text, denied = _read_text(debug_npu / "load")
    if denied:
        info.load_permission_denied = True
    elif load_text:
        info.core_loads = parse_npu_load(load_text)

    devfreq_dir = sys_root / "class" / "devfreq"
    npu_devfreq: Path | None = None
    if devfreq_dir.is_dir():
        for entry in sorted(devfreq_dir.iterdir()):
            if "npu" in entry.name.lower():
                npu_devfreq = entry
                break
    if npu_devfreq is not None:
        cur, _ = _read_text(npu_devfreq / "cur_freq")
        if cur and cur.isdigit():
            info.cur_freq_hz = int(cur)
        mx, _ = _read_text(npu_devfreq / "max_freq")
        if mx and mx.isdigit():
            info.max_freq_hz = int(mx)
        gov, _ = _read_text(npu_devfreq / "governor")
        if gov:
            info.governor = gov
    return info


def read_thermals(sys_root: Path = Path("/sys")) -> list[tuple[str, float]]:
    thermal_dir = sys_root / "class" / "thermal"
    if not thermal_dir.is_dir():
        return []
    zones: list[tuple[str, float]] = []
    for entry in sorted(thermal_dir.glob("thermal_zone*")):
        ztype, _ = _read_text(entry / "type")
        ztemp, _ = _read_text(entry / "temp")
        if ztype and ztemp:
            try:
                zones.append((ztype, int(ztemp) / 1000.0))
            except ValueError:
                pass
    return zones


def read_rkllm_processes(
    proc_root: Path = Path("/proc"),
    *,
    exclude_pid: int | None = None,
) -> list[ProcessInfo]:
    if exclude_pid is None:
        exclude_pid = os.getpid()
    found: list[ProcessInfo] = []
    if not proc_root.is_dir():
        return found
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == exclude_pid:
            continue
        try:
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if not raw:
            continue
        argv = [
            part.decode("utf-8", errors="replace")
            for part in raw.split(b"\x00")
            if part
        ]
        if not argv:
            continue
        exe = Path(argv[0]).name.lower()
        if exe in ("sh", "bash", "zsh", "fish", "dash", "watch"):
            continue
        joined = " ".join(argv)
        lower = joined.lower()
        if "rkllm" not in lower:
            continue
        # Skip other rkllm top/monitor dashboards
        if any(tok == "top" for tok in argv[1:4]):
            continue
        status_text, _ = _read_text(entry / "status")
        rss, hwm, swap, threads = (
            parse_proc_status(status_text) if status_text else (0, 0, 0, 0)
        )
        found.append(
            ProcessInfo(
                pid=pid,
                cmdline=joined,
                rss_kb=rss,
                hwm_kb=hwm,
                swap_kb=swap,
                threads=threads,
            )
        )
    found.sort(key=lambda p: p.rss_kb, reverse=True)
    return found


def fetch_server_health(
    url: str | None,
    timeout: float = 0.35,
    *,
    api_key: str | None = None,
) -> dict[str, Any] | None:
    if not url:
        return None
    eff_key = api_key if api_key is not None else (os.environ.get("RKLLM_API_KEY") or "").strip()
    headers = {"Authorization": f"Bearer {eff_key}"} if eff_key else {}
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return None


def collect_snapshot(
    *,
    prev_cpu: tuple[int, int] | None = None,
    health_url: str | None = "http://127.0.0.1:8080/health",
    proc_root: Path = Path("/proc"),
    sys_root: Path = Path("/sys"),
) -> tuple[Snapshot, tuple[int, int] | None]:
    mem_text, _ = _read_text(proc_root / "meminfo")
    memory = parse_meminfo(mem_text) if mem_text else MemoryInfo()

    uptime_text, _ = _read_text(proc_root / "uptime")
    uptime_s = 0.0
    if uptime_text:
        try:
            uptime_s = float(uptime_text.split()[0])
        except ValueError:
            uptime_s = 0.0

    load_avg = (0.0, 0.0, 0.0)
    load_text, _ = _read_text(proc_root / "loadavg")
    if load_text:
        parts = load_text.split()
        if len(parts) >= 3:
            try:
                load_avg = (float(parts[0]), float(parts[1]), float(parts[2]))
            except ValueError:
                pass

    cur_cpu = read_cpu_totals(proc_root)
    cpu_pct: float | None = None
    if prev_cpu is not None and cur_cpu is not None:
        dt = cur_cpu[0] - prev_cpu[0]
        di = cur_cpu[1] - prev_cpu[1]
        if dt > 0:
            cpu_pct = max(0.0, min(100.0, 100.0 * (dt - di) / dt))

    snap = Snapshot(
        hostname=socket.gethostname(),
        timestamp=time.strftime("%H:%M:%S"),
        uptime_s=uptime_s,
        load_avg=load_avg,
        memory=memory,
        cpu_percent=cpu_pct,
        npu=read_npu_info(sys_root),
        thermals=read_thermals(sys_root),
        processes=read_rkllm_processes(proc_root),
        server_health=fetch_server_health(health_url),
    )
    return snap, cur_cpu


def _bar(pct: float, width: int = 24, *, color: bool = True) -> str:
    clamped = max(0.0, min(100.0, pct))
    filled = int(round(clamped / 100.0 * width))
    bar = "█" * filled + "░" * (width - filled)
    if not color:
        return f"[{bar}]"
    if clamped >= 85.0:
        code = "\033[31m"  # red
    elif clamped >= 65.0:
        code = "\033[33m"  # yellow
    else:
        code = "\033[32m"  # green
    return f"{code}[{bar}]\033[0m"


def _fmt_gb(kb: int) -> str:
    return f"{kb / (1024 * 1024):.2f} GiB"


def _fmt_ms(ms: float) -> str:
    if ms >= 1000.0:
        return f"{ms / 1000.0:.1f}s"
    return f"{ms:.0f}ms"


def _fmt_int(value: int) -> str:
    return f"{int(value):,}"


def _health_poll_interval(
    cached_health: dict[str, Any] | None,
    *,
    interval: float,
    health_interval: float,
) -> float:
    eff_health = max(0.2, float(health_interval))
    if not cached_health:
        return eff_health
    stats = cached_health.get("stats")
    has_active = isinstance(stats, dict) and bool(stats.get("active"))
    is_busy = bool(
        cached_health.get("busy")
        or cached_health.get("queued")
        or cached_health.get("switching_to")
        or has_active
    )
    if is_busy:
        return min(eff_health, max(0.2, float(interval)))
    return eff_health


def _format_server_stats_lines(
    health: dict[str, Any],
    *,
    color: bool = True,
) -> list[str]:
    stats = health.get("stats")
    if not isinstance(stats, dict):
        return []

    dim = "\033[2m" if color else ""
    green = "\033[32m" if color else ""
    yellow = "\033[33m" if color else ""
    red = "\033[31m" if color else ""
    reset = "\033[0m" if color else ""

    lines: list[str] = []
    active = stats.get("active")
    last = stats.get("last")
    totals = stats.get("totals")

    if isinstance(active, dict):
        p_tok = active.get("prompt_tokens")
        p_chars = active.get("prompt_chars")
        if p_tok is not None:
            in_str = f"in {_fmt_int(p_tok)} tok"
        elif p_chars is not None:
            est_tok = max(1, round(p_chars / 4)) if p_chars > 0 else 0
            in_str = f"in ~{_fmt_int(est_tok)} tok ({_fmt_int(p_chars)} ch)"
        else:
            in_str = "in ?"

        out_tok = int(active.get("completion_tokens") or 0)
        out_str = f"out {_fmt_int(out_tok)} tok"

        meta: list[str] = []
        gen_tps = active.get("generate_tokens_per_sec")
        phase = str(active.get("phase") or "").lower()
        if gen_tps is not None and gen_tps > 0:
            meta.append(f"{gen_tps:.1f} tok/s")
        elif phase == "vision":
            meta.append("vision")
        elif phase == "prefill":
            meta.append("prefilling")
        ttft_ms = active.get("ttft_ms")
        if ttft_ms is not None:
            meta.append(f"TTFT {_fmt_ms(float(ttft_ms))}")
        elapsed_ms = active.get("elapsed_ms")
        if elapsed_ms is not None:
            meta.append(f"elapsed {_fmt_ms(float(elapsed_ms))}")
        meta_str = f"  {dim}({', '.join(meta)}){reset}" if meta else ""
        lines.append(f"  {green}Active{reset}  {in_str}  {out_str}{meta_str}")

    if isinstance(last, dict):
        p_tok = int(last.get("prompt_tokens") or 0)
        cached_tok = int(last.get("cached_tokens") or 0)
        c_tok = int(last.get("completion_tokens") or 0)
        p_ms = float(last.get("prefill_time_ms") or 0.0)
        p_tps = float(last.get("prefill_tokens_per_sec") or 0.0)
        g_ms = float(last.get("generate_time_ms") or 0.0)
        g_tps = float(last.get("generate_tokens_per_sec") or 0.0)
        kv_size = int(last.get("kv_cache_size") or 0)
        max_ctx = int(health.get("max_context_len") or 0)
        status = str(last.get("status") or "ok")

        in_part = f"in {_fmt_int(p_tok)} tok"
        in_meta: list[str] = []
        if cached_tok > 0:
            in_meta.append(f"{_fmt_int(cached_tok)} cached")
        if p_ms > 0.0:
            in_meta.append(f"{p_tps:.1f} tok/s")
            in_meta.append(_fmt_ms(p_ms))
        if in_meta:
            in_part += f" ({', '.join(in_meta)})"
        out_part = f"out {_fmt_int(c_tok)} tok"
        if g_ms > 0.0:
            out_part += f" ({g_tps:.1f} tok/s, {_fmt_ms(g_ms)})"

        extras: list[str] = []
        if kv_size > 0:
            if max_ctx > 0:
                kv_pct = 100.0 * kv_size / max_ctx
                extras.append(
                    f"kv {_fmt_int(kv_size)}/{_fmt_int(max_ctx)} ({kv_pct:.0f}%)"
                )
            else:
                extras.append(f"kv {_fmt_int(kv_size)}")
        if status == "aborted":
            extras.append(f"{yellow}[aborted]{reset}")
        elif status == "error":
            extras.append(f"{red}[error]{reset}")

        extra_str = f"  {'  '.join(extras)}" if extras else ""
        lines.append(f"  Last    {in_part}  {out_part}{extra_str}")

    if isinstance(totals, dict):
        reqs = int(totals.get("requests") or 0)
        if reqs > 0:
            aborted = int(totals.get("aborted") or 0)
            errors = int(totals.get("errors") or 0)
            p_tot = int(totals.get("prompt_tokens") or 0)
            cached_tot = int(totals.get("cached_tokens") or 0)
            c_tot = int(totals.get("completion_tokens") or 0)
            avg_p = float(totals.get("avg_prefill_tokens_per_sec") or 0.0)
            avg_g = float(totals.get("avg_generate_tokens_per_sec") or 0.0)

            req_label = f"{_fmt_int(reqs)} {'req' if reqs == 1 else 'reqs'}"
            bad_parts: list[str] = []
            if aborted > 0:
                bad_parts.append(f"{_fmt_int(aborted)} abort")
            if errors > 0:
                bad_parts.append(f"{_fmt_int(errors)} err")
            if bad_parts:
                req_label += f" ({', '.join(bad_parts)})"

            cached_part = ""
            if cached_tot > 0 and p_tot > 0:
                hit_pct = 100.0 * cached_tot / p_tot
                cached_part = f" ({_fmt_int(cached_tot)} cached, {hit_pct:.0f}%)"

            avg_part = ""
            if avg_p > 0.0 or avg_g > 0.0:
                avg_part = f"  {dim}avg {avg_p:.1f} / {avg_g:.1f} tok/s{reset}"
            lines.append(
                f"  Totals  {req_label}  in {_fmt_int(p_tot)} tok{cached_part}  "
                f"out {_fmt_int(c_tot)} tok{avg_part}"
            )
        elif not lines:
            lines.append(f"  Tokens  {dim}no requests yet{reset}")

    return lines


def _fmt_uptime(seconds: float) -> str:
    total = int(seconds)
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    mins, _ = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours}h {mins}m"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{mins}m"


def render_dashboard(
    snap: Snapshot,
    *,
    interval: float = 1.0,
    color: bool = True,
) -> str:
    bold = "\033[1m" if color else ""
    dim = "\033[2m" if color else ""
    cyan = "\033[36m" if color else ""
    yellow = "\033[33m" if color else ""
    reset = "\033[0m" if color else ""

    lines: list[str] = []
    lines.append(
        f"{bold}{cyan}RKLLM Monitor{reset}  "
        f"{snap.hostname}  |  {snap.timestamp}  |  "
        f"up {_fmt_uptime(snap.uptime_s)}  |  "
        f"load {snap.load_avg[0]:.2f} {snap.load_avg[1]:.2f} {snap.load_avg[2]:.2f}"
    )
    lines.append(f"{dim}{'─' * 72}{reset}")

    # Memory & Swap
    mem = snap.memory
    mem_pct = (100.0 * mem.used_kb / mem.total_kb) if mem.total_kb > 0 else 0.0
    lines.append(f"{bold}Memory{reset}")
    lines.append(
        f"  RAM   {_bar(mem_pct, color=color)} {mem_pct:5.1f}%  "
        f"{_fmt_gb(mem.used_kb)} / {_fmt_gb(mem.total_kb)}  "
        f"(avail {_fmt_gb(mem.available_kb)})"
    )
    if mem.swap_total_kb > 0:
        swap_pct = 100.0 * mem.swap_used_kb / mem.swap_total_kb
        warn = f"  {yellow}SWAPPING{reset}" if mem.swap_used_kb > 0 else ""
        lines.append(
            f"  Swap  {_bar(swap_pct, color=color)} {swap_pct:5.1f}%  "
            f"{_fmt_gb(mem.swap_used_kb)} / {_fmt_gb(mem.swap_total_kb)}{warn}"
        )

    # CPU
    if snap.cpu_percent is not None:
        lines.append(
            f"  CPU   {_bar(snap.cpu_percent, color=color)} {snap.cpu_percent:5.1f}%"
        )

    # NPU
    lines.append("")
    npu_meta: list[str] = []
    if snap.npu.cur_freq_hz is not None:
        cur_mhz = snap.npu.cur_freq_hz / 1_000_000.0
        if snap.npu.max_freq_hz:
            max_mhz = snap.npu.max_freq_hz / 1_000_000.0
            npu_meta.append(f"{cur_mhz:.0f}/{max_mhz:.0f} MHz")
        else:
            npu_meta.append(f"{cur_mhz:.0f} MHz")
    if snap.npu.governor:
        npu_meta.append(f"gov={snap.npu.governor}")
    if snap.npu.version:
        npu_meta.append(snap.npu.version)
    meta_str = f"  {dim}({', '.join(npu_meta)}){reset}" if npu_meta else ""
    lines.append(f"{bold}RK3588 NPU{reset}{meta_str}")

    if snap.npu.core_loads:
        for name, pct in snap.npu.core_loads:
            lines.append(f"  {name:<5} {_bar(float(pct), color=color)} {pct:5.1f}%")
    elif snap.npu.load_permission_denied:
        lines.append(
            f"  {yellow}Permission denied reading /sys/kernel/debug/rknpu/load "
            f"(run with devel-su or sudo){reset}"
        )
    else:
        lines.append(f"  {dim}rknpu debugfs unavailable on this host{reset}")

    # Thermals
    if snap.thermals:
        # Prioritize NPU/CPU/SoC zones, cap at 6 concise entries
        preferred = [
            z
            for z in snap.thermals
            if any(
                k in z[0].lower()
                for k in ("npu", "bigcore", "littlecore", "soc", "gpu", "center")
            )
        ]
        shown = (preferred or snap.thermals)[:6]
        t_str = "  ".join(f"{name}: {temp:.1f}°C" for name, temp in shown)
        lines.append(f"  Temps {dim}{t_str}{reset}")

    # Server /health
    lines.append("")
    lines.append(f"{bold}RKLLM Server & Processes{reset}")
    if snap.server_health:
        h = snap.server_health
        stats_obj = h.get("stats") if isinstance(h.get("stats"), dict) else None
        active_obj = stats_obj.get("active") if isinstance(stats_obj, dict) else None
        if h.get("switching_to"):
            state = f"SWITCHING->{h['switching_to']}"
        elif isinstance(active_obj, dict) and active_obj.get("phase"):
            phase_map = {
                "vision": "VISION",
                "prefill": "PREFILL",
                "generate": "GEN",
            }
            phase_key = str(active_obj["phase"]).lower()
            state = f"BUSY:{phase_map.get(phase_key, phase_key.upper())}"
        else:
            state = "BUSY" if h.get("busy") else "IDLE"
        pc = h.get("prompt_cache") if isinstance(h.get("prompt_cache"), dict) else None
        cache_tag = ""
        if pc is not None:
            pc_entries = int(pc.get("entries") or 0)
            if pc_entries > 0:
                cache_tag = f"  cache={pc_entries}"
            elif h.get("prefix_cache"):
                cache_tag = "  cache=mem"
        q_obj = h.get("queue") if isinstance(h.get("queue"), dict) else None
        q_depth = int(h.get("queued") or 0)
        q_detail = f"queued={q_depth}"
        if q_obj and q_depth > 0:
            oldest_ms = float(q_obj.get("oldest_wait_ms") or 0.0)
            if oldest_ms >= 1000.0:
                q_detail += f" (wait {_fmt_ms(oldest_ms)})"
        res_list = h.get("resident_models")
        res_tag = (
            f"  res={len(res_list)}"
            if isinstance(res_list, list) and len(res_list) > 1
            else ""
        )
        vis_mode = h.get("vision_mode")
        vis_tag = (
            f"  vis={vis_mode}({int(h.get('vision_loaded_count') or 0)})"
            if vis_mode
            else ""
        )
        lines.append(
            f"  Server  {h.get('model', '?')}  [{state}, {q_detail}]  "
            f"ctx={h.get('max_context_len', '?')}  tpl={h.get('chat_template', '?')}  "
            f"ckpt={'on' if h.get('checkpoint') else 'off'}{cache_tag}{res_tag}{vis_tag}  "
            f"webui={'on' if h.get('webui') else 'off'}"
        )
        lines.extend(_format_server_stats_lines(h, color=color))
    else:
        lines.append(f"  Server  {dim}not reachable{reset}")

    if snap.processes:
        for proc in snap.processes[:5]:
            cmd = proc.cmdline if len(proc.cmdline) <= 52 else proc.cmdline[:49] + "..."
            lines.append(
                f"  PID {proc.pid:<6} RSS {_fmt_gb(proc.rss_kb):>9}  "
                f"Peak {_fmt_gb(proc.hwm_kb):>9}  "
                f"Swap {_fmt_gb(proc.swap_kb):>9}  {dim}{cmd}{reset}"
            )
    else:
        lines.append(f"  {dim}No active rkllm process detected{reset}")

    lines.append(f"{dim}{'─' * 72}{reset}")
    lines.append(f"{dim}Refreshing every {interval:.1f}s · Ctrl+C to exit{reset}")
    return "\n".join(lines)


def run_monitor(
    *,
    interval: float = 1.0,
    health_url: str | None = "http://127.0.0.1:8080/health",
    health_interval: float = 5.0,
    once: bool = False,
) -> None:
    is_tty = sys.stdout.isatty()
    prev_cpu = read_cpu_totals()
    if once:
        if prev_cpu is not None:
            time.sleep(0.1)
        snap, _ = collect_snapshot(prev_cpu=prev_cpu, health_url=health_url)
        print(render_dashboard(snap, interval=interval, color=is_tty))
        return

    cached_health: dict | None = None
    last_health_poll: float = 0.0

    try:
        if is_tty:
            sys.stdout.write("\033[?25l")  # hide cursor
        while True:
            now = time.monotonic()
            eff_health_interval = _health_poll_interval(
                cached_health,
                interval=interval,
                health_interval=health_interval,
            )
            should_poll_health = bool(health_url) and (
                last_health_poll == 0.0
                or (now - last_health_poll) >= eff_health_interval
            )
            snap, prev_cpu = collect_snapshot(
                prev_cpu=prev_cpu,
                health_url=health_url if should_poll_health else None,
            )
            if should_poll_health:
                cached_health = snap.server_health
                last_health_poll = now
            elif health_url:
                snap.server_health = cached_health
            frame = render_dashboard(snap, interval=interval, color=is_tty)
            if is_tty:
                sys.stdout.write("\033[H\033[2J")
            sys.stdout.write(frame + "\n")
            sys.stdout.flush()
            time.sleep(max(0.2, interval))
    except KeyboardInterrupt:
        pass
    finally:
        if is_tty:
            sys.stdout.write("\033[?25h")  # restore cursor
            sys.stdout.flush()
