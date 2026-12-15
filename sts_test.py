"""STS calculator reconnaissance (step 1).

Opens the calculator once per request, accepts the terms, and saves a
screenshot and the page HTML so we can see how the form is built.
Do not use for bulk or repeated runs. Never enter patient names/IDs.
"""
import os
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer

URL = "https://acsdriskcalcm.research.sts.org"
PORT = int(os.environ.get("PORT", "10000"))
ARGS = ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"]
HTML_PATH = "/tmp/page.html"
SHOT_PATH = "/tmp/page.png"

INDEX = (
    "<html><body style='font-family:sans-serif'>"
    "<h3>STS test</h3>"
    "<p><a href='/run'>1. Run test (takes ~30-60 s)</a></p>"
    "<p><a href='/shot'>2. Screenshot</a></p>"
    "<p><a href='/dom'>3. Page HTML (text)</a></p>"
    "</body></html>"
)


def block_heavy(route):
    if route.request.resource_type in ("image", "font", "media"):
        route.abort()
    else:
        route.continue_()


def recon():
    from playwright.sync_api import sync_playwright

    out = []
    with sync_playwright() as p:
        browser = p.chromium.launch(args=ARGS)
        page = browser.new_page(viewport={"width": 430, "height": 900})
        page.route("**/*", block_heavy)
        page.goto(URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        out.append("title: " + page.title())
        out.append("url: " + page.url)
        accept = page.get_by_text("Accept", exact=True)
        out.append("accept elements: %d" % accept.count())
        if accept.count():
            accept.first.click(timeout=10000)
            page.wait_for_timeout(5000)
        out.append("selects: %d" % page.locator("select").count())
        out.append("dropdown buttons: %d"
                   % page.locator("button.dropdown-toggle").count())
        out.append("inputs: %d" % page.locator("input").count())
        out.append("checkboxes: %d"
                   % page.locator("input[type=checkbox]").count())
        labels = page.locator("label").all_inner_texts()
        out.append("labels: " + " | ".join(t.strip() for t in labels[:80]))
        html = page.content()
        with open(HTML_PATH, "w", encoding="utf-8") as f:
            f.write(html)
        page.screenshot(path=SHOT_PATH, full_page=True)
        out.append("html bytes: %d" % len(html))
        browser.close()
    return "\n".join(out)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, ctype, body):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_HEAD(self):
        self._send(200, "text/html; charset=utf-8", INDEX)

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path == "/run":
                self._send(200, "text/plain; charset=utf-8", recon())
            elif path == "/dom" and os.path.exists(HTML_PATH):
                with open(HTML_PATH, "rb") as f:
                    self._send(200, "text/plain; charset=utf-8", f.read())
            elif path == "/shot" and os.path.exists(SHOT_PATH):
                with open(SHOT_PATH, "rb") as f:
                    self._send(200, "image/png", f.read())
            else:
                self._send(200, "text/html; charset=utf-8", INDEX)
        except Exception:
            self._send(500, "text/plain; charset=utf-8",
                       traceback.format_exc())


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
