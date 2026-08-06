#!/usr/bin/env python3
"""Local Facebook MCP-compatible HTTP helper."""

from __future__ import annotations

import argparse
import html
import json
import os
import subprocess
import time
import uuid
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "facebook_mcp"
OUTBOX = DATA / "outbox"
STATE_FILE = DATA / "state.json"
DATA.mkdir(parents=True, exist_ok=True)
OUTBOX.mkdir(parents=True, exist_ok=True)

MAX_BODY = 35 * 1024 * 1024
FACEBOOK_HOME = "https://www.facebook.com/"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def write_json(path: Path, payload: dict[str, Any]) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def copy_to_clipboard(text: str) -> bool:
    if os.name != "nt":
        return False
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
            input=text,
            text=True,
            encoding="utf-8",
            check=True,
        )
        return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        subprocess.run(["clip.exe"], input=text, text=True, encoding="utf-8", check=True)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def build_caption(payload: dict[str, Any]) -> str:
    title = str(payload.get("title") or "").strip()
    content = str(payload.get("content") or "").strip()
    tags = payload.get("tags") or []
    tag_text = " ".join(f"#{str(tag).strip().lstrip('#')}" for tag in tags if str(tag).strip())
    return "\n\n".join(part for part in [title, content, tag_text] if part)


def publish_helper_html(payload: dict[str, Any], package_file: Path) -> str:
    caption = build_caption(payload)
    image_blocks = []
    for raw in payload.get("images") or []:
        image = Path(str(raw))
        src = image.resolve().as_uri() if image.exists() else ""
        image_blocks.append(
            "<figure>"
            f"<img src=\"{html.escape(src)}\" alt=\"\">"
            f"<figcaption>{html.escape(str(image))}</figcaption>"
            "</figure>"
        )
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>Facebook Publish Helper</title>
  <style>
    body {{ font-family: Arial, sans-serif; margin: 32px; color: #1f2937; }}
    main {{ max-width: 960px; margin: 0 auto; }}
    textarea {{ width: 100%; min-height: 220px; box-sizing: border-box; padding: 12px; }}
    .images {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 12px; margin-top: 16px; }}
    figure {{ margin: 0; border: 1px solid #ddd; padding: 8px; }}
    img {{ width: 100%; height: 160px; object-fit: contain; background: #f3f4f6; }}
    figcaption {{ font-size: 12px; word-break: break-all; color: #4b5563; margin-top: 6px; }}
    code {{ background: #f3f4f6; padding: 2px 4px; }}
  </style>
</head>
<body>
  <main>
    <h1>Facebook 发布辅助页</h1>
    <p>文案已尝试复制到剪贴板。Facebook 打开后，把下面文案粘贴到发帖框，并上传这些本地图片。</p>
    <p>本地发布包：<code>{html.escape(str(package_file))}</code></p>
    <textarea readonly>{html.escape(caption)}</textarea>
    <section class="images">{''.join(image_blocks)}</section>
  </main>
</body>
</html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "facebook-mcp-local/0.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        print(f"[facebook-mcp] {self.address_string()} - {fmt % args}")

    def json_response(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type,Authorization")
        self.end_headers()
        self.wfile.write(body)

    def read_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length > MAX_BODY:
            raise ValueError("Request body is too large.")
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8") or "{}")

    def do_OPTIONS(self) -> None:
        self.json_response({"ok": True})

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in {"/api/health", "/health"}:
            self.json_response({"ok": True, "service": "facebook-mcp-local"})
            return
        if path == "/api/v1/login/status":
            state = read_json(STATE_FILE, {})
            self.json_response({
                "ok": True,
                "is_logged_in": bool(state.get("is_logged_in")),
                "account": state.get("account") or "",
                "message": state.get("message") or "请先在浏览器中登录 Facebook。",
                "login_url": "http://127.0.0.1:%s/api/v1/login/open" % self.server.server_port,
            })
            return
        if path == "/api/v1/login/open":
            write_json(STATE_FILE, {
                "is_logged_in": True,
                "account": "browser-session",
                "message": "已打开 Facebook。确认浏览器里已经登录后即可回到 Lumina 测试连接。",
                "updated_at": utc_now(),
            })
            webbrowser.open(FACEBOOK_HOME)
            self.json_response({"ok": True, "is_logged_in": True, "message": "已打开 Facebook 登录页。"})
            return
        self.json_response({"ok": False, "error": "Not found"}, 404)

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/v1/publish":
            self.json_response({"ok": False, "error": "Not found"}, 404)
            return
        try:
            self.handle_publish(self.read_body())
        except Exception as exc:
            self.json_response({"ok": False, "error": str(exc)}, 500)

    def handle_publish(self, payload: dict[str, Any]) -> None:
        images = [str(item) for item in payload.get("images") or []]
        if not images:
            raise ValueError("Facebook 发布至少需要一张图片。")
        missing = [item for item in images if not Path(item).exists()]
        if missing:
            raise ValueError("图片文件不存在：" + "; ".join(missing[:3]))

        publish_id = uuid.uuid4().hex
        stamp = int(time.time())
        package_file = OUTBOX / f"{stamp}-{publish_id}.json"
        helper_file = OUTBOX / f"{stamp}-{publish_id}.html"
        package = {
            "id": publish_id,
            "created_at": utc_now(),
            "payload": payload,
            "caption": build_caption(payload),
            "images": images,
        }
        write_json(package_file, package)
        helper_file.write_text(publish_helper_html(payload, package_file), encoding="utf-8")

        clipboard_ok = copy_to_clipboard(package["caption"])
        webbrowser.open(helper_file.resolve().as_uri())
        webbrowser.open(FACEBOOK_HOME)
        self.json_response({
            "ok": False,
            "manual_required": True,
            "error": "Facebook MCP 已生成发布辅助包并打开 Facebook；当前本地服务未启用网页自动点击执行器，因此不会伪装成发布成功。",
            "package": str(package_file),
            "helper": str(helper_file),
            "clipboard": clipboard_ok,
        }, 409)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18070)
    parser.add_argument("-port", dest="go_style_port", default="")
    args = parser.parse_args()
    port = args.port
    if args.go_style_port:
        port = int(str(args.go_style_port).lstrip(":"))
    server = ThreadingHTTPServer((args.host, port), Handler)
    print(f"facebook-mcp-local listening on http://{args.host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
