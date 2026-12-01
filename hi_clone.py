#!/usr/bin/env python3
"""
hianime_mirror.py — render-capable site mirror.
Renders each page in Chromium, captures every network response,
saves bytes locally, rewrites references to relative paths,
and writes the final rendered HTML per page.

Usage:
    python hianime_mirror.py https://hianime.ba -o clone_2 --max-pages 50
"""

import argparse
import asyncio
import hashlib
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlparse, urljoin, unquote

from playwright.async_api import async_playwright

# ---------- helpers ----------

def safe_name(url: str) -> str:
    """Map a URL to a deterministic local path under the output dir."""
    p = urlparse(url)
    path = unquote(p.path) or "/"
    if path.endswith("/"):
        path += "index.html"
    # strip leading slash
    path = path.lstrip("/")
    # if no extension and looks like a page, add .html
    if "." not in os.path.basename(path):
        path += ".html"
    # query string -> short hash suffix so distinct URLs don't collide
    if p.query:
        h = hashlib.sha1(p.query.encode()).hexdigest()[:8]
        base, ext = os.path.splitext(path)
        path = f"{base}__{h}{ext}"
    return path

def is_same_origin(base: str, url: str) -> bool:
    a, b = urlparse(base), urlparse(url)
    return (a.scheme, a.netloc) == (b.scheme, b.netloc)

# ---------- core crawler ----------

class Mirror:
    def __init__(self, root_url: str, out_dir: Path, max_pages: int):
        self.root = root_url
        self.out = out_dir
        self.max_pages = max_pages
        self.visited = set()
        self.queue = [root_url]
        self.saved = {}          # url -> local relative path
        self.browser = None
        self.context = None

    async def start(self):
        self.out.mkdir(parents=True, exist_ok=True)
        pw = await async_playwright().start()
        # launch with a real-ish UA; adjust if Cloudflare complains
        self.browser = await pw.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        self.context = await self.browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1440, "height": 900},
            locale="en-US",
        )
        # light stealth: remove webdriver flag
        await self.context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )

    async def stop(self):
        if self.context:
            await self.context.close()
        if self.browser:
            await self.browser.close()

    async def save_response(self, response):
        """Persist a single network response's body to disk."""
        url = response.url
        if not is_same_origin(self.root, url):
            return  # skip third-party CDNs for now
        try:
            body = await response.body()
        except Exception:
            return
        if not body:
            return
        rel = safe_name(url)
        dest = self.out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            dest.write_bytes(body)
        self.saved[url] = rel

    async def mirror_page(self, url: str):
        page = await self.context.new_page()

        async def on_response(resp):
            await self.save_response(resp)

        page.on("response", lambda r: asyncio.create_task(on_response(r)))

        try:
            await page.goto(url, wait_until="networkidle", timeout=60000)
            # scroll to trigger lazy assets
            await page.evaluate(
                """async () => {
                    await new Promise(res => {
                        let y = 0;
                        const step = () => {
                            window.scrollBy(0, 600);
                            y += 600;
                            if (y < document.body.scrollHeight) setTimeout(step, 120);
                            else res();
                        };
                        step();
                    });
                }"""
            )
            await page.wait_for_timeout(1500)
            html = await page.content()
            # rewrite absolute URLs -> local relative paths where we saved them
            html = self.rewrite_html(html, url)
            rel = safe_name(url)
            dest = self.out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(html, encoding="utf-8")
            self.saved[url] = rel
            # enqueue same-origin links
            for href in await page.eval_on_selector_all("a[href]", "els => els.map(e => e.href)"):
                if is_same_origin(self.root, href) and href not in self.visited and len(self.queue) < self.max_pages:
                    self.queue.append(href)
        except Exception as e:
            print(f"[!] failed {url}: {e}", file=sys.stderr)
        finally:
            await page.close()

    def rewrite_html(self, html: str, page_url: str) -> str:
        # rewrite src/href attributes pointing at saved assets to relative paths
        def repl(m):
            attr, quote, val = m.group(1), m.group(2), m.group(3)
            absolute = urljoin(page_url, val)
            if absolute in self.saved:
                local = os.path.relpath(self.saved[absolute], os.path.dirname(safe_name(page_url)) or ".")
                return f'{attr}={quote}{local}{quote}'
            return m.group(0)
        return re.sub(r'(src|href)=(["\'])([^"\']+)\2', repl, html)

    async def run(self):
        await self.start()
        try:
            while self.queue and len(self.visited) < self.max_pages:
                url = self.queue.pop(0)
                if url in self.visited:
                    continue
                self.visited.add(url)
                print(f"[+] {len(self.visited):>3}/{self.max_pages}  {url}")
                await self.mirror_page(url)
        finally:
            await self.stop()

# ---------- entry ----------

def main():
    ap = argparse.ArgumentParser(description="Render-capable site mirror.")
    ap.add_argument("url", help="root URL to mirror")
    ap.add_argument("-o", "--out", default="clone", help="output directory")
    ap.add_argument("--max-pages", type=int, default=50, help="page cap")
    args = ap.parse_args()

    asyncio.run(Mirror(args.url, Path(args.out), args.max_pages).run())
    print(f"[done] saved to {args.out}")

if __name__ == "__main__":
    main()