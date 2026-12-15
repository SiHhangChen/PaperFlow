import json
import stat

import httpx
import pytest

from paperflow import providers as p
from paperflow.core import PaperError
from paperflow.pipeline import Options, run
from paperflow.translation import engines, get_engine

BASE = "https://translate.example/v1"
SECRET = "unshared-test-credential"


@pytest.mark.parametrize(
    ("raw", "base"),
    [
        (" HTTPS://TRANSLATE.example/ ", BASE),
        (BASE + "/chat/completions/", BASE),
        (BASE + "/models", BASE),
        ("http://127.0.0.1:8111", "http://127.0.0.1:8111/v1"),
        ("http://[::1]:11434/v1/", "http://[::1]:11434/v1"),
        ("https://gateway.example/openai/v3/", "https://gateway.example/openai/v3"),
    ],
)
def test_normalize(raw, base):
    assert p.normalize_base(raw) == base


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "localhost:1111",
        "file:///tmp/test",
        "http:///none",
        "https://user:password@localhost",
        "https://invalid host",
        "https://invalid:abc/",
        "http://invalid:89999",
        BASE + "?key=test",
        BASE + "#hi",
        BASE + "/../echo",
        BASE + "\\oops",
    ],
)
def test_reject_bad_address(raw):
    with pytest.raises(PaperError):
        p.draft(raw, "model", SECRET)


def test_private_atomic_settings_are_scoped_to_one_address(monkeypatch):
    assert not p.current().ready and not engines()["api"]
    monkeypatch.setenv("PAPERFLOW_API_BASE", BASE)
    monkeypatch.setenv("PAPERFLOW_API_MODEL", "default-model")
    monkeypatch.setenv("PAPERFLOW_API_KEY", SECRET)
    assert p.current().source == "env" and engines()["api"]
    config = p.draft(BASE + "/", "first", models=["first", "second", "first"])
    p.save(config)
    assert p.CONFIG.is_file() and stat.S_IMODE(p.CONFIG.stat().st_mode) == 0o600
    assert SECRET not in repr(config) and SECRET not in repr(p.current().public())
    assert p.current().key == SECRET
    assert p.current().models == ("first", "second")
    assert p.draft(BASE, "another").key == SECRET
    assert p.draft(BASE, "another", "").headers() == {}
    for address in ["https://other.example", BASE + "/new", BASE.replace("https", "http")]:
        assert not p.draft(address, "another").key
        assert p.draft(address, "another").models == ("another",)
    assert p.reset().model == "default-model"
    assert not p.CONFIG.exists()


def test_pins_provider_and_model_without_saving_the_key(monkeypatch, tmp_path):
    p.save(p.draft(BASE, "first", SECRET))
    opts = Options("paper.tex", engine="api", compile=False)
    opts.check()
    first = get_engine("api")
    assert opts.api_model == "first" and opts.api_id
    assert SECRET not in repr(opts)
    p.save(p.draft(BASE, "second", "test-rotated-key"))
    opts.check()
    assert opts.api_model == "first" and first.provider.key == SECRET
    assert get_engine("api").provider.model == "second"
    requests = []

    def post(url, **kw):
        assert url == BASE + "/chat/completions"
        assert kw["headers"]["Authorization"] == "Bearer test-rotated-key"
        assert not kw["follow_redirects"]
        requests.append(kw["json"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "这是一篇论文。"}}]})

    monkeypatch.setattr(httpx, "post", post)
    src = tmp_path / "paper.tex"
    src.write_text(r"\documentclass{article}\begin{document}This is a paper.\end{document}")
    out = tmp_path / "output"
    run(src, tmp_path / "jobs", out, opts)
    assert requests and {q["model"] for q in requests} == {"first"}
    assert "这是一篇论文" in (out / "paper.md").read_text()
    for path in [*out.glob("*"), tmp_path / "jobs/checkpoint.json"]:
        assert b"test-rotated-key" not in path.read_bytes()
    p.save(p.draft("https://other.example", "second"))
    with pytest.raises(PaperError, match="地址已更改"):
        opts.check()
    opts.changes = [{"index": 0}]
    opts.check()


def test_model_discovery_handles_incomplete_payload(monkeypatch):
    candidate = p.draft(BASE, key=SECRET, require_model=False)

    def get(url, **kw):
        assert url == BASE + "/models"
        assert kw["headers"]["Authorization"] == "Bearer " + SECRET
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "Beta"},
                    {},
                    {"name": "abc"},
                    False,
                    {"id": "Beta"},
                    {"id": SECRET},
                    "  ",
                ]
            },
        )

    monkeypatch.setattr(httpx, "get", get)
    assert p.list_models(candidate) == ("abc", "Beta")
    assert not p.CONFIG.exists()
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(404, text=SECRET))
    with pytest.raises(PaperError, match="手动") as err:
        p.list_models(candidate)
    assert SECRET not in str(err.value)


@pytest.mark.parametrize(
    "payload",
    [{}, None, "unexpected", {"choices": [{}]}, {"choices": [{"message": {"content": SECRET}}]}],
)
def test_no_credential_echo_on_bad_results(monkeypatch, payload):
    provider = p.draft(BASE, "chosen", SECRET)
    monkeypatch.setattr(
        httpx, "post", lambda *a, **kw: httpx.Response(200, text=json.dumps(payload))
    )
    with pytest.raises(PaperError) as err:
        p.chat(provider, [])
    assert SECRET not in str(err.value)


def test_corrupt_config_preserves_local_mode():
    p.CONFIG.parent.mkdir()
    p.CONFIG.write_text("{" + SECRET)
    assert p.current().source == "invalid"
    assert not engines()["api"]
    opts = Options("item.tex", engine="none", api_model="ignore-me")
    opts.check()
    assert opts.api_model == ""
    p.reset()
    assert p.current().source == "none"
