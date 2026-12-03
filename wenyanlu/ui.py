"""Loopback-only browser interface for school-qualified advisor reports."""
from __future__ import annotations

import argparse
import json
import re
import threading
import webbrowser
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote
from uuid import uuid4

from wenyanlu.pipelines.advisor_html import save_html
from wenyanlu.pipelines.paper_profile import PROJECT, prepare_profile
from .agent import DEFAULT_FOCUS, run
from .connection_store import ConnectionStore
from .directory import Candidate, candidates
from .models import PROVIDERS, Model, ModelError


def model_options(form):
    provider = form.get("provider", "offline")
    if provider != "offline" and provider not in PROVIDERS:
        raise ValueError("请选择列表中的模型服务。")
    base = form.get("base") or (PROVIDERS[provider].base if provider in PROVIDERS else "")
    return {"provider": provider, "model": form.get("model") or None, "api_key": form.get("key", ""),
            "base_url": base, "protocol": form.get("protocol") or None}


def validated_settings(options):
    """Canonicalize the endpoint for storage and credential lookup, even when saving without a key."""
    if options["provider"] == "offline":
        raise ValueError("请选择模型服务后再使用本机配置。")
    model = Model.configure(**options, require_key=False)
    return {"provider": model.provider, "model": model.name, "base": model.base,
            "protocol": model.protocol, "key": model.key}


class App(ThreadingHTTPServer):
    def __init__(self, port=0, output=None, store=None):
        super().__init__(("127.0.0.1", port), Handler)
        self.origin = f"http://127.0.0.1:{self.server_port}"
        self.output = output or PROJECT / "outputs" / "界面报告"
        self.store = ConnectionStore() if store is None else store
        self.searches = OrderedDict()
        self.lock = threading.Lock()

    def connection(self, form):
        options = model_options(form)
        if not form.get("profile_id"):
            return options
        target = validated_settings(options)
        return model_options(self.store.resolve(form["profile_id"], target))

    def save_profile(self, form):
        settings = validated_settings(model_options(form))
        profile = self.store.save(form.get("id", ""), form.get("label", ""), settings, form.get("remember_key", False))
        return {"profile": profile}

    def test_model(self, form):
        settings = self.connection(form)
        if settings["provider"] == "offline":
            raise ValueError("请选择要测试的模型服务。")
        model = Model.configure(**settings)
        model.reply("Reply briefly.", [{"role": "user", "content": "Reply OK."}])
        return {"message": f"连接成功，{model.name} 已返回文本。"}

    def search(self, school, name):
        people = candidates(school, name)
        token = uuid4().hex
        with self.lock:
            self.searches[token] = (school, name, people)
            if len(self.searches) > 64:
                self.searches.popitem(last=False)
        return {"search": token, "automatic": len(people) == 1 and people[0].local,
                "candidates": [{"label": p.label, "id": p.author_id} for p in people]}

    def generate(self, form):
        with self.lock:
            record = self.searches.get(form.get("search"))
        if record is None:
            raise ValueError("查询已过期，请重新输入学校和姓名。")
        school, name, people = record
        index = form.get("index")
        if type(index) is not int or not 0 <= index < len(people):
            raise ValueError("请选择本次查询中的导师。")
        person: Candidate = people[index]
        settings = self.connection(form)
        profile = prepare_profile(person.bibliography(500), scholar_online=True,
                                  scholar_profile=form.get("scholar_profile", ""), scholar_html=form.get("scholar_html"))
        model_name = settings.pop("model")
        profile["agent"] = run(profile, model_name=model_name, focus=DEFAULT_FOCUS, lookup_theses=True, **settings)
        label = re.sub(r"[^\w.-]+", "_", f"{school}-{name}")[:64]
        filename = f"{label}-{uuid4().hex[:12]}-调研报告.html"
        save_html(profile, self.output / filename)
        return {"url": "/reports/" + quote(filename), "filename": filename}

    def report_path(self, route):
        filename = unquote(route.removeprefix("/reports/"))
        if not re.fullmatch(r"[\w.-]+-[0-9a-f]{12}-调研报告\.html", filename):
            return None
        path = self.output / filename
        return path if path.is_file() and not path.is_symlink() else None


class Handler(BaseHTTPRequestHandler):
    def respond(self, payload, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(payload)

    def send_json(self, payload, status=200):
        self.respond(json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8", status)

    def local_host(self):
        return "http://" + self.headers.get("Host", "") == self.server.origin

    def do_GET(self):
        if not self.local_host():
            self.send_error(403)
        elif self.path == "/":
            html = Path(__file__).with_name("ui.html").read_bytes()
            defaults = {key: {"model": spec.default_model, "base": spec.base} for key, spec in PROVIDERS.items()}
            self.respond(html.replace(b"__MODEL_DEFAULTS__", json.dumps(defaults).encode()), "text/html; charset=utf-8")
        elif self.path in {"/ui.css", "/ui.js"}:
            asset = Path(__file__).with_name(self.path[1:])
            mime = "text/css" if asset.suffix == ".css" else "text/javascript"
            self.respond(asset.read_bytes(), mime + "; charset=utf-8")
        elif self.path == "/api/profiles":
            try:
                self.send_json({"profiles": self.server.store.list(), "can_remember_key": self.server.store.can_remember_key})
            except (ValueError, OSError):
                self.send_json({"error": "无法读取已保存的 API 配置。请检查本机配置目录。"}, 500)
        elif self.path.startswith("/reports/") and (path := self.server.report_path(self.path)):
            self.respond(path.read_bytes(), "text/html; charset=utf-8")
        else:
            self.send_error(404)

    def do_POST(self):
        if not self.local_host() or self.headers.get("Origin") != self.server.origin:
            self.send_error(403)
            return
        if self.headers.get_content_type() != "application/json":
            self.send_error(415)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= (6 * 1024 * 1024 if self.path == "/api/report" else 32768):
                raise ValueError("请求内容过长或为空。")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("表单数据格式错误。")
            for field, value in data.items():
                expected = str
                if self.path == "/api/profiles/save" and field == "remember_key":
                    expected = bool
                elif self.path == "/api/report" and field == "index":
                    expected = int
                if type(value) is not expected:
                    raise ValueError("表单数据格式错误。")
            if self.path == "/api/search":
                result = self.server.search(data.get("school", "").strip(), data.get("name", "").strip())
            elif self.path == "/api/test-model":
                result = self.server.test_model(data)
            elif self.path == "/api/profiles/save":
                result = self.server.save_profile(data)
            elif self.path == "/api/profiles/delete":
                self.server.store.delete(data.get("id", ""))
                result = {"deleted": True}
            elif self.path == "/api/report":
                result = self.server.generate(data)
            else:
                self.send_error(404)
                return
        except (ModelError, ValueError, TimeoutError) as exc:
            self.send_json({"error": str(exc)}, 400)
            return
        except (OSError, KeyError, TypeError, IndexError):
            self.send_json({"error": "生成失败，请检查数据服务和报告目录后重试。"}, 500)
            return
        self.send_json(result)


def main():
    parser = argparse.ArgumentParser(description="打开问研录本地界面")
    parser.add_argument("--port", type=int, default=0, help="本机端口，默认自动分配")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if (PROJECT / ".env").is_file():
        from dotenv import load_dotenv
        load_dotenv(PROJECT / ".env", override=False, interpolate=False)
    with App(args.port) as app:
        print(f"问研录 · {app.origin}/\n报告目录 · {app.output}", flush=True)
        if not args.no_browser:
            webbrowser.open(app.origin + "/")
        try:
            app.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
