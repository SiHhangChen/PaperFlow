"""Run against a private temporary PaperFlow instance, never the user's job library."""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def instance(home: Path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = {**os.environ, "PAPERFLOW_HOME": str(home)}
    for name in ("BASE", "MODEL", "KEY"):
        env.pop("PAPERFLOW_API_" + name, None)
    server = subprocess.Popen(
        [sys.executable, "-m", "paperflow", "serve", "--port", str(port)], cwd=ROOT, env=env
    )
    try:
        for _ in range(90):
            try:
                if httpx.get(url + "/api/info", timeout=2, trust_env=False).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if server.poll() is not None:
                raise RuntimeError("Server exited")
            time.sleep(0.2)
        else:
            raise RuntimeError("Server failed to start")
        yield url
    finally:
        server.terminate()
        server.wait(timeout=60)


def run(url: str, home: Path, engine: str, screenshots: Path | None):
    issues = []
    with sync_playwright() as pw:
        chrome = (
            os.environ.get("CHROME_PATH")
            or shutil.which("google-chrome")
            or shutil.which("chromium")
        )
        browser = pw.chromium.launch(
            executable_path=chrome, headless=True, args=["--disable-dev-shm-usage", "--disable-gpu"]
        )
        page = browser.new_page(viewport={"width": 1440, "height": 926})
        page.set_default_timeout(14000)
        page.on("pageerror", lambda error: issues.append(str(error)))
        page.on(
            "response", lambda r: issues.append(f"{r.status} {r.url}") if r.status >= 400 else None
        )
        page.on(
            "console", lambda msg: issues.append(msg.text[:500]) if msg.type == "error" else None
        )
        loc = page.locator

        def picture(name, mobile=False):
            page.wait_for_timeout(300)
            assert page.evaluate("document.body.scrollWidth <= innerWidth+1")
            if loc("#workspace").is_visible():
                assert page.evaluate("document.body.scrollHeight <= innerHeight+1")
            if screenshots:
                page.screenshot(
                    path=screenshots / (name + ("-mobile" if mobile else "") + ".png"),
                    full_page=True,
                )

        def both(name):
            picture(name)
            page.set_viewport_size({"width": 390, "height": 844})
            picture(name, True)
            page.set_viewport_size({"width": 1440, "height": 926})

        def done():
            loc("#workspace .ws-header").wait_for(timeout=180000)
            info = page.request.get(url + "/api/jobs/" + page.url.split("/")[-1]).json()
            assert "translated.pdf" in info["files"], info
            print("checked", info["mode"], info["stats"], info["warnings"], flush=True)
            return info

        def submitted(button):
            with page.expect_response(lambda r: r.request.method == "PATCH") as response:
                button.click()
            assert response.value.status == 202, response.value.text()
            loc('#workspace[data-revision="2"] .ws-header').wait_for(timeout=70000)
            assert done()["revision"] == 2

        try:
            page.goto(url)
            loc("#engine").select_option(engine)
            both("home")
            loc("#system").click()
            loc("#dialog[open]").wait_for()
            loc("#dismiss").click()
            loc("#source-paste").click()
            snippet = r"\section{Introduction}We use $n$ samples."
            loc("#source-body").fill(snippet)
            picture("paste")
            loc("#dialog-actions [type=submit]").click()
            expect(loc("#file-name")).to_have_text("main.tex")
            loc("#selected").click()
            expect(loc("#source-body")).to_have_value(snippet)
            loc("#dismiss").click()
            loc("#clear-file").click()
            loc("#file").set_input_files(ROOT / "examples/measurements.zip")
            expect(loc("#file-name")).to_have_text("measurements.zip")
            loc("#start").click()
            source = done()
            expect(loc(".pdf-page.loaded")).to_have_count(2, timeout=30000)
            both("compare")
            data = page.request.get(
                url + "/api/jobs/" + source["id"] + "/files/document.json"
            ).json()
            position = data["metadata"]["locations"]["original"]["2"]
            rect = loc(".pdf-page.loaded").first.bounding_box()
            point = {
                "x": rect["width"] * (position[1] + position[3]) / 2,
                "y": rect["height"] * (position[2] + position[4]) / 2,
            }
            loc(".pdf-page.loaded").first.click(position=point)
            expect(loc(".bounding")).to_have_count(2)
            picture("linked")
            loc(".pair-toggle").click()
            loc(".pf-title .pf-text").first.click()
            expect(loc(".bounding")).to_have_count(1)
            both("source-flow")
            loc(".pair-toggle").click()
            loc("[data-tab=flow]").click()
            loc(".langs button").last.click()
            expect(loc(".pf-source").first).to_be_visible()
            assert loc(".pf-paper .katex").count() >= 10
            both("flow")
            loc("button.pf-cite").filter(has_text="(3)").first.click()
            expect(loc(".pf-formula.focused .pf-number")).to_have_text("(3)")
            loc("[data-panel=math]").click()
            assert loc(".formula-idx").count() == source["stats"]["formulas"]
            loc(".formula-idx").nth(1).click()
            loc(".pf-display").first.click()
            expect(loc("#dialog .latex-input")).to_have_attribute("readonly", "")
            picture("source-equation")
            loc("#dismiss").click()
            loc(".pf-title").hover()
            loc(".pf-title .pf-edit").click()
            loc("#dialog .correction textarea").fill("含噪测量值的平均")
            submitted(loc("#dialog-actions [type=submit]"))
            expect(loc(".pf-title")).to_contain_text("含噪测量值的平均")
            loc(".ws-end .primary").click()
            with page.expect_download() as paired:
                loc(".download-menu a[href*='bilingual.pdf']").click()
            comparison = home / "paired.pdf"
            paired.value.save_as(comparison)
            assert comparison.read_bytes().startswith(b"%PDF-")
            expect(loc(".download-menu")).to_have_count(0)
            loc(".ws-end .primary").click()
            with page.expect_download() as download:
                loc(".download-menu a[href*='reader.html']").click()
            offline = home / "reader.html"
            download.value.save_as(offline)
            exported = browser.new_page()
            exported.on("pageerror", lambda e: issues.append(str(e)))
            exported.goto(offline.as_uri())
            expect(exported.locator(".pf-title")).to_contain_text("含噪测量值的平均")
            assert exported.locator(".katex").count() >= 10
            exported.locator("button.pf-cite").filter(has_text="(3)").first.click()
            expect(exported.locator(".pf-number").filter(has_text="(3)")).to_be_in_viewport()
            exported.close()
            loc("[title=返回工作台]").click()
            loc("[data-mode=pdf]").click()
            expect(loc("#arxiv")).to_be_visible()
            both("pdf-home")
            loc("#file").set_input_files(ROOT / "examples/measurements.pdf")
            loc("#pages").fill("1")
            loc("#language").select_option("none")
            loc("#start").click()
            pdf = done()
            assert pdf["stats"]["formulas"] >= 4
            loc(".pdf-page.loaded").first.wait_for()
            loc(".pf-text").first.click()
            expect(loc(".bounding")).to_have_count(1)
            both("reflow")
            loc(".pf-display").first.click()
            loc("#dialog .latex-input").fill(r"x_i = \mu + \varepsilon_i")
            expect(loc("#dialog .katex")).to_have_count(1)
            picture("ocr-equation")
            submitted(loc("#dialog-actions [type=submit]"))
            expect(loc(".pf-edited .pf-display").first).to_have_attribute(
                "aria-label", r"查看公式 x_i = \mu + \varepsilon_i"
            )
            loc(".pair-toggle").click()
            expect(loc(".pdf-page.loaded")).to_have_count(3, timeout=24000)
            loc(".pair-toggle").click()
            leaf = loc(".pdf-page.loaded").first
            leaf.wait_for()
            loc(".crop-tool").click()
            rect = leaf.bounding_box()

            def mouse(x, y):
                page.mouse.move(
                    rect["x"] + x * rect["width"], rect["y"] + y * rect["height"], steps=5
                )

            mouse(0.184, 0.629)
            page.mouse.down()
            mouse(0.410, 0.664)
            page.mouse.up()
            expect(loc("#dialog .crop-preview")).to_be_visible()
            picture("crop")
            loc("#dialog-actions [type=submit]").click()
            page.wait_for_url(lambda s: str(s).split("/")[-1] != pdf["id"])
            loc(".paper-origin").wait_for(timeout=45000)
            captured = done()
            assert captured["parent"]["id"] == pdf["id"]
            assert "formula.png" in captured["files"]
            assert r"\rho" in loc(".solo .latex-input").input_value()
            both("captured")
            loc(".paper-origin").click()
            loc(".pdf-page.loaded").first.wait_for()
            loc("[title=返回工作台]").click()
            loc("[data-mode=formula]").click()
            loc("#sample").click()
            done()
            expect(loc(".solo .katex")).to_have_count(1)
            both("formula")
            loc(".solo .latex-input").fill(r"\sum_{i=1}^{n} x_i")
            submitted(loc(".solo .actions .primary"))
            expect(loc(".solo .latex-input")).to_have_value(r"\sum_{i=1}^{n} x_i")
            loc("[title=返回工作台]").click()
            page.goto(url + "/#library")
            expect(loc(".history-row")).to_have_count(4)
            both("library")
            loc("#filter").select_option("formula")
            loc("#search").fill("equation.png")
            expect(loc(".history-row")).to_have_count(1)
            loc(".history-row .remove").click()
            loc("#dialog-actions [type=submit]").click()
            expect(loc(".history-row")).to_have_count(0)
            page.goto(url + "/#home")
            loc("[data-mode=latex]").click()
            loc("#arxiv").fill("1706.03762")
            loc("#arxiv").fill("")
            loc("#options").click()
            loc("#dialog[open]").wait_for()
            picture("settings")
            loc("#dismiss").click()
            assert not issues, issues
            print(
                "PASS uploads, comparison, flow, corrections, offline reader, OCR, formula and library"
            )
        except Exception:
            print("Failed at", page.url, loc("body").inner_text()[:500], issues, file=sys.stderr)
            if screenshots:
                page.screenshot(path=screenshots / "failure.png")
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", default="local", choices=["local", "hy", "hy7"])
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="paperflow-test-") as tmp, instance(Path(tmp)) as site:
        run(site, Path(tmp), args.engine, args.screenshots)
