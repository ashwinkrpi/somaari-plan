from flask import Blueprint, jsonify, request

from .. import config

bp = Blueprint("settings", __name__)


def _payload():
    raw = config.load_toml()
    host, port, threads = config.resolve_server(raw=raw)
    return {"ai": config.load_ai(raw=raw), "providers": list(config.GENERATE_PROVIDERS), "modes": list(config.MODES),
            "ui": config.load_ui(raw=raw), "date_formats": list(config.DATE_FORMATS),
            "plan": config.load_plan(raw=raw),
            "server": {"host": host, "port": port, "threads": threads, "note": "Changing these needs a restart."}}


@bp.get("/api/settings")
def get_settings():
    return jsonify(_payload())


@bp.put("/api/settings")
def put_settings():
    data = request.get_json(silent=True) or {}
    try:   # validate everything before writing anything
        has_sub = any(k in data for k in ("ai", "ui", "plan"))
        ai = config.validate_ai(data["ai"]) if "ai" in data else (None if has_sub else config.validate_ai(data))
        ui = config.validate_ui(data["ui"]) if "ui" in data else None
        plan = config.validate_plan(data["plan"]) if "plan" in data else None
    except config.ConfigError as e:
        return jsonify({"error": str(e)}), 400
    updates = {}
    if ai is not None:
        updates["ai"] = ai
    if ui is not None:
        updates["ui"] = ui
    if plan is not None:
        updates["plan"] = plan
    config.save_sections(updates)
    return jsonify(_payload())
