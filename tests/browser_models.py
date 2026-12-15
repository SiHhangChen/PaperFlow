"""Browser exercise for API configuration, model switching and rich reading. Loopback only."""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from browser_smoke import ROOT, instance
from playwright.sync_api import expect, sync_playwright

SECRET = "test-browser-secret"
TEX = r"""\documentclass{article}
\usepackage{booktabs,graphicx,amsmath}
\begin{document}
A small study.
\begin{table}[ht]
\centering
\resizebox{.7\linewidth}{!}{%
\begin{tabular}{lrr}
\toprule
Method & \multicolumn{2}{c}{Scores}\\
\cmidrule(lr){2-3}
Group & Test & Total\\
\midrule
\input{rows}
\end{tabular}}
\end{table}
\begin{figure}[ht]
\centering
\includegraphics[width=.42\linewidth]{sample.png}
\end{figure}
\end{document}"""


@contextmanager
def service():
    requests = []

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, payload):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

        def do_GET(self):
            assert self.path == "/v1/models"
            assert self.headers["Authorization"] == "Bearer " + SECRET
            self.respond({"data": [{"id": "model-first"}, {"id": "model-second"}]})

        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            assert self.headers["Authorization"] == "Bearer " + SECRET
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(data)
            prompt = data["messages"][-1]["content"]
            value = (
                "OK"
                if prompt == "Reply only OK."
                else "小型研究。"
                if data["model"] == "model-first"
                else "一项小型研究。"
            )
            self.respond({"choices": [{"message": {"content": value}}]})

    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}", requests
        finally:
            server.shutdown()
            worker.join()


def run(url, home, base, requests, screenshots):
    issues = []
    with sync_playwright() as pw:
        chrome = (
            os.getenv("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium")
        )
        browser = pw.chromium.launch(
            headless=True, executable_path=chrome, args=["--disable-dev-shm-usage", "--disable-gpu"]
        )
        page = browser.new_page(viewport={"width": 1400, "height": 910})
        page.set_default_timeout(12000)
        page.on("pageerror", lambda e: issues.append(str(e)))
        page.on("console", lambda m: issues.append(m.text[:200]) if m.type == "error" else None)
        loc = page.locator

        def picture(name):
            page.wait_for_timeout(180)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            if screenshots:
                page.screenshot(path=screenshots / (name + ".png"))

        def both(name):
            picture(name)
            page.set_viewport_size({"width": 390, "height": 844})
            picture(name + "-mobile")
            page.set_viewport_size({"width": 1400, "height": 910})

        def wait_job(expected):
            loc("#change-model").wait_for(timeout=95000)
            uid = page.url.split("/")[-1]
            job = page.request.get(url + "/api/jobs/" + uid).json()
            assert job.get("api_model") == expected, job
            assert "translated.pdf" in job["files"], job
            assert SECRET not in str(job)
            loc("[data-tab=flow]").click()
            expect(loc(".pf-grid")).to_have_count(1)
            expect(loc(".pf-grid .katex")).to_have_count(1)
            expect(loc(".pf-grid th[colspan='2']")).to_contain_text("Scores")
            assert loc(".pf-grid tbody td").last.inner_text() == "98"
            assert loc(".pf-figure .pf-picture").evaluate(
                "el=>el.offsetWidth/el.parentNode.offsetWidth<=.423"
            )
            return uid

        try:
            page.goto(url)
            loc("#api-settings").click()
            expect(loc("#api-key")).to_have_attribute("type", "password")
            both("api-empty")
            loc("#api-base").fill(base + "/v1/chat/completions")
            loc("#api-key").fill(SECRET)
            loc("#api-load").click()
            expect(loc("#api-choices")).to_be_visible()
            loc("#api-choices").select_option("model-second")
            expect(loc("#api-model")).to_have_value("model-second")
            loc("#api-test").click()
            expect(loc(".api-status")).to_contain_text("连接成功")
            assert len(requests) == 1 and requests[0]["model"] == "model-second"
            both("api-ready")
            loc("#api-save").click()
            expect(loc("#engine")).to_have_value("api")
            expect(loc("#external")).to_contain_text("model-second")
            assert SECRET not in page.request.get(url + "/api/info").text()
            page.reload()
            expect(loc("#engine option[value=api]")).to_have_count(1)
            assert not loc("#engine").input_value().startswith("api")
            loc("#language").select_option("zh")
            loc("#engine").select_option("api:1")
            expect(loc("#external")).to_contain_text("model-first")
            both("api-home")
            loc("#api-settings").click()
            expect(loc("#api-key")).to_have_value("")
            expect(loc("#api-base")).to_have_value(base + "/v1")
            loc("#dismiss").click()
            source = io.BytesIO()
            with zipfile.ZipFile(source, "w") as z:
                z.writestr("main.tex", TEX)
                z.writestr("rows.tex", r"Trial \& test & $a^2$ & \textbf{98}\\\bottomrule")
                z.write(ROOT / "examples/equation.png", "sample.png")
            loc("#file").set_input_files(
                {"name": "test.zip", "mimeType": "application/zip", "buffer": source.getvalue()}
            )
            loc("#start").click()
            first = wait_job("model-first")
            expect(loc(".pf-paragraph .pf-text")).to_have_text("小型研究。")
            both("api-flow")
            loc(".pf-figure img").click()
            expect(loc(".pf-lightbox img")).to_be_visible()
            loc("dialog.pf-lightbox [aria-label=放大]").click()
            expect(loc("dialog.pf-lightbox [aria-label=重置缩放]")).to_have_text("125%")
            page.keyboard.press("Escape")
            loc(".pf-table button").filter(has_text="放大表格").click()
            expect(loc(".pf-lightbox table")).to_be_visible()
            page.keyboard.press("Escape")
            loc("#change-model").click()
            loc("#new-engine").select_option("api")
            both("api-change")
            loc("#dialog-actions [type=submit]").click()
            page.wait_for_url(lambda s: str(s).split("/")[-1] != first)
            second = wait_job("model-second")
            assert second != first
            expect(loc(".pf-paragraph .pf-text")).to_have_text("一项小型研究。")
            assert [r["model"] for r in requests] == ["model-second", "model-first", "model-second"]
            assert all(r["messages"][-1]["content"] == "A small study." for r in requests[1:])
            assert (home / "jobs" / first / "out/translated.pdf").is_file()
            for f in (home / "jobs").rglob("*"):
                if f.is_file():
                    assert SECRET.encode() not in f.read_bytes()
            loc("#change-model").click()
            loc("#dialog .link").click()
            loc("#api-choices").select_option("")
            loc("#api-model").fill("manual")
            loc("#api-save").click()
            expect(loc("#new-engine")).to_have_value("api")
            expect(loc("#new-engine option:checked")).to_contain_text("manual")
            loc("#dismiss").click()
            loc("[title=返回工作台]").click()
            loc("#api-settings").click()
            loc(".api-remove").click()
            loc(".api-remove").click()
            expect(loc("#engine option[value=api]")).to_have_count(0)
            assert not (home / "api.json").exists()
            assert not issues, issues
            print(
                "PASS local API settings, secret isolation, discovery, connection, explicit model selection, refresh, retranslation, table and image rendering",
                flush=True,
            )
        except Exception:
            if screenshots:
                page.screenshot(path=screenshots / "api-failure.png")
            print("browser issues", issues, flush=True)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--screenshots", type=Path)
    options = parser.parse_args()
    if options.screenshots:
        options.screenshots.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory(prefix="paperflow-api-") as temp,
        instance(Path(temp)) as url,
        service() as (base, requests),
    ):
        run(url, Path(temp), base, requests, options.screenshots)
