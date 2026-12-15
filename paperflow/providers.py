"""OpenAI-compatible translation settings. Only this module persists credentials."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit, urlunsplit

import httpx

from .core import HOME, PaperError

CONFIG = HOME / "api.json"
LOCK = threading.RLock()
MAX_MODELS = 2000


def normalize_base(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 2048 or re.search(r"[\s\\?#\x00-\x1f\x7f]", value):
        raise PaperError("请填写有效的 API 地址，地址中不要包含密钥、空格或查询参数。")
    try:
        u = urlsplit(value)
        if (
            u.scheme not in {"http", "https"}
            or not u.hostname
            or u.username is not None
            or u.port == 0
            or "%" in u.netloc
            or u.netloc.endswith(":")
            or any(seg in {".", ".."} for seg in u.path.split("/"))
        ):
            raise ValueError
        path = re.sub(r"/(?:chat/completions|models)$", "", u.path.rstrip("/")).rstrip("/")
        base = urlunsplit((u.scheme, u.netloc.lower(), path or "/v1", "", ""))
        httpx.URL(base)
        return base
    except (ValueError, UnicodeError, httpx.InvalidURL):
        raise PaperError(
            "请填写完整的 HTTP 或 HTTPS 地址，例如 https://api.example.com/v1。"
        ) from None


def validate_model(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 256 or re.search(r"[\x00-\x1f\x7f]", value):
        raise PaperError("请选择或填写有效的模型 ID。")
    return value


def model_ids(values, secret: str = "") -> tuple[str, ...]:
    ids = {}
    for v in values:
        if isinstance(v, str) and v.strip() and not (len(secret) >= 6 and secret in v):
            try:
                ids[validate_model(v)] = None
            except PaperError:
                continue
        if len(ids) == MAX_MODELS:
            break
    return tuple(ids)


@dataclass(frozen=True)
class Provider:
    base: str = ""
    model: str = ""
    key: str = field(default="", repr=False)
    models: tuple[str, ...] = ()
    source: str = "none"

    @property
    def identity(self) -> str:
        return hashlib.sha256(self.base.encode()).hexdigest() if self.base else ""

    @property
    def ready(self) -> bool:
        return bool(self.base and self.model)

    def public(self) -> dict:
        return {
            "base": self.base,
            "host": urlsplit(self.base).netloc,
            "id": self.identity,
            "model": self.model,
            "models": self.models,
            "has_key": bool(self.key),
            "source": self.source,
        }

    def headers(self) -> dict:
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    def select(self, model: str = "", identity: str = "") -> Provider:
        if not self.ready:
            raise PaperError("请先在“配置 API”中保存地址和翻译模型。")
        if identity and identity != self.identity:
            raise PaperError("API 地址已更改。请重新选择服务和模型，避免将论文发往其他地址。")
        return replace(self, model=validate_model(model or self.model))


def _build(base: str, model: str, key: str, models, source: str, require_model=True) -> Provider:
    base = normalize_base(base)
    key = key.strip()
    if key and not re.fullmatch(r"[!-~]{1,8192}", key):
        raise PaperError("API Key 格式无效，请检查是否有空格或换行。")
    model = validate_model(model) if require_model or model.strip() else ""
    if key and len(key) >= 6 and (key in model or key in base):
        raise PaperError("请将 API Key 单独填在密钥栏。")
    return Provider(base, model, key, model_ids([model, *models], key), source)


def current() -> Provider:
    with LOCK:
        try:
            if CONFIG.is_file():
                data = json.loads(CONFIG.read_text(encoding="utf-8"))
                return _build(data["base"], data["model"], data["key"], data["models"], "saved")
            base = os.getenv("PAPERFLOW_API_BASE", "")
            if not base:
                return Provider()
            return _build(
                base,
                os.getenv("PAPERFLOW_API_MODEL", ""),
                os.getenv("PAPERFLOW_API_KEY", ""),
                (),
                "env",
                False,
            )
        except (OSError, ValueError, KeyError, TypeError, AttributeError, PaperError):
            # A malformed config must never prevent use of the local engines.
            return Provider(source="invalid")


def draft(
    base: str,
    model: str = "",
    key: str | None = None,
    models: list[str] | None = None,
    require_model: bool = True,
) -> Provider:
    base = normalize_base(base)
    old = current()
    if key is None:
        # Never silently reuse a credential for a different scheme, host, port or path.
        key = old.key if old.base == base else ""
    if models is None:
        models = old.models if old.base == base else ()
    return _build(base, model, key, models, "saved", require_model)


def save(provider: Provider) -> None:
    payload = {
        "base": provider.base,
        "model": provider.model,
        "key": provider.key,
        "models": provider.models,
    }
    with LOCK:
        try:
            CONFIG.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=CONFIG.parent, prefix=".api-", delete=False
            ) as tmp:
                try:
                    os.fchmod(tmp.fileno(), 0o600)
                    json.dump(payload, tmp, ensure_ascii=False)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                    os.replace(tmp.name, CONFIG)
                finally:
                    if os.path.exists(tmp.name):
                        os.unlink(tmp.name)
        except OSError:
            raise PaperError("无法保存 API 设置，请检查本地配置目录权限。") from None


def reset() -> Provider:
    with LOCK:
        try:
            CONFIG.unlink(missing_ok=True)
        except OSError:
            raise PaperError("无法清除 API 设置，请检查本地配置目录权限。") from None
        return current()


def _request(provider: Provider, messages: list[dict] | None = None, timeout: int = 20) -> dict:
    try:
        options = {"headers": provider.headers(), "timeout": timeout, "follow_redirects": False}
        if messages is None:
            res = httpx.get(provider.base + "/models", **options)
        else:
            res = httpx.post(
                provider.base + "/chat/completions",
                **options,
                json={"model": provider.model, "messages": messages},
            )
        if res.status_code >= 300:
            hints = {
                400: "请检查模型 ID 和 Chat Completions 兼容性。",
                401: "请检查 API Key。",
                403: "请检查 API Key 和模型权限。",
                404: "请检查 Base URL 和模型 ID。",
                429: "请求受限，请检查额度或稍后重试。",
            }
            hint = hints.get(res.status_code, "请检查服务地址或稍后重试。")
            if messages is None and res.status_code in {404, 405, 501}:
                hint = "此地址未提供模型列表，可手动填写模型 ID。"
            raise PaperError(f"API 请求失败（HTTP {res.status_code}）。{hint}")
        data = res.json()
        if not isinstance(data, dict):
            raise ValueError
        return data
    except httpx.TimeoutException:
        raise PaperError("API 请求超时，请检查服务地址和网络。") from None
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, UnicodeError, RecursionError):
        raise PaperError("无法连接 API 或返回格式无效，请检查地址及 API 兼容性。") from None


def list_models(provider: Provider) -> tuple[str, ...]:
    data = _request(provider)
    items = data.get("data", data.get("models"))
    if not isinstance(items, list):
        raise PaperError("此 API 未返回模型列表，可手动填写模型 ID。")
    ids = model_ids(
        (v.get("id") or v.get("name") if isinstance(v, dict) else v for v in items), provider.key
    )
    if not ids:
        raise PaperError("没有可用模型，可检查权限或手动填写模型 ID。")
    return tuple(sorted(ids, key=str.casefold))


def chat(provider: Provider, messages: list[dict], timeout=120) -> str:
    data = _request(provider, messages, timeout)
    try:
        value = data["choices"][0]["message"]["content"]
        if (
            isinstance(value, str)
            and value.strip()
            and not (len(provider.key) >= 6 and provider.key in value)
        ):
            return value.strip()
    except (TypeError, KeyError, IndexError):
        pass
    raise PaperError("API 未返回可用的译文，请确认该模型支持 Chat Completions。")
