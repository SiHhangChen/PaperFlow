"""Loopback API contract. Uses only a test job directory."""

import os
import time
from threading import Event

import pytest
from fastapi.testclient import TestClient

from paperflow import server

pytestmark = pytest.mark.skipif(
    os.getenv("PAPERFLOW_INTEGRATION") != "1", reason="requires local ASGI and job workers"
)
URL = "http://127.0.0.1:8765"
HEAD = {"X-PaperFlow": "1", "Origin": URL}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "JOBS", tmp_path / "jobs")
    with TestClient(server.app, base_url=URL) as ctx:
        yield ctx


def wait_job(client, uid):
    until = time.monotonic() + 90
    while time.monotonic() < until:
        data = client.get(f"/api/jobs/{uid}").json()
        if data["state"] not in server.ACTIVE:
            return data
        time.sleep(0.1)
    raise AssertionError("Job not completed")


def test_request_boundaries(client, monkeypatch):
    assert client.get("/").status_code == 200
    assert client.get("/api/jobs", headers={"Host": "foreign.example"}).status_code == 403
    assert client.post("/api/jobs").status_code == 403
    assert (
        client.post("/api/jobs", headers={**HEAD, "Origin": "https://example.org"}).status_code
        == 403
    )
    assert client.post("/api/jobs", headers={**HEAD, "Origin": "http://[bad"}).status_code == 403
    assert (
        client.post(
            "/api/jobs", headers=HEAD, data={"arxiv": "https://invalid.example/abs/1234.5678"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/jobs", headers=HEAD, data={"mode": "formula", "example": "bad"}
        ).status_code
        == 400
    )
    assert (
        client.post("/api/jobs", headers=HEAD, files={"file": ("empty.tex", b"")}).status_code
        == 400
    )
    assert client.get("/api/jobs/unknown").status_code == 404
    assert client.get("/api/jobs").json() == []
    monkeypatch.setenv("PAPERFLOW_API_KEY", "not-shared-with-the-client")
    info = client.get("/api/info")
    assert "not-shared-with-the-client" not in info.text
    assert info.headers["cache-control"] == "private, no-store"


def test_formula_revision_and_permissions(client):
    r = client.post("/api/jobs", headers=HEAD, data={"example": "formula", "mode": "formula"})
    assert r.status_code == 202
    uid = r.json()["id"]
    path = f"/api/jobs/{uid}"
    current = wait_job(client, uid)
    assert current["state"] == "done", current
    assert current["revision"] == 1
    assert client.get(path + "/files/options.json").status_code == 404
    assert client.get(path + "/assets/source.tex").status_code == 404
    content = client.get(path + "/files/translated.pdf")
    assert content.headers["content-disposition"].startswith("attachment")
    assert content.content.startswith(b"%PDF-")

    def change(revision, text):
        return client.patch(
            path, headers=HEAD, json={"revision": revision, "changes": [{"index": 0, "text": text}]}
        )

    assert change(0, "x").status_code == 409
    assert change(1, r"\input{another}").status_code == 400
    assert change(1, r"\sqrt{n}").status_code == 202
    assert wait_job(client, uid)["revision"] == 2
    assert change(1, "x").status_code == 409
    assert client.get(path + "/files/document.json").json()["blocks"][0]["target"] == r"\sqrt{n}"
    assert client.delete(path, headers=HEAD).status_code == 200
    assert client.get(path).status_code == 404
    assert client.get("/api/jobs").json() == []


def test_queued_stop_and_restart(client, monkeypatch):
    started, release = Event(), Event()

    def pause(src, work, out, opts, progress):
        started.set()
        release.wait(timeout=10)
        progress(2, "检查")
        return {"files": [], "mode": "pdf"}

    monkeypatch.setattr(server, "run", pause)
    r = client.post(
        "/api/jobs", headers=HEAD, data={"example": "pdf", "mode": "pdf", "engine": "none"}
    )
    uid = r.json()["id"]
    path = f"/api/jobs/{uid}"
    try:
        assert started.wait(timeout=10)
        assert client.delete(path, headers=HEAD).status_code == 409
        assert client.post(path + "/retry", headers=HEAD).status_code == 409
        assert client.post(path + "/cancel", headers=HEAD).status_code == 200
    finally:
        release.set()
    assert wait_job(client, uid)["state"] == "cancelled"
    assert client.post(path + "/retry", headers=HEAD).status_code == 200
    assert wait_job(client, uid)["state"] == "done"


def test_api_settings_contract_and_no_key_echo(client, monkeypatch):
    import httpx

    from paperflow import providers

    route = "/api/settings/api"
    secret = "do-not-echo-service-secret"
    data = {"base": "https://example.org/v1/chat/completions", "model": "translator", "key": secret}
    assert client.put(route, json=data).status_code == 403
    assert client.get(route).json()["source"] == "none"
    for malformed in [
        {**data, "base": 3},
        {**data, "key": {"wrong": secret}},
        {**data, "base": "ftp://example.org"},
    ]:
        res = client.put(route, headers=HEAD, json=malformed)
        assert res.status_code == 400 and secret not in res.text

    def models(url, **kw):
        assert url == "https://example.org/v1/models"
        assert kw["headers"]["Authorization"] == "Bearer " + secret
        return httpx.Response(200, json={"data": [{"id": "translator"}, {"id": "model-two"}]})

    monkeypatch.setattr(httpx, "get", models)
    res = client.post(route + "/models", headers=HEAD, json={"base": data["base"], "key": secret})
    assert res.json()["models"] == ["model-two", "translator"]
    assert not providers.CONFIG.exists()
    data["models"] = res.json()["models"]
    response = client.put(route, headers=HEAD, json=data)
    assert response.status_code == 200 and secret not in response.text
    assert response.json()["has_key"] and response.json()["model"] == "translator"
    assert client.get(route).json() == response.json()
    assert secret not in client.get("/api/info").text
    assert client.get("/api/info").json()["engines"]["api"]
    calls = []

    def check(url, **kwargs):
        calls.append((url, kwargs))
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    monkeypatch.setattr(httpx, "post", check)
    assert client.post(
        route + "/test", headers=HEAD, json={"model": "model-two", "base": data["base"]}
    ).json() == {"ok": True}
    assert calls[0][1]["headers"]["Authorization"] == "Bearer " + secret
    assert calls[0][1]["json"]["messages"] == [{"role": "user", "content": "Reply only OK."}]
    assert client.post(
        route + "/test",
        headers=HEAD,
        json={"model": "model-two", "base": "https://elsewhere.invalid"},
    ).json() == {"ok": True}
    assert "Authorization" not in calls[1][1]["headers"]
    assert client.put(route, headers=HEAD, json={**data, "key": ""}).json()["has_key"] is False
    assert client.delete(route, headers=HEAD).json()["source"] == "none"
    assert not providers.CONFIG.exists()
    assert (
        client.post(
            "/api/jobs", headers=HEAD, data={"example": "latex", "engine": "api"}
        ).status_code
        == 400
    )


def test_api_retranslation_does_not_touch_the_previous_job(client, monkeypatch):
    route = "/api/settings/api"
    cfg = client.put(
        route,
        headers=HEAD,
        json={"base": "http://127.0.0.1:8989", "key": "local-test-secret", "model": "test-A"},
    ).json()
    results = []

    def fake_run(src, work, out, opts, progress):
        opts.check()
        results.append((src.read_bytes(), opts.engine, opts.api_model, opts.pages, opts.glossary))
        return {"mode": "pdf", "files": []}

    monkeypatch.setattr(server, "run", fake_run)
    data = {
        "engine": "none",
        "mode": "pdf",
        "example": "pdf",
        "pages": "1",
        "glossary": "paper = 论文",
    }
    first = client.post("/api/jobs", headers=HEAD, data=data).json()["id"]
    origin = wait_job(client, first)
    endpoint = f"/api/jobs/{first}/retranslate"
    assert (
        client.post(endpoint, headers=HEAD, data={"engine": "api", "api_id": "stale"}).status_code
        == 400
    )
    second = client.post(
        endpoint, headers=HEAD, data={"engine": "api", "api_model": "test-B", "api_id": cfg["id"]}
    ).json()
    assert second["api_model"] == "test-B" and second["id"] != first
    assert wait_job(client, second["id"])["state"] == "done"
    assert client.get(f"/api/jobs/{first}").json() == origin
    assert results[1][0] == results[0][0] and results[1][1:] == (
        "api",
        "test-B",
        "1",
        data["glossary"],
    )
    for file in server.JOBS.glob("*/*.json"):
        assert "local-test-secret" not in file.read_text()
