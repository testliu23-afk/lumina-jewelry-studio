#!/usr/bin/env python3
"""LUMINA Jewelry Studio — dependency-free local web server.

Secrets stay server-side in environment variables. The server proxies the
Chaomo image API, publishes to Facebook Pages, and exposes an enterprise
adapter for approved Xiaohongshu publishing providers.
"""

from __future__ import annotations

import json
import base64
import cgi
import hashlib
import hmac
import mimetypes
import os
import re
import secrets
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
DATA = ROOT / "data"
JOBS_FILE = DATA / "publish_jobs.json"
AUTH_FILE = DATA / "admin_auth.json"
SETTINGS_FILE = DATA / "runtime_settings.json"
IMAGE_CONNECTIONS_FILE = DATA / "image_connections.json"
XHS_IMAGE_CACHE = DATA / "xhs_publish_images"
GENERATED_IMAGE_STORE = DATA / "generated_images"
PUBLISH_MEDIA_STORE = DATA / "publish_media"
VIDEO_REFERENCE_STORE = DATA / "video_references"
DATA.mkdir(exist_ok=True)
XHS_IMAGE_CACHE.mkdir(exist_ok=True)
GENERATED_IMAGE_STORE.mkdir(exist_ok=True)
PUBLISH_MEDIA_STORE.mkdir(exist_ok=True)
VIDEO_REFERENCE_STORE.mkdir(exist_ok=True)


def load_local_env() -> None:
    """Load an optional .env without overriding real environment variables."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_local_env()

SETTING_KEYS = {
    "IMAGE_API_BASE_URL", "IMAGE_API_KEY", "IMAGE_DEFAULT_MODEL",
    "LLM_API_BASE_URL", "LLM_API_KEY", "LLM_MODEL",
    "FACEBOOK_PUBLISH_MODE", "FACEBOOK_MCP_ENDPOINT", "FACEBOOK_MCP_ACCESS_TOKEN",
    "FACEBOOK_GRAPH_VERSION", "FACEBOOK_GRAPH_BASE_URL", "FACEBOOK_PAGE_ID",
    "FACEBOOK_PAGE_ACCESS_TOKEN", "XHS_PUBLISH_MODE", "XHS_PUBLISH_ENDPOINT", "XHS_ACCESS_TOKEN",
}
SECRET_KEYS = {"IMAGE_API_KEY", "LLM_API_KEY", "FACEBOOK_PAGE_ACCESS_TOKEN", "FACEBOOK_MCP_ACCESS_TOKEN", "XHS_ACCESS_TOKEN"}


def load_runtime_settings() -> dict[str, str]:
    if not SETTINGS_FILE.exists():
        return {}
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return {key: str(value) for key, value in data.items() if key in SETTING_KEYS and value is not None}
    except (OSError, json.JSONDecodeError):
        return {}


RUNTIME_SETTINGS = load_runtime_settings()


def setting(name: str, default: str = "") -> str:
    return RUNTIME_SETTINGS.get(name, os.getenv(name, default))


def reload_service_config() -> None:
    global IMAGE_BASE, IMAGE_KEY, IMAGE_MODEL, LLM_BASE, LLM_KEY, LLM_MODEL, FB_MODE, FB_MCP_ENDPOINT, FB_MCP_TOKEN, FB_VERSION, FB_BASE, FB_PAGE_ID, FB_TOKEN, XHS_MODE, XHS_ENDPOINT, XHS_TOKEN
    IMAGE_BASE = setting("IMAGE_API_BASE_URL", "https://www.chaomoapi.com/v1").rstrip("/")
    IMAGE_KEY = setting("IMAGE_API_KEY")
    IMAGE_MODEL = setting("IMAGE_DEFAULT_MODEL", "gpt-image2-1K")
    LLM_BASE = setting("LLM_API_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/")
    LLM_KEY = setting("LLM_API_KEY")
    LLM_MODEL = setting("LLM_MODEL", "qwen-plus")
    FB_MODE = setting("FACEBOOK_PUBLISH_MODE", "mcp_http")
    FB_MCP_ENDPOINT = setting("FACEBOOK_MCP_ENDPOINT", "http://127.0.0.1:18070").rstrip("/")
    FB_MCP_TOKEN = setting("FACEBOOK_MCP_ACCESS_TOKEN")
    FB_VERSION = setting("FACEBOOK_GRAPH_VERSION", "v24.0")
    FB_BASE = setting("FACEBOOK_GRAPH_BASE_URL", f"https://graph.facebook.com/{FB_VERSION}").rstrip("/")
    FB_PAGE_ID = setting("FACEBOOK_PAGE_ID")
    FB_TOKEN = setting("FACEBOOK_PAGE_ACCESS_TOKEN")
    XHS_MODE = setting("XHS_PUBLISH_MODE", "mcp_http")
    XHS_ENDPOINT = setting("XHS_PUBLISH_ENDPOINT")
    XHS_TOKEN = setting("XHS_ACCESS_TOKEN")


reload_service_config()

JOBS_LOCK = threading.Lock()
SETTINGS_LOCK = threading.Lock()
IMAGE_CONNECTIONS_LOCK = threading.RLock()
SESSIONS_LOCK = threading.Lock()
AUTH_LOCK = threading.Lock()
SESSIONS: dict[str, dict[str, Any]] = {}
LOGIN_ATTEMPTS: dict[str, list[float]] = {}
MAX_BODY = 35 * 1024 * 1024
MAX_MEDIA_BODY = 1024 * 1024 * 1024
SESSION_TTL_SECONDS = 8 * 60 * 60
PBKDF2_ITERATIONS = 310_000
DEFAULT_ADMIN_USERNAME = os.getenv("DEFAULT_ADMIN_USERNAME", "admin")
DEFAULT_ADMIN_PASSWORD = os.getenv("DEFAULT_ADMIN_PASSWORD", "Admin@123456")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def secure_write_json(path: Path, payload: dict[str, Any]) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    temp.replace(path)


CP1252_BYTES = {
    "\u20ac": 0x80, "\u201a": 0x82, "\u0192": 0x83, "\u201e": 0x84, "\u2026": 0x85,
    "\u2020": 0x86, "\u2021": 0x87, "\u02c6": 0x88, "\u2030": 0x89, "\u0160": 0x8A,
    "\u2039": 0x8B, "\u0152": 0x8C, "\u017d": 0x8E, "\u2018": 0x91, "\u2019": 0x92,
    "\u201c": 0x93, "\u201d": 0x94, "\u2022": 0x95, "\u2013": 0x96, "\u2014": 0x97,
    "\u02dc": 0x98, "\u2122": 0x99, "\u0161": 0x9A, "\u203a": 0x9B, "\u0153": 0x9C,
    "\u017e": 0x9E, "\u0178": 0x9F,
}
MOJIBAKE_RUN_RE = re.compile(r"[\u00a0-\u00ff\u0080-\u009f\u0100-\u017f\u0192\u02c6\u02dc\u2018-\u2026\u2030-\u203a\u20ac\u2122]+")


def _mojibake_score(text: str) -> int:
    return sum(len(match.group(0)) for match in MOJIBAKE_RUN_RE.finditer(text))


def _cjk_score(text: str) -> int:
    return sum(1 for char in text if "\u4e00" <= char <= "\u9fff")


def repair_mojibake_text(value: str) -> str:
    markers = {"\u00c3", "\u00c2", "\u00e2", "\u00e3", "\u00e5", "\u00e6", "\u00e7", "\u00e8", "\u00e9", "\u00e4"}

    def replace(match: re.Match[str]) -> str:
        run = match.group(0)
        if not any(char in markers for char in run):
            return run
        raw = bytearray()
        for char in run:
            code = ord(char)
            if code <= 0xFF:
                raw.append(code)
            elif char in CP1252_BYTES:
                raw.append(CP1252_BYTES[char])
            else:
                return run
        try:
            repaired = raw.decode("utf-8")
        except UnicodeDecodeError:
            return run
        if _cjk_score(repaired) >= _cjk_score(run) and _mojibake_score(repaired) < _mojibake_score(run):
            return repaired
        return run
    return MOJIBAKE_RUN_RE.sub(replace, str(value))


def repair_mojibake_payload(value: Any) -> Any:
    if isinstance(value, str):
        return repair_mojibake_text(value)
    if isinstance(value, list):
        return [repair_mojibake_payload(item) for item in value]
    if isinstance(value, dict):
        return {key: repair_mojibake_payload(item) for key, item in value.items()}
    return value


COMMON_IMAGE_RATIOS = ["1:1", "5:4", "9:16", "21:9", "16:9", "3:2", "4:3", "4:5", "3:4", "2:3"]
MODEL_RATIO_REGISTRY = {
    "gpt-image2-1K": COMMON_IMAGE_RATIOS,
    "gpt-image2-2K-Direct": COMMON_IMAGE_RATIOS,
    "gpt-image2-4K": COMMON_IMAGE_RATIOS,
    "gpt-image2-4K-Stable": ["1:1", "5:4", "9:16", "21:9", "16:9", "4:3", "2:3"],
    "gpt-image2-4K-Direct": COMMON_IMAGE_RATIOS,
    "nano-banana-2": ["1:1", "1:4", "1:8", "2:3", "3:2", "3:4", "4:1", "4:3", "4:5", "5:4", "8:1", "9:16", "16:9", "21:9"],
    "nano-banana-pro": COMMON_IMAGE_RATIOS,
}


def image_store_from_legacy() -> dict[str, Any]:
    if not IMAGE_KEY:
        return {"version": 1, "active_connection_id": "", "connections": []}
    return {
        "version": 1,
        "active_connection_id": "default",
        "connections": [{
            "id": "default",
            "name": "默认生图连接",
            "base_url": IMAGE_BASE,
            "api_key": IMAGE_KEY,
            "default_model": IMAGE_MODEL,
            "models": [],
            "created_at": utc_now(),
            "updated_at": utc_now(),
        }],
    }


def load_image_store() -> dict[str, Any]:
    with IMAGE_CONNECTIONS_LOCK:
        if IMAGE_CONNECTIONS_FILE.exists():
            try:
                saved = json.loads(IMAGE_CONNECTIONS_FILE.read_text(encoding="utf-8"))
                if isinstance(saved.get("connections"), list):
                    return saved
            except (OSError, json.JSONDecodeError):
                pass
        store = image_store_from_legacy()
        secure_write_json(IMAGE_CONNECTIONS_FILE, store)
        return store


def write_image_store(store: dict[str, Any]) -> None:
    with IMAGE_CONNECTIONS_LOCK:
        secure_write_json(IMAGE_CONNECTIONS_FILE, store)


def public_image_model(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(item.get("id", "")),
        "name": str(item.get("name") or item.get("id") or ""),
        "ratios": list(item.get("ratios") or ["1:1"]),
    }


def public_image_connection(item: dict[str, Any], active_id: str) -> dict[str, Any]:
    key_configured = bool(item.get("api_key"))
    return {
        "id": str(item.get("id", "")),
        "name": str(item.get("name") or "未命名连接"),
        "base_url": str(item.get("base_url") or ""),
        "default_model": str(item.get("default_model") or "") if key_configured else "",
        "key_configured": key_configured,
        "models": [public_image_model(model) for model in item.get("models", []) if model.get("id")] if key_configured else [],
        "active": key_configured and str(item.get("id")) == active_id,
        "last_checked_at": item.get("last_checked_at", "") if key_configured else "",
    }


def image_connections_public() -> dict[str, Any]:
    store = load_image_store()
    active_id = str(store.get("active_connection_id") or "")
    connections = [public_image_connection(item, active_id) for item in store.get("connections", [])]
    if connections and not any(item["active"] for item in connections):
        keyed = next((item for item in connections if item["key_configured"]), None)
        if keyed:
            keyed["active"] = True
            active_id = keyed["id"]
        else:
            active_id = ""
    return {"active_connection_id": active_id, "connections": connections}


def find_image_connection(connection_id: str = "", model_id: str = "") -> dict[str, Any] | None:
    store = load_image_store()
    connections = [item for item in store.get("connections", []) if item.get("api_key")]
    if connection_id:
        return next((item for item in connections if str(item.get("id")) == connection_id), None)
    active_id = str(store.get("active_connection_id") or "")
    active = next((item for item in connections if str(item.get("id")) == active_id), None)
    if model_id:
        if active and any(str(model.get("id")) == model_id for model in active.get("models", [])):
            return active
        matched = next((item for item in connections if any(str(model.get("id")) == model_id for model in item.get("models", []))), None)
        if matched:
            return matched
    return active or (connections[0] if connections else None)


def extract_model_ratios(model: dict[str, Any], model_id: str) -> list[str]:
    candidates = [
        model.get("ratios"), model.get("supported_ratios"), model.get("supported_aspect_ratios"),
        (model.get("capabilities") or {}).get("ratios") if isinstance(model.get("capabilities"), dict) else None,
        (model.get("metadata") or {}).get("ratios") if isinstance(model.get("metadata"), dict) else None,
    ]
    for candidate in candidates:
        if isinstance(candidate, list):
            ratios = [str(value).strip() for value in candidate if ":" in str(value)]
            if ratios:
                return list(dict.fromkeys(ratios))
    return list(MODEL_RATIO_REGISTRY.get(model_id, ["1:1"]))


def normalize_remote_models(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw_models = payload.get("data", [])
    if not isinstance(raw_models, list):
        raise ValueError("上游模型列表格式不正确。")
    models = []
    for raw in raw_models:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        model_id = str(raw["id"]).strip()
        models.append({
            "id": model_id,
            "name": str(raw.get("name") or model_id),
            "ratios": extract_model_ratios(raw, model_id),
        })
    if not models:
        raise ValueError("该密钥没有返回可用模型。")
    return models


def discover_connection_models(base_url: str, api_key: str) -> list[dict[str, Any]]:
    status, payload = request_remote(
        f"{base_url.rstrip('/')}/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30,
    )
    if status >= 400:
        raise RuntimeError(payload.get("error", {}).get("message", "图片服务连接失败"))
    return normalize_remote_models(payload)


def save_image_connection(payload: dict[str, Any]) -> dict[str, Any]:
    store = load_image_store()
    connection_id = str(payload.get("id") or uuid.uuid4().hex[:12]).strip()
    existing = next((item for item in store["connections"] if str(item.get("id")) == connection_id), None)
    base_url = str(payload.get("base_url") or (existing or {}).get("base_url") or "").strip().rstrip("/")
    name = str(payload.get("name") or (existing or {}).get("name") or f"生图连接 {len(store['connections']) + 1}").strip()
    api_key = str(payload.get("api_key") or (existing or {}).get("api_key") or "").strip()
    if not base_url.startswith(("https://", "http://")):
        raise ValueError("API Base URL 必须以 http:// 或 https:// 开头。")
    if not api_key:
        raise ValueError("请填写 API Key。")
    models = discover_connection_models(base_url, api_key)
    available_ids = {item["id"] for item in models}
    requested_default = str(payload.get("default_model") or (existing or {}).get("default_model") or "")
    default_model = requested_default if requested_default in available_ids else models[0]["id"]
    now = utc_now()
    record = {
        "id": connection_id,
        "name": name,
        "base_url": base_url,
        "api_key": api_key,
        "default_model": default_model,
        "models": models,
        "created_at": (existing or {}).get("created_at", now),
        "updated_at": now,
        "last_checked_at": now,
    }
    if existing:
        store["connections"][store["connections"].index(existing)] = record
    else:
        store["connections"].append(record)
    if payload.get("active") or not store.get("active_connection_id"):
        store["active_connection_id"] = connection_id
    write_image_store(store)
    return public_image_connection(record, str(store.get("active_connection_id") or ""))


def set_active_image_connection(connection_id: str) -> None:
    store = load_image_store()
    if not any(str(item.get("id")) == connection_id for item in store.get("connections", [])):
        raise ValueError("找不到指定的生图连接。")
    store["active_connection_id"] = connection_id
    write_image_store(store)


def delete_image_connection(connection_id: str) -> None:
    store = load_image_store()
    before = len(store.get("connections", []))
    store["connections"] = [item for item in store.get("connections", []) if str(item.get("id")) != connection_id]
    if len(store["connections"]) == before:
        raise ValueError("找不到指定的生图连接。")
    if str(store.get("active_connection_id")) == connection_id:
        store["active_connection_id"] = str(store["connections"][0].get("id")) if store["connections"] else ""
    write_image_store(store)


def load_auth_store() -> dict[str, Any]:
    if not AUTH_FILE.exists():
        return {"version": 2, "users": []}
    try:
        saved = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
        if isinstance(saved.get("users"), list):
            return saved
        if saved.get("username") and saved.get("password_hash"):
            legacy = {**saved, "role": "admin", "must_change_password": False}
            return {"version": 2, "users": [legacy]}
    except (OSError, json.JSONDecodeError):
        pass
    return {"version": 2, "users": []}


def save_auth_store(store: dict[str, Any]) -> None:
    secure_write_json(AUTH_FILE, store)


def auth_configured() -> bool:
    return bool(os.getenv("ADMIN_USERNAME") and os.getenv("ADMIN_PASSWORD")) or bool(load_auth_store()["users"])


def hash_password(password: str, salt: bytes | None = None) -> dict[str, Any]:
    salt = salt or secrets.token_bytes(24)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return {
        "algorithm": "pbkdf2_sha256", "iterations": PBKDF2_ITERATIONS,
        "salt": base64.b64encode(salt).decode("ascii"),
        "password_hash": base64.b64encode(digest).decode("ascii"),
    }


def verify_credentials(username: str, password: str) -> dict[str, Any] | None:
    env_user, env_password = os.getenv("ADMIN_USERNAME", ""), os.getenv("ADMIN_PASSWORD", "")
    if env_user and env_password:
        if hmac.compare_digest(username, env_user) and hmac.compare_digest(password, env_password):
            return {"username": env_user, "role": "admin", "must_change_password": False, "source": "environment"}
        return None
    for saved in load_auth_store()["users"]:
        try:
            if not hmac.compare_digest(username, saved["username"]):
                continue
            salt = base64.b64decode(saved["salt"])
            digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(saved["iterations"]))
            if hmac.compare_digest(base64.b64encode(digest).decode("ascii"), saved["password_hash"]):
                return saved
        except (KeyError, ValueError):
            continue
    return None


def validate_new_account(username: str, password: str) -> None:
    if len(username) < 3 or len(username) > 32:
        raise ValueError("账号需要 3 到 32 个字符。")
    if not all(char.isalnum() or char in {"_", "-", "."} for char in username):
        raise ValueError("账号只能包含字母、数字、点、下划线和短横线。")
    if len(password) < 10 or not any(char.isdigit() for char in password) or not any(char.isalpha() for char in password):
        raise ValueError("密码至少 10 位，并同时包含字母和数字。")


def register_account(username: str, password: str, *, role: str = "member", must_change: bool = False) -> dict[str, Any]:
    validate_new_account(username, password)
    with AUTH_LOCK:
        store = load_auth_store()
        if any(item.get("username", "").lower() == username.lower() for item in store["users"]):
            raise ValueError("该账号已经存在。")
        record = {
            "username": username, "role": role, "must_change_password": must_change,
            "created_at": utc_now(), **hash_password(password),
        }
        store["users"].append(record)
        save_auth_store(store)
        return record


def update_password(username: str, new_password: str) -> None:
    validate_new_account(username, new_password)
    if os.getenv("ADMIN_USERNAME") == username and os.getenv("ADMIN_PASSWORD"):
        raise ValueError("该管理员由系统环境变量管理，请在部署环境中修改密码。")
    with AUTH_LOCK:
        store = load_auth_store()
        for item in store["users"]:
            if item.get("username") == username:
                item.update(hash_password(new_password))
                item["must_change_password"] = False
                item["password_changed_at"] = utc_now()
                save_auth_store(store)
                return
    raise ValueError("账号不存在。")


def ensure_default_admin() -> None:
    if os.getenv("ADMIN_USERNAME") and os.getenv("ADMIN_PASSWORD"):
        return
    if not load_auth_store()["users"]:
        register_account(DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD, role="admin", must_change=True)


def create_session(username: str, role: str = "member", must_change_password: bool = False) -> str:
    token = secrets.token_urlsafe(40)
    with SESSIONS_LOCK:
        SESSIONS[token] = {
            "username": username, "role": role, "must_change_password": must_change_password,
            "expires": time.time() + SESSION_TTL_SECONDS,
        }
    return token


def current_session(token: str) -> dict[str, Any] | None:
    if not token:
        return None
    with SESSIONS_LOCK:
        session = SESSIONS.get(token)
        if not session:
            return None
        if session["expires"] < time.time():
            SESSIONS.pop(token, None)
            return None
        session["expires"] = time.time() + SESSION_TTL_SECONDS
        return session


def session_user(token: str) -> str | None:
    session = current_session(token)
    return str(session["username"]) if session else None


def save_runtime_settings(updates: dict[str, Any]) -> None:
    with SETTINGS_LOCK:
        for key, value in updates.items():
            if key not in SETTING_KEYS or value is None:
                continue
            normalized = str(value).strip()
            if normalized:
                RUNTIME_SETTINGS[key] = normalized
        secure_write_json(SETTINGS_FILE, RUNTIME_SETTINGS)
        reload_service_config()


def xhs_configured() -> bool:
    if XHS_MODE == "mcp_http":
        return bool(XHS_ENDPOINT)
    return bool(XHS_ENDPOINT and XHS_TOKEN)


def facebook_configured() -> bool:
    if FB_MODE == "mcp_http":
        return bool(FB_MCP_ENDPOINT)
    return bool(FB_PAGE_ID and FB_TOKEN)


def llm_configured() -> bool:
    return bool(LLM_BASE and LLM_KEY and LLM_MODEL)


def facebook_connected() -> bool:
    if FB_MODE != "mcp_http":
        return facebook_configured()
    if not FB_MCP_ENDPOINT:
        return False
    try:
        return facebook_mcp_login_status().get("is_logged_in", False)
    except Exception:
        return False


def xhs_connected() -> bool:
    if XHS_MODE != "mcp_http":
        return xhs_configured()
    if not XHS_ENDPOINT:
        return False
    try:
        return xhs_mcp_login_status().get("is_logged_in", False)
    except Exception:
        return False


def public_settings() -> dict[str, Any]:
    values = {key: setting(key) for key in SETTING_KEYS}
    image_public = image_connections_public()
    fb_connected = facebook_connected()
    red_connected = xhs_connected()
    active_connection = next(
        (item for item in image_public["connections"] if item["id"] == image_public["active_connection_id"]),
        image_public["connections"][0] if image_public["connections"] else None,
    )
    return {
        "image": {
            "connected": any(item["key_configured"] for item in image_public["connections"]),
            "active_connection_id": image_public["active_connection_id"],
            "connections": image_public["connections"],
            "base_url": active_connection["base_url"] if active_connection else "",
            "default_model": active_connection["default_model"] if active_connection else "",
            "key_configured": bool(active_connection and active_connection["key_configured"]),
        },
        "facebook": {
            "connected": fb_connected, "configured": facebook_configured(), "mode": FB_MODE, "mcp_endpoint": FB_MCP_ENDPOINT,
            "mcp_token_configured": bool(FB_MCP_TOKEN), "graph_version": FB_VERSION,
            "page_id": FB_PAGE_ID, "token_configured": bool(FB_TOKEN),
        },
        "xiaohongshu": {
            "connected": red_connected, "configured": xhs_configured(), "endpoint": XHS_ENDPOINT,
            "token_configured": bool(XHS_TOKEN), "mode": XHS_MODE,
        },
        "llm": {
            "connected": llm_configured(), "base_url": LLM_BASE,
            "model": LLM_MODEL, "key_configured": bool(LLM_KEY),
        },
        "environment": "production",
        "ready": bool(any(item["key_configured"] for item in image_public["connections"]) and fb_connected and red_connected),
        "sources": {key: ("runtime" if key in RUNTIME_SETTINGS else "environment" if os.getenv(key) else "unset") for key in values},
    }


ensure_default_admin()


def read_jobs() -> list[dict[str, Any]]:
    with JOBS_LOCK:
        if not JOBS_FILE.exists():
            return []
        try:
            return json.loads(JOBS_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []


def write_jobs(jobs: list[dict[str, Any]]) -> None:
    with JOBS_LOCK:
        temp = JOBS_FILE.with_suffix(".tmp")
        temp.write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(JOBS_FILE)


def append_publish_record(record: dict[str, Any]) -> None:
    with JOBS_LOCK:
        if JOBS_FILE.exists():
            try:
                jobs = json.loads(JOBS_FILE.read_text(encoding="utf-8"))
                if not isinstance(jobs, list):
                    jobs = []
            except (json.JSONDecodeError, OSError):
                jobs = []
        else:
            jobs = []
        jobs.append(record)
        temp = JOBS_FILE.with_suffix(".tmp")
        temp.write_text(json.dumps(jobs, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(JOBS_FILE)


def request_remote(url: str, *, method: str = "GET", headers: dict[str, str] | None = None,
                   body: bytes | None = None, timeout: int = 90) -> tuple[int, dict[str, Any]]:
    req = Request(url, data=body, method=method, headers=headers or {})
    try:
        with urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return response.status, json.loads(raw) if raw else {}
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"error": {"message": raw or str(exc)}}
        return exc.code, payload
    except (URLError, TimeoutError) as exc:
        return 502, {"error": {"message": f"上游服务连接失败：{exc}"}}


def remote_error_message(result: dict[str, Any], fallback: str) -> str:
    for key in ("details", "message"):
        value = result.get(key)
        if value:
            return str(value)
    error = result.get("error")
    if isinstance(error, dict):
        return str(error.get("message") or error.get("details") or fallback)
    if error:
        return str(error)
    return fallback


def normalize_copy_tags(value: Any) -> list[str]:
    raw_tags: list[str] = []
    if isinstance(value, list):
        raw_tags = [str(item) for item in value]
    elif isinstance(value, str):
        raw_tags = re.findall(r"#[^\s#]+", value) or [item for item in re.split(r"[\s,，、]+", value) if item]
    normalized = []
    seen = set()
    for raw in raw_tags:
        tag = re.sub(r"\s+", "", raw.strip())
        if not tag:
            continue
        if not tag.startswith("#"):
            tag = f"#{tag}"
        if tag not in seen:
            seen.add(tag)
            normalized.append(tag)
        if len(normalized) >= 8:
            break
    return normalized


def parse_llm_json_text(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, flags=re.S)
        if not match:
            raise ValueError("LLM 返回内容不是有效 JSON。")
        parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("LLM 返回内容格式不正确。")
    return parsed


def llm_chat_completion(messages: list[dict[str, Any]], *, temperature: float = 0.7, timeout: int = 120) -> dict[str, Any]:
    if not llm_configured():
        raise RuntimeError("LLM 文案服务未配置，请先在连接设置里填写 LLM 服务地址、模型和密钥。")
    payload = {
        "model": LLM_MODEL,
        "messages": messages,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    headers = {"Authorization": f"Bearer {LLM_KEY}", "Content-Type": "application/json"}
    status, result = request_remote(
        f"{LLM_BASE}/chat/completions", method="POST", headers=headers,
        body=json.dumps(payload, ensure_ascii=False).encode("utf-8"), timeout=timeout,
    )
    if status >= 400:
        payload.pop("response_format", None)
        status, result = request_remote(
            f"{LLM_BASE}/chat/completions", method="POST", headers=headers,
            body=json.dumps(payload, ensure_ascii=False).encode("utf-8"), timeout=timeout,
        )
    if status >= 400:
        raise RuntimeError(remote_error_message(result, "LLM 文案服务连接失败。"))
    return result


def generate_publish_copy(payload: dict[str, Any]) -> dict[str, Any]:
    product = payload.get("product") if isinstance(payload.get("product"), dict) else {}
    current = payload.get("current") if isinstance(payload.get("current"), dict) else {}
    assets = payload.get("assets") if isinstance(payload.get("assets"), list) else []
    asset_lines = []
    for index, asset in enumerate(assets[:12], start=1):
        if not isinstance(asset, dict):
            continue
        media_type = str(asset.get("media_type") or asset.get("mediaType") or asset.get("type") or "image")
        asset_type = str(asset.get("type") or asset.get("category") or "素材")
        name = str(asset.get("name") or asset.get("product") or "")
        ratio = str(asset.get("ratio") or "")
        asset_lines.append(f"{index}. {media_type} / {asset_type} / {name} / {ratio}".strip(" /"))
    system_prompt = (
        "你是很会写小红书种草文案的珠宝内容博主，也懂 Facebook 社媒表达。"
        "根据商品信息、生成图信息和已选素材写一条像真人分享的发布文案。"
        "只输出 JSON，字段为 title、content、tags。"
        "title 使用中文，20 个汉字以内，要有吸引力和点击欲，但不要标题党；"
        "content 使用自然、有温度、有画面感的中文，100 到 220 字，像真人在分享刚发现的一件珠宝；"
        "正文可以写佩戴场景、第一眼感受、细节亮点、适合什么穿搭或场合，结尾可以有一句轻柔的互动引导；"
        "避免生硬参数说明、避免堆砌高级感、奢华、气质等空泛词，避免夸大功效，避免使用大量感叹号；"
        "每段 1 到 3 句，适当换行，让内容更好读；"
        "tags 输出 5 到 8 个话题标签数组，每个标签以 # 开头，兼顾品类、材质、场景和风格。"
    )
    user_prompt = {
        "product": {
            "name": product.get("name") or "",
            "category": product.get("category") or "",
            "material": product.get("material") or "",
            "color": product.get("color") or "",
            "selling_points": product.get("points") or product.get("sellingPoints") or "",
            "style": product.get("style") or "",
            "outputs": product.get("outputs") or [],
            "prompt": product.get("prompt") or "",
        },
        "selected_assets": asset_lines,
        "current_copy": {
            "title": current.get("title") or "",
            "content": current.get("content") or "",
            "tags": current.get("tags") or "",
        },
        "instruction": "请结合已选素材和商品生成信息，生成可以直接回填到发布中心的标题、正文、话题标签。",
    }
    user_content: list[dict[str, Any]] = [{"type": "text", "text": json.dumps(user_prompt, ensure_ascii=False)}]
    for asset in assets[:4]:
        if not isinstance(asset, dict):
            continue
        image_data_url = image_data_url_from_asset(asset)
        if image_data_url:
            user_content.append({"type": "image_url", "image_url": {"url": image_data_url}})
    try:
        result = llm_chat_completion([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content if len(user_content) > 1 else user_content[0]["text"]},
        ], temperature=0.85)
    except RuntimeError:
        if len(user_content) <= 1:
            raise
        result = llm_chat_completion([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content[0]["text"]},
        ], temperature=0.85)
    choice = (result.get("choices") or [{}])[0]
    message = choice.get("message") if isinstance(choice, dict) else {}
    content = str((message or {}).get("content") or "")
    data = parse_llm_json_text(content)
    title = repair_mojibake_text(str(data.get("title") or "")).strip()
    body = repair_mojibake_text(str(data.get("content") or data.get("body") or "")).strip()
    tags = normalize_copy_tags(data.get("tags"))
    if not title or not body:
        raise ValueError("LLM 返回的标题或正文为空，请调整提示信息后重试。")
    return {"title": title[:60], "content": body, "tags": tags}


def mcp_url(base: str, path: str) -> str:
    base = base.rstrip("/")
    if base.endswith("/api/v1/publish"):
        base = base.removesuffix("/publish")
    if base.endswith("/api/v1/login/status"):
        base = base.removesuffix("/login/status")
    if base.endswith("/api/v1"):
        return f"{base}{path.removeprefix('/api/v1')}"
    return f"{base}{path}"


def facebook_mcp_url(path: str) -> str:
    return mcp_url(FB_MCP_ENDPOINT, path)


def mcp_headers(token: str = "") -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def facebook_publish_image_paths(images: list[str]) -> list[str]:
    local_paths = []
    for index, image in enumerate(images[:10], start=1):
        local_generated = generated_path_from_public_url(image)
        if local_generated:
            local_paths.append(str(local_generated))
        elif image.startswith(("http://", "https://")):
            local_paths.append(str(cache_remote_image(image, XHS_IMAGE_CACHE, f"fb-{index:02d}", timeout=240)))
        else:
            local_paths.append(image)
    return local_paths


def facebook_mcp_login_status() -> dict[str, Any]:
    if not FB_MCP_ENDPOINT:
        raise RuntimeError("Facebook MCP 服务地址未配置。")
    status, result = request_remote(facebook_mcp_url("/api/v1/login/status"), headers=mcp_headers(FB_MCP_TOKEN), timeout=60)
    if status >= 400 or result.get("success") is False:
        raise RuntimeError(result.get("details") or result.get("error") or result.get("message") or "Facebook MCP 连接失败")
    data = result.get("data") if isinstance(result.get("data"), dict) else result
    return {
        "is_logged_in": bool(data.get("is_logged_in") or data.get("logged_in")),
        "username": data.get("username") or data.get("name") or "",
        "raw": result,
    }


def publish_facebook_mcp(payload: dict[str, Any]) -> dict[str, Any]:
    if not FB_MCP_ENDPOINT:
        raise RuntimeError("Facebook MCP 服务地址未配置：需要填写本地 Facebook MCP 服务地址，例如 http://127.0.0.1:18070。")
    images = [url for url in payload.get("images", []) if isinstance(url, str)]
    if not images:
        raise ValueError("Facebook MCP 发布至少需要一张图片。")
    mcp_payload = {
        "title": payload.get("title", ""),
        "content": payload.get("content", ""),
        "images": facebook_publish_image_paths(images),
        "tags": payload.get("tags", []),
        "visibility": payload.get("visibility", "public"),
    }
    if payload.get("schedule_at"):
        mcp_payload["schedule_at"] = payload["schedule_at"]
    status, result = request_remote(
        facebook_mcp_url("/api/v1/publish"), method="POST", headers=mcp_headers(FB_MCP_TOKEN),
        body=json.dumps(mcp_payload, ensure_ascii=False).encode("utf-8"), timeout=600,
    )
    if status >= 400 or result.get("success") is False:
        message = result.get("details") or result.get("error") or result.get("message") or "Facebook MCP 发布失败"
        raise RuntimeError(str(message))
    data = result.get("data") if isinstance(result.get("data"), dict) else result
    return {"ok": True, "platform": "facebook", "post_id": data.get("post_id") or data.get("id"), "raw": result}


def publish_facebook(payload: dict[str, Any]) -> dict[str, Any]:
    if FB_MODE == "mcp_http":
        return publish_facebook_mcp(payload)
    if not FB_PAGE_ID or not FB_TOKEN:
        raise RuntimeError("Facebook 生产凭证未配置：需要 FACEBOOK_PAGE_ID 和 FACEBOOK_PAGE_ACCESS_TOKEN。")

    images = [url for url in payload.get("images", []) if isinstance(url, str) and url.startswith("http")]
    if not images:
        raise ValueError("Facebook 发布至少需要一张可公开访问的图片 URL。")
    caption = payload.get("content", "")
    common_headers = {"Content-Type": "application/x-www-form-urlencoded"}

    if len(images) == 1:
        body = urlencode({"url": images[0], "caption": caption, "access_token": FB_TOKEN}).encode()
        status, result = request_remote(f"{FB_BASE}/{FB_PAGE_ID}/photos", method="POST", headers=common_headers, body=body)
    else:
        media = []
        for image_url in images[:10]:
            body = urlencode({"url": image_url, "published": "false", "access_token": FB_TOKEN}).encode()
            item_status, item = request_remote(f"{FB_BASE}/{FB_PAGE_ID}/photos", method="POST", headers=common_headers, body=body)
            if item_status >= 400 or not item.get("id"):
                raise RuntimeError(item.get("error", {}).get("message", "Facebook 图片上传失败"))
            media.append({"media_fbid": item["id"]})
        body = urlencode({
            "message": caption,
            "attached_media": json.dumps(media),
            "access_token": FB_TOKEN,
        }).encode()
        status, result = request_remote(f"{FB_BASE}/{FB_PAGE_ID}/feed", method="POST", headers=common_headers, body=body)

    if status >= 400:
        raise RuntimeError(result.get("error", {}).get("message", "Facebook 发布失败"))
    return {"ok": True, "platform": "facebook", "post_id": result.get("post_id") or result.get("id"), "raw": result}


def xhs_mcp_url(path: str) -> str:
    return mcp_url(XHS_ENDPOINT, path)


def xhs_visibility(value: str) -> str:
    return {
        "public": "公开可见",
        "private": "仅自己可见",
        "friends": "仅互关好友可见",
        "公开可见": "公开可见",
        "仅自己可见": "仅自己可见",
        "仅互关好友可见": "仅互关好友可见",
    }.get(value or "", "公开可见")


def image_extension_from_response(url: str, content_type: str) -> str:
    mime = content_type.split(";", 1)[0].strip().lower()
    extension = mimetypes.guess_extension(mime) if mime else ""
    if extension in {".jpe"}:
        extension = ".jpg"
    if extension in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        return extension
    path_extension = Path(urlparse(url).path).suffix.lower()
    if path_extension in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        return path_extension
    return ".jpg"


def cache_remote_image(url: str, directory: Path, prefix: str, *, timeout: int = 240) -> Path:
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    existing = sorted(directory.glob(f"{prefix}-{digest}.*"))
    if existing:
        return existing[0].resolve()

    req = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36",
        "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    })
    try:
        with urlopen(req, timeout=timeout) as response:
            content_type = response.headers.get("Content-Type", "")
            extension = image_extension_from_response(url, content_type)
            target = directory / f"{prefix}-{digest}{extension}"
            temp = target.with_suffix(target.suffix + ".tmp")
            total = 0
            with temp.open("wb") as handle:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > 80 * 1024 * 1024:
                        raise ValueError("图片超过 80MB，已阻止发布。")
                    handle.write(chunk)
            if total == 0:
                raise ValueError("图片内容为空。")
            temp.replace(target)
            return target.resolve()
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        raise RuntimeError(f"缓存图片失败：{url}；{exc}") from exc


def video_extension_from_response(url: str, content_type: str) -> str:
    mime = content_type.split(";", 1)[0].strip().lower()
    extension = mimetypes.guess_extension(mime) if mime else ""
    if extension in {".mp4", ".mov", ".m4v", ".webm"}:
        return extension
    path_extension = Path(urlparse(url).path).suffix.lower()
    if path_extension in {".mp4", ".mov", ".m4v", ".webm"}:
        return path_extension
    return ".mp4"


def cache_remote_video(url: str, directory: Path, prefix: str, *, timeout: int = 900) -> Path:
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    existing = sorted(directory.glob(f"{prefix}-{digest}.*"))
    if existing:
        return existing[0].resolve()
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "video/*,*/*;q=0.8"})
    try:
        with urlopen(req, timeout=timeout) as response:
            extension = video_extension_from_response(url, response.headers.get("Content-Type", ""))
            target = directory / f"{prefix}-{digest}{extension}"
            temp = target.with_suffix(target.suffix + ".tmp")
            total = 0
            with temp.open("wb") as handle:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_MEDIA_BODY:
                        raise ValueError("视频超过 1GB，已阻止保存。")
                    handle.write(chunk)
            if total == 0:
                raise ValueError("视频内容为空。")
            temp.replace(target)
            return target.resolve()
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        raise RuntimeError(f"缓存视频失败：{url}；{exc}") from exc


def generated_image_public_url(path: Path) -> str:
    return f"/generated/{path.name}"


def generated_path_from_public_url(url: str) -> Path | None:
    parsed = urlparse(url)
    if parsed.scheme and parsed.netloc and parsed.netloc not in {"127.0.0.1:8787", "localhost:8787"}:
        return None
    path = parsed.path or url
    if not path.startswith("/generated/"):
        return None
    filename = Path(path).name
    target = (GENERATED_IMAGE_STORE / filename).resolve()
    try:
        target.relative_to(GENERATED_IMAGE_STORE.resolve())
    except ValueError:
        return None
    return target if target.exists() else None


def publish_media_public_url(path: Path) -> str:
    return f"/publish-media/{path.name}"


def video_reference_public_url(path: Path) -> str:
    return f"/video-references/{path.name}"


def publish_media_path_from_public_url(url: str) -> Path | None:
    parsed = urlparse(url)
    if parsed.scheme and parsed.netloc and parsed.netloc not in {"127.0.0.1:8787", "localhost:8787"}:
        return None
    path = parsed.path or url
    if not path.startswith("/publish-media/"):
        return None
    target = (PUBLISH_MEDIA_STORE / Path(path).name).resolve()
    try:
        target.relative_to(PUBLISH_MEDIA_STORE.resolve())
    except ValueError:
        return None
    return target if target.exists() else None


def safe_selected_image_path(asset: dict[str, Any]) -> Path | None:
    for value in (asset.get("local_path"), asset.get("localPath")):
        if not value:
            continue
        try:
            target = Path(str(value)).resolve()
            allowed_roots = (GENERATED_IMAGE_STORE.resolve(), PUBLISH_MEDIA_STORE.resolve())
            if any(target.is_relative_to(root) for root in allowed_roots) and target.exists() and target.is_file():
                return target
        except (OSError, ValueError):
            pass
    url = str(asset.get("url") or "")
    return generated_path_from_public_url(url) or publish_media_path_from_public_url(url)


def image_data_url_from_asset(asset: dict[str, Any]) -> str:
    if str(asset.get("media_type") or asset.get("mediaType") or "").lower() == "video":
        return ""
    path = safe_selected_image_path(asset)
    if not path or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
        return ""
    try:
        if path.stat().st_size > 8 * 1024 * 1024:
            return ""
        mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
        return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"
    except OSError:
        return ""


def local_publish_media_assets() -> list[dict[str, Any]]:
    assets = []
    video_extensions = {".mp4", ".mov", ".m4v", ".webm"}
    for path in sorted(PUBLISH_MEDIA_STORE.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True):
        if not path.is_file() or path.suffix.lower() not in video_extensions:
            continue
        stat = path.stat()
        assets.append({
            "id": f"media-{path.stem}",
            "name": path.name,
            "type": "视频",
            "mediaType": "video",
            "url": publish_media_public_url(path),
            "localPath": str(path.resolve()),
            "size": stat.st_size,
            "createdAt": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
        })
    return assets


def video_url_from_payload(payload: dict[str, Any]) -> str:
    candidates = [
        payload.get("url"), payload.get("video"), payload.get("video_url"),
        payload.get("output_url"), payload.get("result_url"),
    ]
    data = payload.get("data")
    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                candidates.extend([item.get("url"), item.get("video"), item.get("video_url"), item.get("output_url")])
    elif isinstance(data, dict):
        candidates.extend([data.get("url"), data.get("video"), data.get("video_url"), data.get("output_url")])
    for value in candidates:
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            return value
    return ""


def localize_generated_video(payload: dict[str, Any], task_id: str) -> dict[str, Any]:
    url = video_url_from_payload(payload)
    if not url:
        return payload
    local_path = cache_remote_video(url, PUBLISH_MEDIA_STORE, task_id[:12], timeout=900)
    payload["remote_url"] = url
    payload["local_path"] = str(local_path)
    payload["url"] = publish_media_public_url(local_path)
    payload["localized"] = True
    return payload


def localize_generated_images(payload: dict[str, Any], task_id: str) -> dict[str, Any]:
    items = payload.get("data")
    if not isinstance(items, list):
        return payload
    changed = False
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "")
        if not url.startswith(("http://", "https://")):
            continue
        local_path = cache_remote_image(url, GENERATED_IMAGE_STORE, f"{task_id[:12]}-{index:02d}", timeout=240)
        item["remote_url"] = url
        item["local_path"] = str(local_path)
        item["url"] = generated_image_public_url(local_path)
        changed = True
    if changed:
        payload["localized"] = True
    return payload


def cache_remote_image_for_xhs(url: str, index: int) -> str:
    try:
        local_generated = generated_path_from_public_url(url)
        if local_generated:
            return str(local_generated)
        return str(cache_remote_image(url, XHS_IMAGE_CACHE, f"{index:02d}", timeout=240))
    except RuntimeError as exc:
        raise RuntimeError(str(exc).replace("缓存图片失败", "发布前缓存图片失败", 1)) from exc


def xhs_publish_image_paths(images: list[str]) -> list[str]:
    local_paths = []
    for index, image in enumerate(images[:18], start=1):
        if image.startswith(("http://", "https://")):
            local_paths.append(cache_remote_image_for_xhs(image, index))
        else:
            local_paths.append(image)
    return local_paths


def xhs_publish_video_path(video: str) -> str:
    local_media = publish_media_path_from_public_url(video)
    if local_media:
        return str(local_media)
    if video.startswith(("http://", "https://")):
        raise ValueError("小红书 MCP 视频发布只支持本地视频文件，不能使用 HTTP 视频链接。")
    return video


def xhs_content_with_inline_tags(payload: dict[str, Any]) -> str:
    content = str(payload.get("content") or "").strip()
    existing = set(re.findall(r"#[^\s#]+", content))
    inline_tags = []
    for raw in payload.get("tags", []):
        tag = str(raw).strip().lstrip("#")
        if not tag:
            continue
        hashtag = f"#{tag}"
        if hashtag not in existing:
            inline_tags.append(hashtag)
            existing.add(hashtag)
    if inline_tags:
        return f"{content}\n\n{' '.join(inline_tags)}".strip()
    return content


def publish_xiaohongshu_video_mcp(payload: dict[str, Any], video: str) -> dict[str, Any]:
    if not XHS_ENDPOINT:
        raise RuntimeError("小红书 MCP 服务地址未配置：需要填写本地 xiaohongshu-mcp 服务地址，例如 http://127.0.0.1:18060。")
    video_path = xhs_publish_video_path(video)
    if not Path(video_path).exists():
        raise ValueError(f"视频文件不存在：{video_path}")
    mcp_payload = {
        "title": payload.get("title", "")[:20],
        "content": xhs_content_with_inline_tags(payload),
        "video": video_path,
        "tags": [],
        "visibility": xhs_visibility(payload.get("visibility", "public")),
        "is_original": bool(payload.get("is_original", False)),
    }
    if payload.get("schedule_at"):
        mcp_payload["schedule_at"] = payload["schedule_at"]
    if payload.get("products"):
        mcp_payload["products"] = payload["products"]
    headers = {"Content-Type": "application/json"}
    if XHS_TOKEN:
        headers["Authorization"] = f"Bearer {XHS_TOKEN}"
    status, result = request_remote(
        xhs_mcp_url("/api/v1/publish_video"), method="POST", headers=headers,
        body=json.dumps(mcp_payload, ensure_ascii=False).encode("utf-8"), timeout=900,
    )
    if status >= 400 or result.get("success") is False:
        raise RuntimeError(remote_error_message(result, "小红书 MCP 视频发布失败"))
    data = result.get("data") if isinstance(result.get("data"), dict) else result
    return {"ok": True, "platform": "xiaohongshu", "post_id": data.get("post_id") or data.get("id"), "raw": result, "media_type": "video"}


def publish_xiaohongshu_mcp(payload: dict[str, Any]) -> dict[str, Any]:
    if not XHS_ENDPOINT:
        raise RuntimeError("小红书 MCP 服务地址未配置：需要填写本地 xiaohongshu-mcp 服务地址，例如 http://127.0.0.1:18060。")
    videos = [url for url in payload.get("videos", []) if isinstance(url, str)]
    if videos:
        if len(videos) > 1:
            raise ValueError("小红书视频发布一次只支持选择 1 个视频。")
        return publish_xiaohongshu_video_mcp(payload, videos[0])
    images = [url for url in payload.get("images", []) if isinstance(url, str) and url.startswith(("http://", "https://"))]
    if not images:
        raise ValueError("小红书 MCP 发布至少需要一张图片 URL。")
    image_paths = xhs_publish_image_paths(images)
    mcp_payload = {
        "title": payload.get("title", "")[:20],
        "content": xhs_content_with_inline_tags(payload),
        "images": image_paths,
        "tags": [],
        "visibility": xhs_visibility(payload.get("visibility", "public")),
        "is_original": bool(payload.get("is_original", False)),
    }
    if payload.get("schedule_at"):
        mcp_payload["schedule_at"] = payload["schedule_at"]
    if payload.get("products"):
        mcp_payload["products"] = payload["products"]
    headers = {"Content-Type": "application/json"}
    if XHS_TOKEN:
        headers["Authorization"] = f"Bearer {XHS_TOKEN}"
    status, result = request_remote(
        xhs_mcp_url("/api/v1/publish"), method="POST", headers=headers,
        body=json.dumps(mcp_payload, ensure_ascii=False).encode("utf-8"), timeout=600,
    )
    if status >= 400 or result.get("success") is False:
        message = remote_error_message(result, "小红书 MCP 发布失败")
        if "原创" in str(message) and "context deadline exceeded" in str(message):
            message = "小红书原创声明开关操作失败。系统已默认关闭原创声明，请重启服务后重新发布。"
        raise RuntimeError(str(message))
    data = result.get("data") if isinstance(result.get("data"), dict) else result
    return {"ok": True, "platform": "xiaohongshu", "post_id": data.get("post_id") or data.get("id"), "raw": result}


def xhs_mcp_login_status() -> dict[str, Any]:
    if not XHS_ENDPOINT:
        raise RuntimeError("小红书 MCP 服务地址未配置。")
    headers = {}
    if XHS_TOKEN:
        headers["Authorization"] = f"Bearer {XHS_TOKEN}"
    status, result = request_remote(xhs_mcp_url("/api/v1/login/status"), headers=headers, timeout=60)
    if status >= 400 or result.get("success") is False:
        raise RuntimeError(result.get("details") or result.get("error") or result.get("message") or "小红书 MCP 连接失败")
    data = result.get("data") if isinstance(result.get("data"), dict) else {}
    return {
        "is_logged_in": bool(data.get("is_logged_in")),
        "username": data.get("username") or "",
        "user_id": data.get("user_id") or "",
        "raw": result,
    }


def xhs_mcp_delete_cookies() -> dict[str, Any]:
    if not XHS_ENDPOINT:
        raise RuntimeError("小红书 MCP 服务地址未配置。")
    headers = {}
    if XHS_TOKEN:
        headers["Authorization"] = f"Bearer {XHS_TOKEN}"
    status, result = request_remote(xhs_mcp_url("/api/v1/login/cookies"), method="DELETE", headers=headers, timeout=60)
    if status >= 400 or result.get("success") is False:
        raise RuntimeError(result.get("details") or result.get("error") or result.get("message") or "小红书登录状态清除失败")
    return result


def publish_xiaohongshu(payload: dict[str, Any]) -> dict[str, Any]:
    if XHS_MODE == "mcp_http":
        return publish_xiaohongshu_mcp(payload)
    """Call an approved enterprise/provider relay using a stable normalized contract.

    Xiaohongshu does not expose a general public note-posting endpoint in its
    public mini-program docs. An approved provider can be connected by setting
    XHS_PUBLISH_ENDPOINT and XHS_ACCESS_TOKEN.
    """
    if not XHS_ENDPOINT or not XHS_TOKEN:
        raise RuntimeError("小红书生产发布适配器未配置：需要 XHS_PUBLISH_ENDPOINT 和 XHS_ACCESS_TOKEN。")
    normalized = {
        "title": payload.get("title", "")[:20],
        "content": payload.get("content", ""),
        "images": payload.get("images", [])[:18],
        "tags": payload.get("tags", []),
        "visibility": payload.get("visibility", "public"),
        "client_request_id": payload.get("client_request_id") or uuid.uuid4().hex,
    }
    status, result = request_remote(
        XHS_ENDPOINT, method="POST",
        headers={"Authorization": f"Bearer {XHS_TOKEN}", "Content-Type": "application/json"},
        body=json.dumps(normalized, ensure_ascii=False).encode("utf-8"), timeout=120,
    )
    if status >= 400 or result.get("success") is False:
        message = result.get("message") or result.get("error", {}).get("message") or "小红书发布失败"
        raise RuntimeError(message)
    return {"ok": True, "platform": "xiaohongshu", "post_id": result.get("post_id") or result.get("id"), "raw": result}


def publish_payload(platform: str, payload: dict[str, Any]) -> dict[str, Any]:
    if platform == "facebook":
        return publish_facebook(payload)
    if platform == "xiaohongshu":
        return publish_xiaohongshu(payload)
    raise ValueError(f"不支持的平台：{platform}")


def validate_platform_config(platform: str) -> None:
    if platform == "facebook" and not facebook_configured():
        if FB_MODE == "mcp_http":
            raise ValueError("Facebook MCP 服务地址未配置。")
        raise ValueError("Facebook 生产凭证未配置完整。")
    if platform == "xiaohongshu" and not xhs_configured():
        if XHS_MODE == "mcp_http":
            raise ValueError("小红书 MCP 服务地址未配置。")
        raise ValueError("小红书生产发布适配器未配置完整。")
    if platform not in {"facebook", "xiaohongshu"}:
        raise ValueError(f"不支持的平台：{platform}")


def scheduler_loop() -> None:
    while True:
        time.sleep(15)
        jobs = read_jobs()
        changed = False
        now = datetime.now(timezone.utc)
        for job in jobs:
            if job.get("status") != "scheduled":
                continue
            try:
                due = datetime.fromisoformat(job["schedule_at"].replace("Z", "+00:00"))
                if due.tzinfo is None:
                    due = due.replace(tzinfo=timezone.utc)
                if due > now:
                    continue
                job["status"] = "publishing"
                write_jobs(jobs)
                job["result"] = publish_payload(job["platform"], job["payload"])
                job["status"] = "published"
                job["published_at"] = utc_now()
            except Exception as exc:  # keep scheduler alive; expose failure to UI
                job["status"] = "failed"
                job["error"] = str(exc)
            changed = True
        if changed:
            write_jobs(jobs)


class AppHandler(BaseHTTPRequestHandler):
    server_version = "LuminaStudio/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    def json_response(self, payload: Any, status: int = 200, headers: dict[str, str] | None = None) -> None:
        body = json.dumps(repair_mojibake_payload(payload), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def cookie_value(self, name: str) -> str:
        for part in self.headers.get("Cookie", "").split(";"):
            key, separator, value = part.strip().partition("=")
            if separator and key == name:
                return value
        return ""

    def current_user(self) -> str | None:
        return session_user(self.cookie_value("lumina_session"))

    def current_session_data(self) -> dict[str, Any] | None:
        return current_session(self.cookie_value("lumina_session"))

    def require_auth(self) -> bool:
        session = self.current_session_data()
        if session and not session.get("must_change_password"):
            return True
        if session and session.get("must_change_password"):
            self.json_response({"error": {"message": "首次登录需要先修改默认密码。", "code": "PASSWORD_CHANGE_REQUIRED"}}, 403)
            return False
        self.json_response({"error": {"message": "登录状态已失效，请重新登录。", "code": "UNAUTHORIZED"}}, 401)
        return False

    def session_cookie(self, token: str, *, clear: bool = False) -> str:
        secure = setting("SECURE_COOKIE", "").lower() in {"1", "true", "yes"} or self.headers.get("X-Forwarded-Proto") == "https"
        value = f"lumina_session={token}; Path=/; HttpOnly; SameSite=Strict"
        if secure:
            value += "; Secure"
        value += "; Max-Age=0" if clear else f"; Max-Age={SESSION_TTL_SECONDS}"
        return value

    def read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0"))
        if length > MAX_BODY:
            raise ValueError("上传内容超过 35MB 限制。")
        return self.rfile.read(length)

    def read_json(self) -> dict[str, Any]:
        raw = self.read_body()
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def save_publish_media_upload(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            raise ValueError("请选择要上传的视频文件。")
        if length > MAX_MEDIA_BODY:
            raise ValueError("视频文件超过 1GB 限制。")
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            raise ValueError("视频上传必须使用 multipart/form-data。")
        form = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": str(length),
            },
            keep_blank_values=True,
        )
        file_item = form["file"] if "file" in form else None
        if file_item is None or not getattr(file_item, "filename", ""):
            raise ValueError("请选择要上传的视频文件。")
        original_name = Path(file_item.filename).name
        extension = Path(original_name).suffix.lower()
        if extension not in {".mp4", ".mov", ".m4v", ".webm"}:
            raise ValueError("仅支持 MP4、MOV、M4V、WEBM 视频。")
        target = (PUBLISH_MEDIA_STORE / f"{uuid.uuid4().hex}{extension}").resolve()
        total = 0
        with target.open("wb") as handle:
            while True:
                chunk = file_item.file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_MEDIA_BODY:
                    target.unlink(missing_ok=True)
                    raise ValueError("视频文件超过 1GB 限制。")
                handle.write(chunk)
        if total == 0:
            target.unlink(missing_ok=True)
            raise ValueError("视频文件内容为空。")
        return {
            "id": f"media-{target.stem}",
            "name": original_name,
            "type": "视频",
            "mediaType": "video",
            "url": publish_media_public_url(target),
            "localPath": str(target),
            "size": total,
            "createdAt": utc_now(),
        }

    def save_video_reference_upload(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            raise ValueError("请选择要上传的参考素材。")
        if length > MAX_MEDIA_BODY:
            raise ValueError("参考素材超过 1GB 限制。")
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            raise ValueError("参考素材上传必须使用 multipart/form-data。")
        form = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": str(length),
            },
            keep_blank_values=True,
        )
        file_item = form["file"] if "file" in form else None
        reference_type = str(form.getfirst("type") or "").strip()
        if reference_type not in {"image", "video", "audio"}:
            raise ValueError("参考素材类型必须是 image、video 或 audio。")
        if file_item is None or not getattr(file_item, "filename", ""):
            raise ValueError("请选择要上传的参考素材。")
        original_name = Path(file_item.filename).name
        extension = Path(original_name).suffix.lower()
        allowed = {
            "image": {".jpg", ".jpeg", ".png", ".webp"},
            "video": {".mp4", ".mov", ".m4v", ".webm"},
            "audio": {".mp3", ".wav", ".m4a", ".aac", ".ogg"},
        }
        if extension not in allowed[reference_type]:
            raise ValueError("参考素材格式不支持。")
        target = (VIDEO_REFERENCE_STORE / f"{uuid.uuid4().hex}{extension}").resolve()
        total = 0
        with target.open("wb") as handle:
            while True:
                chunk = file_item.file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_MEDIA_BODY:
                    target.unlink(missing_ok=True)
                    raise ValueError("参考素材超过 1GB 限制。")
                handle.write(chunk)
        if total == 0:
            target.unlink(missing_ok=True)
            raise ValueError("参考素材内容为空。")
        return {
            "id": f"video-ref-{target.stem}",
            "name": original_name,
            "type": reference_type,
            "url": video_reference_public_url(target),
            "localPath": str(target),
            "size": total,
            "createdAt": utc_now(),
            "usableByApi": False,
            "message": "本地上传仅用于预览和保存；超模视频接口要求参考素材是公网 HTTPS URL。",
        }

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/api/health":
            self.json_response({"status": "ok", "environment": "production", "time": utc_now()})
            return
        if path == "/api/auth/status":
            session = self.current_session_data()
            self.json_response({
                "configured": auth_configured(), "authenticated": bool(session),
                "user": session.get("username") if session else None,
                "role": session.get("role") if session else None,
                "must_change_password": bool(session and session.get("must_change_password")),
            })
            return
        if path == "/api/ready":
            ready = bool(load_image_store().get("connections") and facebook_configured() and xhs_configured())
            self.json_response({"ready": ready, "environment": "production"}, 200 if ready else 503)
            return
        if path == "/api/assets/local-media":
            self.json_response({"assets": local_publish_media_assets()})
            return
        if path.startswith("/api/") and not self.require_auth():
            return
        if path == "/api/auth/me":
            self.json_response({"authenticated": True, "user": self.current_user()})
            return
        if path == "/api/config":
            self.json_response(public_settings())
            return
        if path == "/api/admin/settings":
            self.json_response(public_settings())
            return
        if path == "/api/admin/xiaohongshu/login-status":
            validate_platform_config("xiaohongshu")
            if XHS_MODE != "mcp_http":
                self.json_response({"ok": True, "is_logged_in": True, "message": "当前小红书发布方式不需要 MCP 登录。"})
                return
            login = xhs_mcp_login_status()
            name = login.get("username") or login.get("user_id") or ""
            message = f"小红书账号已登录：{name}" if login["is_logged_in"] else "小红书账号尚未登录。"
            self.json_response({"ok": True, "is_logged_in": login["is_logged_in"], "username": login.get("username"), "user_id": login.get("user_id"), "message": message})
            return
        if path == "/api/models":
            query = parse_qs(parsed.query)
            connection_id = str(query.get("connection_id", [""])[0])
            connection = find_image_connection(connection_id)
            if not connection:
                self.json_response({"error": {"message": "没有可用的生图连接。"}}, 503)
                return
            if not connection.get("models") or query.get("refresh", ["0"])[0] == "1":
                refreshed = save_image_connection({"id": connection["id"]})
                models = refreshed["models"]
            else:
                models = [public_image_model(model) for model in connection.get("models", [])]
            self.json_response({"connection_id": connection["id"], "data": models})
            return
        if path.startswith("/api/images/tasks/"):
            task_id = path.rsplit("/", 1)[-1]
            query = parse_qs(parsed.query)
            connection = find_image_connection(str(query.get("connection_id", [""])[0]))
            if not connection:
                self.json_response({"error": {"message": "找不到该任务对应的生图连接。"}}, 503)
                return
            status, payload = request_remote(
                f"{connection['base_url']}/images/{task_id}",
                headers={"Authorization": f"Bearer {connection['api_key']}"},
            )
            completed = isinstance(payload, dict) and (
                payload.get("status") == "completed" or payload.get("generation_status") == "completed"
            )
            if status < 400 and completed:
                payload = localize_generated_images(payload, task_id)
            self.json_response(payload, status)
            return
        if path.startswith("/api/videos/tasks/"):
            task_id = path.rsplit("/", 1)[-1]
            query = parse_qs(parsed.query)
            connection = find_image_connection(str(query.get("connection_id", [""])[0]))
            if not connection:
                self.json_response({"error": {"message": "找不到该任务对应的生图连接。"}}, 503)
                return
            status, payload = request_remote(
                f"{connection['base_url']}/videos/{task_id}",
                headers={"Authorization": f"Bearer {connection['api_key']}"},
                timeout=120,
            )
            completed = isinstance(payload, dict) and (
                payload.get("status") == "completed" or payload.get("generation_status") == "completed" or payload.get("status") == "succeeded"
            )
            if status < 400 and completed:
                payload = localize_generated_video(payload, task_id)
            self.json_response(payload, status)
            return
        if path == "/api/publish/jobs":
            self.json_response({"jobs": sorted(read_jobs(), key=lambda item: item.get("created_at", ""), reverse=True)[:50]})
            return
        self.serve_static(path)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            if path == "/api/auth/register":
                payload = self.read_json()
                username = str(payload.get("username", "")).strip()
                password = str(payload.get("password", ""))
                register_account(username, password)
                self.json_response({"ok": True, "message": "账号注册成功，请返回登录。"}, 201)
                return
            if path == "/api/auth/login":
                payload = self.read_json()
                client = self.client_address[0]
                recent = [stamp for stamp in LOGIN_ATTEMPTS.get(client, []) if time.time() - stamp < 600]
                if len(recent) >= 8:
                    self.json_response({"error": {"message": "登录尝试过多，请 10 分钟后再试。"}}, 429)
                    return
                username, password = str(payload.get("username", "")).strip(), str(payload.get("password", ""))
                account = verify_credentials(username, password)
                if not account:
                    recent.append(time.time())
                    LOGIN_ATTEMPTS[client] = recent
                    self.json_response({"error": {"message": "账号或密码不正确。"}}, 401)
                    return
                LOGIN_ATTEMPTS.pop(client, None)
                token = create_session(
                    str(account["username"]), str(account.get("role", "member")),
                    bool(account.get("must_change_password")),
                )
                self.json_response({
                    "ok": True, "user": account["username"], "role": account.get("role", "member"),
                    "must_change_password": bool(account.get("must_change_password")),
                }, headers={"Set-Cookie": self.session_cookie(token)})
                return
            if path == "/api/auth/change-password":
                session = self.current_session_data()
                if not session:
                    self.json_response({"error": {"message": "登录状态已失效，请重新登录。"}}, 401)
                    return
                payload = self.read_json()
                new_password = str(payload.get("password", ""))
                update_password(str(session["username"]), new_password)
                with SESSIONS_LOCK:
                    session["must_change_password"] = False
                self.json_response({"ok": True, "user": session["username"]})
                return
            if path == "/api/auth/logout":
                token = self.cookie_value("lumina_session")
                with SESSIONS_LOCK:
                    SESSIONS.pop(token, None)
                self.json_response({"ok": True}, headers={"Set-Cookie": self.session_cookie("", clear=True)})
                return
            if not self.require_auth():
                return
            if path == "/api/admin/image-connections":
                connection = save_image_connection(self.read_json())
                self.json_response({"ok": True, "connection": connection, "settings": public_settings()})
                return
            if path == "/api/admin/image-connections/active":
                payload = self.read_json()
                set_active_image_connection(str(payload.get("id", "")))
                self.json_response({"ok": True, "settings": public_settings()})
                return
            if path == "/api/admin/settings":
                payload = self.read_json()
                updates = payload.get("settings", {})
                if not isinstance(updates, dict):
                    raise ValueError("设置内容格式不正确。")
                allowed_updates = {key: value for key, value in updates.items() if key in SETTING_KEYS and value not in {None, ""}}
                save_runtime_settings(allowed_updates)
                self.json_response({"ok": True, "settings": public_settings()})
                return
            if path.startswith("/api/admin/test/"):
                service = path.rsplit("/", 1)[-1]
                if service == "image":
                    connection = find_image_connection()
                    if not connection:
                        raise ValueError("请先添加一个生图连接。")
                    refreshed = save_image_connection({"id": connection["id"]})
                    self.json_response({"ok": True, "message": f"图片服务连接正常，可用模型 {len(refreshed['models'])} 个。"})
                    return
                if service == "facebook":
                    validate_platform_config("facebook")
                    if FB_MODE == "mcp_http":
                        login = facebook_mcp_login_status()
                        if login["is_logged_in"]:
                            name = login.get("username") or "Facebook 账号"
                            self.json_response({"ok": True, "is_logged_in": True, "message": f"Facebook MCP 连接正常；已登录：{name}"})
                            return
                        self.json_response({"ok": True, "is_logged_in": False, "message": "Facebook MCP 服务可访问，但账号尚未登录。请在 MCP 服务中登录 Facebook。"})
                        return
                    query = urlencode({"fields": "id,name", "access_token": FB_TOKEN})
                    status, result = request_remote(f"{FB_BASE}/{FB_PAGE_ID}?{query}", timeout=30)
                    if status >= 400:
                        raise RuntimeError(result.get("error", {}).get("message", "Facebook 连接失败"))
                    self.json_response({"ok": True, "message": f"Facebook 主页连接正常：{result.get('name', result.get('id', '已验证'))}"})
                    return
                if service == "xiaohongshu":
                    validate_platform_config("xiaohongshu")
                    if XHS_MODE == "mcp_http":
                        headers = {}
                        if XHS_TOKEN:
                            headers["Authorization"] = f"Bearer {XHS_TOKEN}"
                        login = xhs_mcp_login_status()
                        if login["is_logged_in"]:
                            login_text = f"已登录：{login.get('username') or login.get('user_id') or '小红书账号'}"
                            self.json_response({"ok": True, "is_logged_in": True, "message": f"小红书 MCP 连接正常；{login_text}"})
                            return
                        qr_status, qr_result = request_remote(xhs_mcp_url("/api/v1/login/qrcode"), headers=headers, timeout=60)
                        if qr_status >= 400 or qr_result.get("success") is False:
                            raise RuntimeError(qr_result.get("details") or qr_result.get("error") or qr_result.get("message") or "小红书登录二维码获取失败")
                        qr_data = qr_result.get("data") if isinstance(qr_result.get("data"), dict) else {}
                        self.json_response({
                            "ok": True,
                            "is_logged_in": False,
                            "qrcode_img": qr_data.get("img", ""),
                            "message": "小红书 MCP 连接正常；请在二维码过期前扫码登录。",
                        })
                        return
                    if not XHS_ENDPOINT.startswith("https://"):
                        raise ValueError("生产环境的小红书发布地址必须使用 HTTPS。")
                    self.json_response({"ok": True, "message": "小红书适配器配置完整；为避免误发内容，未调用发布端点。"})
                    return
                if service == "llm":
                    result = llm_chat_completion([
                        {"role": "system", "content": "只输出 JSON。"},
                        {"role": "user", "content": "{\"ok\": true, \"message\": \"LLM 文案服务连接正常\"}"},
                    ], temperature=0.1, timeout=60)
                    content = str((((result.get("choices") or [{}])[0].get("message") or {}).get("content")) or "")
                    parsed = parse_llm_json_text(content)
                    self.json_response({"ok": True, "message": str(parsed.get("message") or "LLM 文案服务连接正常。")})
                    return
                raise ValueError("未知的服务类型。")
            if path == "/api/admin/xiaohongshu/logout":
                validate_platform_config("xiaohongshu")
                if XHS_MODE != "mcp_http":
                    raise ValueError("当前小红书发布方式不支持 MCP 账号切换。")
                xhs_mcp_delete_cookies()
                self.json_response({"ok": True, "message": "已清除小红书 MCP 登录状态，请重新扫码登录。"})
                return
            if path == "/api/publish/media":
                asset = self.save_publish_media_upload()
                self.json_response({"ok": True, "asset": asset})
                return
            if path == "/api/copy/generate":
                payload = self.read_json()
                self.json_response({"ok": True, "copy": generate_publish_copy(payload)})
                return
            if path == "/api/videos/reference-media":
                reference = self.save_video_reference_upload()
                self.json_response({"ok": True, "reference": reference})
                return
            if path == "/api/images/generate":
                payload = self.read_json()
                connection_id = str(payload.pop("connection_id", ""))
                connection = find_image_connection(connection_id)
                if not connection:
                    self.json_response({"error": {"message": "没有可用的生图连接，已阻止生产请求。"}}, 503)
                    return
                if not payload.get("prompt"):
                    raise ValueError("请填写图片生成描述。")
                payload.update({"async": True, "n": 1, "response_format": "url"})
                payload.setdefault("model", connection.get("default_model") or IMAGE_MODEL)
                available_models = {str(item.get("id")) for item in connection.get("models", [])}
                if available_models and payload["model"] not in available_models:
                    raise ValueError("当前连接不支持所选模型，请重新选择。")
                payload.pop("output_type", None)
                status, result = request_remote(
                    f"{connection['base_url']}/images/generations", method="POST",
                    headers={"Authorization": f"Bearer {connection['api_key']}", "Content-Type": "application/json"},
                    body=json.dumps(payload, ensure_ascii=False).encode("utf-8"), timeout=120,
                )
                if status < 400 and isinstance(result, dict) and isinstance(result.get("data"), list):
                    result = localize_generated_images(result, uuid.uuid4().hex)
                self.json_response(result, status)
                return
            if path == "/api/images/edit":
                raw = self.read_body()
                connection = find_image_connection(self.headers.get("X-Image-Connection", ""))
                if not connection:
                    self.json_response({"error": {"message": "没有可用的生图连接，已阻止生产图生图请求。"}}, 503)
                    return
                content_type = self.headers.get("Content-Type", "")
                if "multipart/form-data" not in content_type:
                    raise ValueError("图生图请求必须使用 multipart/form-data。")
                requested_model = self.headers.get("X-Image-Model", "")
                available_models = {str(item.get("id")) for item in connection.get("models", [])}
                if requested_model and available_models and requested_model not in available_models:
                    raise ValueError("当前连接不支持所选模型，请重新选择。")
                status, result = request_remote(
                    f"{connection['base_url']}/images/edits", method="POST",
                    headers={"Authorization": f"Bearer {connection['api_key']}", "Content-Type": content_type},
                    body=raw, timeout=180,
                )
                if status < 400 and isinstance(result, dict) and isinstance(result.get("data"), list):
                    result = localize_generated_images(result, uuid.uuid4().hex)
                self.json_response(result, status)
                return
            if path == "/api/videos/generate":
                payload = self.read_json()
                connection_id = str(payload.pop("connection_id", ""))
                requested_model = str(payload.get("model", ""))
                connection = find_image_connection(connection_id, requested_model)
                if not connection:
                    self.json_response({"error": {"message": "没有可用的视频模型连接。"}}, 503)
                    return
                prompt = str(payload.get("prompt", "")).strip()
                if not prompt:
                    raise ValueError("请填写视频生成提示词。")
                payload.setdefault("model", "seedance2-fast")
                payload.setdefault("size", "720x1280")
                payload.setdefault("seconds", 5)
                payload.setdefault("async", True)
                payload.setdefault("response_format", "url")
                status, result = request_remote(
                    f"{connection['base_url']}/video/generations", method="POST",
                    headers={"Authorization": f"Bearer {connection['api_key']}", "Content-Type": "application/json"},
                    body=json.dumps(payload, ensure_ascii=False).encode("utf-8"), timeout=180,
                )
                if status == 404:
                    status, result = request_remote(
                        f"{connection['base_url']}/videos", method="POST",
                        headers={"Authorization": f"Bearer {connection['api_key']}", "Content-Type": "application/json"},
                        body=json.dumps(payload, ensure_ascii=False).encode("utf-8"), timeout=180,
                    )
                if status < 400 and isinstance(result, dict) and video_url_from_payload(result):
                    result = localize_generated_video(result, uuid.uuid4().hex)
                self.json_response(result, status)
                return
            if path == "/api/publish":
                payload = self.read_json()
                platforms = payload.get("platforms", [])
                if not platforms:
                    raise ValueError("请至少选择一个发布平台。")
                for platform in platforms:
                    validate_platform_config(platform)
                results = []
                failures = []
                for platform in platforms:
                    record = {
                        "id": uuid.uuid4().hex,
                        "platform": platform,
                        "schedule_at": utc_now(),
                        "status": "publishing",
                        "created_at": utc_now(),
                        "payload": payload,
                        "mode": "now",
                    }
                    try:
                        result = publish_payload(platform, payload)
                        record["result"] = result
                        record["status"] = "published"
                        record["published_at"] = utc_now()
                        results.append(result)
                    except Exception as exc:
                        record["status"] = "failed"
                        record["error"] = str(exc)
                        failures.append(f"{platform}：{exc}")
                    finally:
                        append_publish_record(record)
                if failures:
                    raise RuntimeError("；".join(failures))
                self.json_response({"ok": True, "results": results})
                return
            if path == "/api/publish/schedule":
                payload = self.read_json()
                platforms = payload.get("platforms", [])
                schedule_at = payload.get("schedule_at")
                if not platforms or not schedule_at:
                    raise ValueError("定时发布需要平台和发布时间。")
                for platform in platforms:
                    validate_platform_config(platform)
                jobs = read_jobs()
                new_jobs = []
                for platform in platforms:
                    job = {
                        "id": uuid.uuid4().hex,
                        "platform": platform,
                        "schedule_at": schedule_at,
                        "status": "scheduled",
                        "created_at": utc_now(),
                        "payload": {key: value for key, value in payload.items() if key not in {"platforms", "schedule_at"}},
                        "mode": "schedule",
                    }
                    jobs.append(job)
                    new_jobs.append(job)
                write_jobs(jobs)
                self.json_response({"ok": True, "jobs": new_jobs}, 201)
                return
            self.json_response({"error": {"message": "接口不存在"}}, 404)
        except json.JSONDecodeError:
            self.json_response({"error": {"message": "请求 JSON 格式不正确。"}}, 400)
        except ValueError as exc:
            self.json_response({"error": {"message": str(exc)}}, 400)
        except Exception as exc:
            self.json_response({"error": {"message": str(exc)}}, 502)

    def do_DELETE(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        try:
            if not self.require_auth():
                return
            prefix = "/api/admin/image-connections/"
            if path.startswith(prefix):
                connection_id = path[len(prefix):].strip()
                if not connection_id:
                    raise ValueError("缺少生图连接 ID。")
                delete_image_connection(connection_id)
                self.json_response({"ok": True, "settings": public_settings()})
                return
            self.json_response({"error": {"message": "接口不存在"}}, 404)
        except ValueError as exc:
            self.json_response({"error": {"message": str(exc)}}, 400)
        except Exception as exc:
            self.json_response({"error": {"message": str(exc)}}, 502)

    def serve_static(self, path: str) -> None:
        if path.startswith("/generated/"):
            target = (GENERATED_IMAGE_STORE / Path(path).name).resolve()
            try:
                target.relative_to(GENERATED_IMAGE_STORE.resolve())
            except ValueError:
                self.send_error(404)
                return
            if not target.exists() or not target.is_file():
                self.send_error(404)
                return
            content = target.read_bytes()
            mime = mimetypes.guess_type(str(target))[0] or "image/jpeg"
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(content)
            return
        if path.startswith("/publish-media/"):
            target = (PUBLISH_MEDIA_STORE / Path(path).name).resolve()
            try:
                target.relative_to(PUBLISH_MEDIA_STORE.resolve())
            except ValueError:
                self.send_error(404)
                return
            if not target.exists() or not target.is_file():
                self.send_error(404)
                return
            mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            size = target.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            with target.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            return
        if path.startswith("/video-references/"):
            target = (VIDEO_REFERENCE_STORE / Path(path).name).resolve()
            try:
                target.relative_to(VIDEO_REFERENCE_STORE.resolve())
            except ValueError:
                self.send_error(404)
                return
            if not target.exists() or not target.is_file():
                self.send_error(404)
                return
            mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            size = target.stat().st_size
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            with target.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
            return
        relative = "index.html" if path in {"", "/"} else path.lstrip("/")
        target = (STATIC / relative).resolve()
        if STATIC.resolve() not in target.parents and target != STATIC.resolve():
            self.send_error(403)
            return
        if not target.exists() or not target.is_file():
            target = STATIC / "index.html"
        content = target.read_bytes()
        mime = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache, must-revalidate")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data: blob: https:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        self.end_headers()
        self.wfile.write(content)


def main() -> None:
    port = int(os.getenv("PORT", "8787"))
    threading.Thread(target=scheduler_loop, daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", port), AppHandler)
    print(f"\nLUMINA Jewelry Studio 已启动：http://127.0.0.1:{port}\n按 Ctrl+C 停止。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
