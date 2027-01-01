"""Config: config.toml + env + CLI. Precedence: CLI > env > config.toml > defaults."""
import os
import threading
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULTS = {"host": "0.0.0.0", "port": 8710, "threads": 4}
_TOML_CACHE = {}
_TOML_LOCK = threading.Lock()


class ConfigError(ValueError):
    pass


def config_path():
    return Path(os.environ.get("SOMAARI_CONFIG") or ROOT / "config.toml")


def load_toml(path=None):
    path = Path(path) if path else config_path()
    with _TOML_LOCK:
        return _load_toml_unlocked(path)


def validate_port(value):
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise ConfigError(f"Invalid port {value!r}: must be a number 1024-65535.")
    if not 1024 <= port <= 65535:
        raise ConfigError(f"Invalid port {port}: must be between 1024 and 65535.")
    return port


def resolve_server(cli_host=None, cli_port=None, env=None, toml_path=None, raw=None):
    env = os.environ if env is None else env
    server = (load_toml(toml_path) if raw is None else raw).get("server", {})
    host = cli_host or env.get("SOMAARI_HOST") or server.get("host") or DEFAULTS["host"]
    port = cli_port or env.get("SOMAARI_PORT") or server.get("port") or DEFAULTS["port"]
    threads = int(server.get("threads", DEFAULTS["threads"]))
    return host, validate_port(port), threads


# ---- AI settings ([ai] in config.toml) ----
MODES = ("jev", "llm", "off")
GENERATE_PROVIDERS = ("openrouter_free", "gemini_api", "openai_compat")
AI_DEFAULTS = {
    "mode": "jev",
    "jev_model": "jev-latest",
    "generate_chain": ["openrouter_free"],
    "openai_base_url": "https://api.openai.com/v1",   # any OpenAI-compatible /chat/completions server
    "rewrite_prose": True,
    "timeout_s": 60,
    "thresholds": {"task_accept": 0.70, "task_review": 0.40, "confidence_review": 0.60},
    # Model each generate provider asks for (D-16). Defaults never use Claude models (D-02).
    "models": {"openrouter_free": "openrouter/free", "gemini_api": "gemini-2.0-flash", "openai_compat": "gpt-4o-mini"},
}
MODEL_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._/:@")


def load_ai(path=None, raw=None):
    raw = (load_toml(path) if raw is None else raw).get("ai", {})
    ai = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
          for k, v in AI_DEFAULTS.items()}
    for k, v in raw.items():
        if k in ("thresholds", "models") and isinstance(v, dict):
            ai[k].update(v)
        elif k in ai:
            ai[k] = v
    return ai


def validate_ai(data):
    """Return a clean [ai] dict or raise ConfigError."""
    if not isinstance(data, dict):
        raise ConfigError("ai settings must be an object.")
    out = load_ai()
    if "mode" in data:
        if data["mode"] not in MODES:
            raise ConfigError("mode must be jev, llm or off.")
        out["mode"] = data["mode"]
    if "jev_model" in data:
        m = data["jev_model"]
        if not isinstance(m, str) or not m.strip() or len(m) > 60 or not m.replace("-", "").replace(".", "").replace("_", "").isalnum():
            raise ConfigError("jev_model must be a short model name such as jev-latest.")
        out["jev_model"] = m.strip()
    if "generate_chain" in data:
        c = data["generate_chain"]
        if not isinstance(c, list) or len(set(c)) != len(c) or any(x not in GENERATE_PROVIDERS for x in c):
            raise ConfigError("generate_chain must be a list of: " + ", ".join(GENERATE_PROVIDERS) + ".")
        out["generate_chain"] = list(c)
    if "openai_base_url" in data:
        u = data["openai_base_url"]
        if not isinstance(u, str) or not u.startswith(("http://", "https://")) or len(u) > 200 or any(c.isspace() for c in u):
            raise ConfigError("openai_base_url must be an http(s) URL such as https://api.openai.com/v1.")
        out["openai_base_url"] = u.rstrip("/")
    for k, v in (data.get("models") or {}).items():
        if k not in GENERATE_PROVIDERS:
            raise ConfigError(f"Unknown provider {k!r} in models.")
        if not isinstance(v, str) or not v.strip() or len(v) > 100 or not set(v.strip()) <= MODEL_CHARS:
            raise ConfigError(f"Model for {k} must be a model id such as openrouter/free.")
        out["models"][k] = v.strip()
    if "rewrite_prose" in data:
        if not isinstance(data["rewrite_prose"], bool):
            raise ConfigError("rewrite_prose must be true or false.")
        out["rewrite_prose"] = data["rewrite_prose"]
    if "timeout_s" in data:
        t = data["timeout_s"]
        if isinstance(t, bool) or not isinstance(t, int) or not 5 <= t <= 300:
            raise ConfigError("timeout_s must be a whole number from 5 to 300.")
        out["timeout_s"] = t
    for k, v in (data.get("thresholds") or {}).items():
        if k not in out["thresholds"]:
            raise ConfigError(f"Unknown threshold {k!r}.")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
            raise ConfigError(f"{k} must be a number from 0 to 1.")
        out["thresholds"][k] = float(v)
    th = out["thresholds"]
    if th["task_review"] > th["task_accept"]:
        raise ConfigError("task_review cannot be higher than task_accept.")
    return out


# ---- UI settings ([ui] in config.toml) ----
DATE_FORMATS = ("dd/mm/yyyy", "mm/dd/yyyy", "yyyy-mm-dd")
UI_DEFAULTS = {"date_format": "dd/mm/yyyy"}


def load_ui(path=None, raw=None):
    raw = (load_toml(path) if raw is None else raw).get("ui", {})
    ui = dict(UI_DEFAULTS)
    if raw.get("date_format") in DATE_FORMATS:
        ui["date_format"] = raw["date_format"]
    return ui


def validate_ui(data):
    if not isinstance(data, dict):
        raise ConfigError("ui must be an object.")
    out = dict(UI_DEFAULTS)
    for k, v in data.items():
        if k not in UI_DEFAULTS:
            raise ConfigError(f"Unknown ui setting {k!r}.")
        if k == "date_format" and v not in DATE_FORMATS:
            raise ConfigError("date_format must be one of: " + ", ".join(DATE_FORMATS) + ".")
        out[k] = v
    return out


# ---- Plan / Auto schedule settings ([plan] in config.toml, D-26) ----
PLAN_DEFAULTS = {"capacity": 4, "weekends": False}


def load_plan(path=None, raw=None):
    raw = (load_toml(path) if raw is None else raw).get("plan", {})
    plan = dict(PLAN_DEFAULTS)
    cap = raw.get("capacity")
    if isinstance(cap, int) and not isinstance(cap, bool) and 1 <= cap <= 20:
        plan["capacity"] = cap
    if isinstance(raw.get("weekends"), bool):
        plan["weekends"] = raw["weekends"]
    return plan


def validate_plan(data):
    if not isinstance(data, dict):
        raise ConfigError("plan must be an object.")
    out = load_plan()
    for k, v in data.items():
        if k not in PLAN_DEFAULTS:
            raise ConfigError(f"Unknown plan setting {k!r}.")
        if k == "capacity":
            if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 20:
                raise ConfigError("capacity must be a whole number from 1 to 20.")
            out["capacity"] = v
        elif k == "weekends":
            if not isinstance(v, bool):
                raise ConfigError("weekends must be true or false.")
            out["weekends"] = v
    return out


def _toml_val(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, list):
        return "[" + ", ".join(_toml_val(x) for x in v) + "]"
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def dump_toml(data, prefix=""):
    lines = [f"{k} = {_toml_val(v)}" for k, v in data.items() if not isinstance(v, dict)]
    out = "\n".join(lines) + ("\n" if lines else "")
    for k, v in data.items():
        if isinstance(v, dict):
            name = f"{prefix}.{k}" if prefix else k
            out += f"\n[{name}]\n" + dump_toml(v, name)
    return out


def _write_toml(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(dump_toml(data), encoding="utf-8")
    tmp.replace(path)
    _TOML_CACHE.pop(str(path), None)


def save_ai(ai, path=None):
    save_section("ai", ai, path)


def save_sections(updates, path=None):
    """Replace one or more [section] blocks in config.toml in a single atomic write."""
    if not updates:
        return
    path = Path(path) if path else config_path()
    with _TOML_LOCK:
        existing = _load_toml_unlocked(path)
        if all(existing.get(k) == v for k, v in updates.items()):
            return
        data = dict(existing)
        data.update(updates)
        _write_toml(path, data)


def _load_toml_unlocked(path):
    """Read TOML for callers already holding _TOML_LOCK."""
    try:
        st = path.stat()
    except OSError:
        return {}
    key = str(path)
    stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
    cached = _TOML_CACHE.get(key)
    if cached and cached[0] == stamp and (time.time_ns() - st.st_mtime_ns) >= 50_000_000:
        return cached[1]
    with path.open("rb") as f:
        data = tomllib.load(f)
    if len(_TOML_CACHE) >= 16:
        _TOML_CACHE.clear()
    _TOML_CACHE[key] = (stamp, data)
    return data


def save_section(name, values, path=None):
    """Replace one [section] of config.toml, keeping the others ([server], [ai], [ui])."""
    save_sections({name: values}, path)


# ---- Plugin settings ([plugins.<name>] in config.toml, D-21) ----
def load_plugin(name, path=None):
    section = load_toml(path).get("plugins", {}).get(name, {})
    return dict(section) if isinstance(section, dict) else {}


def save_plugin(name, values, path=None):
    """Replace [plugins.<name>], keeping every other section and plugin."""
    path = Path(path) if path else config_path()
    with _TOML_LOCK:
        existing = _load_toml_unlocked(path)
        cur_plugins = existing.get("plugins") if isinstance(existing.get("plugins"), dict) else {}
        if cur_plugins.get(name) == values:
            return
        data = dict(existing)
        plugins = dict(cur_plugins)
        plugins[name] = values
        data["plugins"] = plugins
        _write_toml(path, data)


def load_dotenv(path=None):
    """Load KEY=VALUE lines from .env into os.environ (existing env wins)."""
    path = Path(path) if path else ROOT / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
