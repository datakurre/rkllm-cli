from pathlib import Path
from tonttu.client import DEFAULT_SERVER_URL
from tonttu.client import normalize_base_url
from tonttu.client import TonttuError
from typing import Any
from typing import Callable
import getpass
import json
import os
import sys
import tomllib


def default_config_path() -> Path:
    """Return the default tonttu config file path (~/.config/tonttu/config.toml)."""
    env_path = os.environ.get("TONTTU_CONFIG", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    xdg_home = os.environ.get("XDG_CONFIG_HOME", "").strip()
    base = Path(xdg_home).expanduser() if xdg_home else (Path.home() / ".config")
    return base / "tonttu" / "config.toml"


def load_config_file(path: Path) -> dict[str, Any]:
    """Load settings from a TOML config file if it exists."""
    if not path.exists():
        return {}
    if not path.is_file():
        raise TonttuError(f"Config path is not a file: {path}")
    try:
        raw = path.read_text(encoding="utf-8")
        data = tomllib.loads(raw)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise TonttuError(f"Failed to read config file {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise TonttuError(f"Config file {path} must be a TOML table.")
    return data


def save_config_file(
    path: Path,
    *,
    url: str,
    model: str | None = None,
    api_key: str | None = None,
) -> Path:
    """Write tonttu config to TOML, restricting permissions if api_key is stored."""
    norm_url = normalize_base_url(url)
    lines = [
        "# tonttu client configuration",
        f"url = {json.dumps(norm_url)}",
    ]
    if model and model.strip():
        lines.append(f"model = {json.dumps(model.strip())}")
    if api_key and api_key.strip():
        lines.append(f"api_key = {json.dumps(api_key.strip())}")
    content = "\n".join(lines) + "\n"

    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp_path = path.parent / f".{path.name}.{os.getpid()}.tmp"
    fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return path


def _default_prompt_input(prompt_text: str, *, secret: bool = False) -> str:
    if secret:
        return getpass.getpass(prompt_text, stream=sys.stderr)
    sys.stderr.write(prompt_text)
    sys.stderr.flush()
    return sys.stdin.readline().rstrip("\r\n")


def prompt_and_save_config(
    path: Path,
    *,
    existing: dict[str, Any] | None = None,
    input_fn: Callable[..., str] | None = None,
) -> dict[str, Any]:
    """Interactively prompt for server URL, default model, and optional API key."""
    ask = input_fn or _default_prompt_input
    cur = existing or {}
    cur_url = str(cur.get("url") or DEFAULT_SERVER_URL)
    cur_model = str(cur.get("model") or "")

    sys.stderr.write(f"Configuring tonttu ({path}):\n")
    sys.stderr.flush()

    while True:
        raw_url = ask(f"Server URL [{cur_url}]: ", secret=False).strip()
        chosen_url = raw_url or cur_url
        try:
            chosen_url = normalize_base_url(chosen_url)
            break
        except TonttuError as exc:
            sys.stderr.write(f"Invalid URL: {exc}\n")

    model_hint = f" [{cur_model}]" if cur_model else " (optional, Enter for server default)"
    raw_model = ask(f"Default model{model_hint}: ", secret=False).strip()
    chosen_model = raw_model or cur_model or None

    raw_key = ask("API key (optional, Enter for none): ", secret=True).strip()
    chosen_key = raw_key or (str(cur["api_key"]).strip() if cur.get("api_key") else None)

    save_config_file(
        path,
        url=chosen_url,
        model=chosen_model,
        api_key=chosen_key,
    )
    sys.stderr.write(f"Saved configuration to {path}\n")

    result: dict[str, Any] = {"url": chosen_url}
    if chosen_model:
        result["model"] = chosen_model
    if chosen_key:
        result["api_key"] = chosen_key
    return result


def should_prompt_first_run(
    config_path: Path,
    *,
    cli_url: str | None = None,
    is_tty: bool | None = None,
) -> bool:
    """Return True when config_path is missing and user is running interactively."""
    if config_path.exists():
        return False
    if cli_url and cli_url.strip():
        return False
    if os.environ.get("RKLLM_URL") or os.environ.get("RKLLM_API_URL"):
        return False
    if is_tty is None:
        is_tty = sys.stdin.isatty() and sys.stderr.isatty()
    return bool(is_tty)
