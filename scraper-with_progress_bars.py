#!/usr/bin/env python3
"""
AutoScraper — Mixed file type web scraper
Supports static and JS-rendered sites.
Usage:
    python scraper-v2-with_progress_bars.py <url> [url2 url3 ...]
    python scraper-v2-with_progress_bars.py <url> --out ./downloads --dynamic
"""

import asyncio
import argparse
import hashlib
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlparse

# ── third-party (install via requirements.txt) ────────────────────────────────
try:
    import httpx
    from bs4 import BeautifulSoup
    from playwright.async_api import async_playwright, Browser
    from rich.console import Console
    from rich.progress import (
        Progress,
        SpinnerColumn,
        TextColumn,
        BarColumn,
        DownloadColumn,
        TransferSpeedColumn,
        TimeRemainingColumn,
    )
    from rich.table import Table
except ImportError as e:
    print(f"Missing dependency: {e}\nRun:  pip install -r requirements.txt")
    sys.exit(1)

console = Console()

# ── file types to hunt for ────────────────────────────────────────────────────
FILE_EXTENSIONS = {
    "documents": [".pdf", ".doc", ".docx", ".odt", ".rtf", ".txt"],
    "spreadsheets": [".xls", ".xlsx", ".ods", ".csv"],
    "images": [".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".tiff"],
    "archives": [".zip", ".tar", ".gz", ".rar", ".7z", ".bz2"],
    "other": [".ppt", ".pptx", ".json", ".xml", ".epub", ".mp4", ".mp3"],
}
ALL_EXTENSIONS = {ext for exts in FILE_EXTENSIONS.values() for ext in exts}


def is_downloadable_link(href: str) -> bool:
    """Return True if href points to a file we care about."""
    path = urlparse(href).path.lower()
    return any(path.endswith(ext) for ext in ALL_EXTENSIONS)


def sanitize_filename(url: str) -> str:
    """Turn a URL into a safe local filename."""
    path = urlparse(url).path
    name = Path(path).name or "index"
    # strip unsafe chars
    name = re.sub(r'[<>:"/\\|?*]', "_", name)
    return name or "file"


def get_destination_path(url: str, out_dir: Path, used_paths: set[Path]) -> Path:
    """
    Build a collision-free local path organized into a per-domain subfolder.
    If two different URLs resolve to the same filename on the same domain,
    append a short SHA-256 hash of the URL to keep both files.
    """
    parsed = urlparse(url)
    domain = re.sub(r'[<>:"/\\|?*]', "_", parsed.netloc or "unknown_host")
    domain_dir = out_dir / domain
    domain_dir.mkdir(parents=True, exist_ok=True)

    filename = sanitize_filename(url)
    candidate = domain_dir / filename

    if candidate in used_paths:
        url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:8]
        stem = candidate.stem
        suffix = candidate.suffix
        candidate = domain_dir / f"{stem}_{url_hash}{suffix}"

    used_paths.add(candidate)
    return candidate


async def fetch_html_static(url: str, client: httpx.AsyncClient) -> str | None:
    """Fetch page HTML using httpx (fast, no JS)."""
    try:
        resp = await client.get(url, follow_redirects=True, timeout=15)
        resp.raise_for_status()
        return resp.text
    except Exception as e:
        console.print(f"[yellow]Static fetch failed for {url}: {e}[/yellow]")
        return None


async def fetch_html_dynamic(url: str, browser: Browser) -> str | None:
    """Fetch page HTML using a shared Playwright browser instance (handles JS)."""
    page = None
    try:
        page = await browser.new_page()
        await page.goto(url, wait_until="networkidle", timeout=20000)
        return await page.content()
    except Exception as e:
        console.print(f"[yellow]Dynamic fetch failed for {url}: {e}[/yellow]")
        return None
    finally:
        if page is not None:
            await page.close()


def extract_links(html: str, base_url: str) -> set[str]:
    """Parse HTML and return all absolute file links found."""
    soup = BeautifulSoup(html, "html.parser")
    links = set()

    for tag in soup.find_all(["a", "link"], href=True):
        href = tag["href"].strip()
        absolute = urljoin(base_url, href)
        if is_downloadable_link(absolute):
            links.add(absolute)

    # also check <img src>, <source src>, etc.
    for tag in soup.find_all(["img", "source", "video", "audio"], src=True):
        src = tag["src"].strip()
        absolute = urljoin(base_url, src)
        if is_downloadable_link(absolute):
            links.add(absolute)

    return links


async def download_file(
    url: str,
    dest: Path,
    client: httpx.AsyncClient,
    progress: Progress,
    semaphore: asyncio.Semaphore,
) -> dict:
    """Download a single file with atomic .part temp file handling."""
    # avoid re-downloading completed files
    if dest.exists():
        return {"url": url, "file": str(dest), "status": "skipped (exists)", "size": dest.stat().st_size}

    part_dest = dest.with_suffix(dest.suffix + ".part")

    async with semaphore:
        task = progress.add_task(f"[cyan]{dest.name}", total=None)
        try:
            async with client.stream("GET", url, follow_redirects=True, timeout=30) as resp:
                resp.raise_for_status()
                total = int(resp.headers.get("content-length", 0)) or None
                progress.update(task, total=total)

                with open(part_dest, "wb") as f:
                    downloaded = 0
                    async for chunk in resp.aiter_bytes(chunk_size=8192):
                        f.write(chunk)
                        downloaded += len(chunk)
                        progress.update(task, completed=downloaded)

            part_dest.replace(dest)
            size = dest.stat().st_size
            progress.update(task, completed=size or 1, total=size or 1)
            return {"url": url, "file": str(dest), "status": "✅ downloaded", "size": size}

        except Exception as e:
            if part_dest.exists():
                part_dest.unlink(missing_ok=True)
            progress.remove_task(task)
            return {"url": url, "file": "", "status": f"❌ failed: {e}", "size": 0}


def print_summary(results: list[dict]) -> None:
    """Print a Rich table summarising all results."""
    table = Table(title="Download Summary", show_lines=True)
    table.add_column("Status", style="bold", width=18)
    table.add_column("File", style="cyan")
    table.add_column("Size", justify="right", style="magenta")

    for r in results:
        size_str = f"{r['size']:,} B" if r["size"] else "—"
        label = str(Path(r["file"]).parent.name + "/" + Path(r["file"]).name) if r["file"] else Path(urlparse(r["url"]).path).name
        table.add_row(r["status"], label, size_str)

    console.print(table)
    downloaded = sum(1 for r in results if "downloaded" in r["status"])
    console.print(
        f"\n[bold green]{downloaded}[/bold green] downloaded  "
        f"[yellow]{len(results) - downloaded}[/yellow] skipped/failed"
    )


async def scrape(urls: list[str], out_dir: Path, force_dynamic: bool, max_concurrent: int = 10) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    all_file_links: set[str] = set()

    async with httpx.AsyncClient(headers={"User-Agent": "AutoScraper/1.0"}) as client:
        playwright_ctx = None
        browser: Browser | None = None

        async def get_browser() -> Browser:
            nonlocal playwright_ctx, browser
            if browser is None:
                playwright_ctx = await async_playwright().start()
                browser = await playwright_ctx.chromium.launch(headless=True)
            return browser

        try:
            # ── Step 1: collect all file links from each URL ──────────────────
            for url in urls:
                console.rule(f"[bold blue]Scanning: {url}")

                html = None
                if not force_dynamic:
                    html = await fetch_html_static(url, client)

                # fall back (or go straight) to Playwright if needed
                if html is None:
                    console.print("[yellow]Trying Playwright (JS rendering)…[/yellow]")
                    shared_browser = await get_browser()
                    html = await fetch_html_dynamic(url, shared_browser)

                if html is None:
                    console.print(f"[red]Could not retrieve {url} — skipping.[/red]")
                    continue

                # also check if the URL itself is a direct file link
                if is_downloadable_link(url):
                    all_file_links.add(url)

                found = extract_links(html, url)
                console.print(f"[green]Found {len(found)} file link(s)[/green]")
                all_file_links.update(found)
        finally:
            if browser is not None:
                await browser.close()
            if playwright_ctx is not None:
                await playwright_ctx.stop()

        if not all_file_links:
            console.print("\n[bold red]No downloadable files found on any of the provided URLs.[/bold red]")
            return

        console.rule(f"[bold]Downloading {len(all_file_links)} file(s) → {out_dir}")

        # ── Step 2: download concurrently using a Semaphore ───────────────────
        semaphore = asyncio.Semaphore(max_concurrent)
        used_paths: set[Path] = set()
        link_destinations = [
            (url, get_destination_path(url, out_dir, used_paths))
            for url in sorted(all_file_links)
        ]

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description:<40}"),
            BarColumn(bar_width=30),
            DownloadColumn(),
            TransferSpeedColumn(),
            TimeRemainingColumn(),
            console=console,
        ) as progress:
            tasks = [
                download_file(url, dest, client, progress, semaphore)
                for url, dest in link_destinations
            ]
            results = await asyncio.gather(*tasks)

    print_summary(list(results))


def main():
    parser = argparse.ArgumentParser(
        description="AutoScraper — download files from any webpage",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("urls", nargs="+", help="One or more URLs to scrape")
    parser.add_argument("--out", default="./downloads", help="Output directory (default: ./downloads)")
    parser.add_argument("--dynamic", action="store_true", help="Force Playwright for all URLs (skip static attempt)")
    parser.add_argument(
        "--concurrency",
        type=int,
        default=10,
        help="Maximum number of concurrent downloads (default: 10)",
    )
    args = parser.parse_args()

    if args.concurrency < 1:
        parser.error("--concurrency must be at least 1")

    asyncio.run(scrape(
        urls=args.urls,
        out_dir=Path(args.out),
        force_dynamic=args.dynamic,
        max_concurrent=args.concurrency,
    ))


if __name__ == "__main__":
    main()
