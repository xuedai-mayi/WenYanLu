"""Model configuration and the two supported HTTP message formats."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Provider:
    prefix: str
    key_env: str
    base: str
    default_model: str = ""


PROVIDERS = {
    "openai": Provider("OPENAI", "OPENAI_API_KEY", "https://api.openai.com/v1", "gpt-4.1-mini"),
    "deepseek": Provider("DEEPSEEK", "DEEPSEEK_API_KEY", "https://api.deepseek.com", "deepseek-flash"),
    "qwen": Provider("QWEN", "DASHSCOPE_API_KEY", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus"),
    "gemini": Provider("GEMINI", "GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai"),
    "anthropic": Provider("ANTHROPIC", "ANTHROPIC_API_KEY", "https://api.anthropic.com/v1"),
    "custom": Provider("CUSTOM", "CUSTOM_API_KEY", ""),
}


class ModelError(Exception):
    """User-facing error containing no credentials or raw remote response."""


@dataclass(frozen=True)
class Model:
    provider: str
    name: str
    base: str
    key: str = field(repr=False)
    protocol: str = "chat"

    @classmethod
    def configure(cls, provider: str, model: str | None, *, api_key: str | None = None,
                  base_url: str | None = None, protocol: str | None = None,
                  require_key: bool = True) -> Model:
        spec = PROVIDERS[provider]
        if base_url is None:
            base_url = os.getenv(spec.prefix + "_BASE_URL") or spec.base
        base = base_url.rstrip("/")
        name = model or os.getenv(spec.prefix + "_MODEL")
        if provider == "openai" and not name:
            name = os.getenv("SMART_MODEL") or os.getenv("MODEL_NAME")
        name = name or spec.default_model
        if not base or not name:
            raise ModelError(f"请设置 {spec.prefix}_BASE_URL 和模型名称（--model 或 {spec.prefix}_MODEL）。")
        expected = "messages" if provider == "anthropic" else "chat"
        protocol = protocol or expected
        if protocol not in {"chat", "messages"} or (provider != "custom" and protocol != expected):
            raise ModelError("所选服务与接口协议不匹配。")
        try:
            url = urlsplit(base)
            url.port  # Check that an explicit port is valid before making a request.
        except ValueError:
            raise ModelError("请检查接口地址及端口。") from None
        local = url.hostname in {"localhost", "127.0.0.1", "::1"}
        if not url.hostname or url.username or url.password or url.query or url.fragment or not (
            url.scheme == "https" or (local and url.scheme == "http")
        ):
            raise ModelError(f"{spec.prefix}_BASE_URL 应为 HTTPS 地址，本机服务也可使用 HTTP。")
        key = (os.environ.get(spec.key_env, "") if api_key is None else api_key).strip()
        if require_key and not key and not (provider == "custom" and local):
            raise ModelError(f"请填写 API Key，或在命令行环境中设置 {spec.key_env}。")
        suffix = "/messages" if protocol == "messages" else "/chat/completions"
        if base.endswith(("/messages", "/chat/completions")):
            if not base.endswith(suffix):
                raise ModelError("完整接口地址与所选协议不匹配。")
            base = base[:-len(suffix)]
        return cls(provider, name, base, key, protocol)

    def reply(self, system: str, messages: list[dict]) -> str:
        try:
            import httpx
        except ImportError:
            raise ModelError("请在当前 Python 环境安装 httpx。") from None
        payload = {"model": self.name, "messages": messages}
        headers = {}
        if self.protocol == "messages":
            endpoint = "/messages"
            payload.update(system=system, max_tokens=2048)
            headers["anthropic-version"] = "2023-06-01"
            if self.key:
                headers["x-api-key"] = self.key
        else:
            endpoint = "/chat/completions"
            payload["messages"] = [{"role": "system", "content": system}, *messages]
            if self.key:
                headers["Authorization"] = "Bearer " + self.key
        try:
            response = httpx.post(self.base + endpoint, headers=headers, json=payload, timeout=60)
            response.raise_for_status()
            data = response.json()
            if self.protocol == "messages":
                answer = "".join(block["text"] for block in data["content"] if block["type"] == "text")
            else:
                answer = data["choices"][0]["message"]["content"]
            if not isinstance(answer, str) or not answer.strip():
                raise ValueError
            return answer.strip()
        except httpx.HTTPStatusError as exc:
            raise ModelError(f"{self.provider} 返回 HTTP {exc.response.status_code}，请核对密钥、模型、配额和接口地址。") from None
        except httpx.RequestError:
            raise ModelError(f"{self.provider} 连接失败或请求超时。") from None
        except (KeyError, IndexError, TypeError, ValueError):
            raise ModelError(f"{self.provider} 未返回可读的模型文本。") from None
