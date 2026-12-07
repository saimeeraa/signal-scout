#!/usr/bin/env python3
"""Local, permission-based public business email finder.

This server intentionally stays small and dependency-free. It only checks a
domain's public home page and a short list of common contact/about pages. It
does not guess addresses, bypass access controls, or crawl beyond the same
host.
"""

from __future__ import annotations

import csv
import io
import json
import re
import threading
import time
import uuid
from html.parser import HTMLParser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urljoin, urlparse
from urllib.request import Request, build_opener
from urllib.robotparser import RobotFileParser


APP_DIR = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = 8765
MAX_DOMAINS = 100
MAX_PAGES_PER_DOMAIN = 8
MAX_BYTES = 1_500_000
REQUEST_TIMEOUT = 12
REQUEST_GAP_SECONDS = 0.35
USER_AGENT = "AuthorizedPublicEmailFinder/1.0 (local dashboard)"

EMAIL_RE = re.compile(r"(?i)\b[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+\b")
DOMAIN_RE = re.compile(r"(?i)^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
EMAIL_NOISE = {"example@example.com", "email@example.com", "name@example.com", "test@example.com"}
PAGE_HINTS = ("contact", "about", "team", "support", "impressum", "sales", "legal")
COMMON_PATHS = ("/contact", "/contact-us", "/about", "/about-us", "/team", "/support", "/impressum")
JOBS: dict[str, dict[str, object]] = {}
JOBS_LOCK = threading.Lock()
CANCEL_EVENTS: dict[str, threading.Event] = {}


def normalize_domain(value: str) -> str | None:
    value = value.strip().strip("<>[](){}\"'")
    value = re.sub(r"^https?://", "", value, flags=re.I)
    value = value.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    value = value.strip().rstrip(".").lower()
    if value.startswith("www."):
        value = value[4:]
    return value if DOMAIN_RE.fullmatch(value) else None


def parse_domains(raw: str) -> tuple[list[str], list[str]]:
    domains: list[str] = []
    invalid: list[str] = []
    seen: set[str] = set()
    for item in re.split(r"[\s,;]+", raw):
        if not item:
            continue
        domain = normalize_domain(item)
        if domain and domain not in seen:
            seen.add(domain)
            domains.append(domain)
        elif not domain:
            invalid.append(item)
    return domains[:MAX_DOMAINS], invalid[:MAX_DOMAINS]


def canonical_host(value: str) -> str:
    host = (urlparse(value).hostname or value).lower().rstrip(".")
    return host.removeprefix("www.")


def same_host(url: str, domain: str) -> bool:
    return canonical_host(url) == canonical_host(domain)


def clean_email(value: str) -> str:
    return unquote(value).strip().strip(".,;:!?)]}>\"'").lower()


class PublicPageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.emails: set[str] = set()
        self.links: set[str] = set()
        self._ignored_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag.lower() in {"script", "style", "noscript", "template", "svg"}:
            self._ignored_depth += 1
        href = attr_map.get("href")
        if href:
            if href.lower().startswith("mailto:"):
                address = clean_email(href[7:].split("?", 1)[0])
                if EMAIL_RE.fullmatch(address):
                    self.emails.add(address)
            elif href.lower().startswith(("http://", "https://", "/")):
                self.links.add(href)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript", "template", "svg"} and self._ignored_depth:
            self._ignored_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._ignored_depth:
            return
        for match in EMAIL_RE.findall(data):
            self.emails.add(clean_email(match))


class DomainScanner:
    def __init__(self, domain: str, max_pages: int = MAX_PAGES_PER_DOMAIN, progress=None, cancel_event: threading.Event | None = None) -> None:
        self.domain = domain
        self.max_pages = max(1, min(max_pages, MAX_PAGES_PER_DOMAIN))
        self.opener = build_opener()
        self.robots: RobotFileParser | None = None
        self.last_request = 0.0
        self.last_error = ""
        self.progress = progress
        self.cancel_event = cancel_event

    def can_fetch(self, url: str) -> bool:
        if self.robots is None:
            robots_url = f"https://{self.domain}/robots.txt"
            parser = RobotFileParser()
            parser.set_url(robots_url)
            try:
                parser.read()
                self.robots = parser
            except Exception:
                # A missing/unreachable robots.txt is not treated as a denial;
                # requests remain bounded and same-host only.
                self.robots = RobotFileParser()
                self.robots.parse([])
        return self.robots.can_fetch(USER_AGENT, url)

    def fetch(self, url: str) -> tuple[str, str] | None:
        self.last_error = ""
        if self.cancel_event and self.cancel_event.is_set():
            self.last_error = "cancelled"
            return None
        if self.progress:
            self.progress({"status": "page", "domain": self.domain, "message": f"Checking {urlparse(url).path or '/'}"})
        if not self.can_fetch(url):
            self.last_error = "blocked by robots.txt"
            return None
        elapsed = time.monotonic() - self.last_request
        if elapsed < REQUEST_GAP_SECONDS:
            time.sleep(REQUEST_GAP_SECONDS - elapsed)
        request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})
        self.last_request = time.monotonic()
        try:
            with self.opener.open(request, timeout=REQUEST_TIMEOUT) as response:
                final_url = response.geturl()
                if not same_host(final_url, self.domain):
                    self.last_error = f"redirected to a different host ({canonical_host(final_url)})"
                    return None
                content_type = response.headers.get_content_type()
                if content_type not in {"text/html", "application/xhtml+xml"}:
                    self.last_error = f"response was {content_type}, not HTML"
                    return None
                charset = response.headers.get_content_charset() or "utf-8"
                body = response.read(MAX_BYTES)
                return final_url, body.decode(charset, errors="replace")
        except HTTPError as exc:
            self.last_error = f"HTTP {exc.code} {exc.reason}"
            return None
        except URLError as exc:
            self.last_error = f"network error: {exc.reason}"
            return None
        except (TimeoutError, ValueError, UnicodeError) as exc:
            self.last_error = f"{type(exc).__name__}: {exc or 'request failed'}"
            return None

    def scan(self) -> tuple[list[dict[str, str]], list[str]]:
        results: dict[tuple[str, str], dict[str, object]] = {}
        errors: list[str] = []
        base_candidates = [
            f"https://{self.domain}",
            f"https://www.{self.domain}",
            f"http://{self.domain}",
            f"http://www.{self.domain}",
        ]
        first_page: tuple[str, str] | None = None
        attempt_errors: list[str] = []
        for candidate in base_candidates:
            first_page = self.fetch(candidate)
            if first_page:
                break
            attempt_errors.append(f"{candidate}: {self.last_error or 'request failed'}")
        if not first_page:
            return [], ["Could not fetch a public HTML page. " + " | ".join(attempt_errors)]

        queue: list[str] = [first_page[0]]
        page_url, html = first_page
        parser = PublicPageParser()
        parser.feed(html)
        queue.extend(urljoin(page_url, path) for path in COMMON_PATHS)
        queue.extend(urljoin(page_url, link) for link in parser.links if any(hint in link.lower() for hint in PAGE_HINTS))

        checked: set[str] = set()
        while queue and len(checked) < self.max_pages:
            if self.cancel_event and self.cancel_event.is_set():
                errors.append("Scan stopped by user")
                break
            url = queue.pop(0)
            parsed = urlparse(url)
            normalized = f"{parsed.scheme}://{parsed.netloc}{parsed.path or '/'}"
            if normalized in checked or not same_host(normalized, self.domain):
                continue
            checked.add(normalized)
            page = (page_url, html) if normalized == f"{urlparse(page_url).scheme}://{urlparse(page_url).netloc}{urlparse(page_url).path or '/'}" else self.fetch(normalized)
            if not page:
                continue
            source_url, source_html = page
            page_parser = PublicPageParser()
            try:
                page_parser.feed(source_html)
            except Exception:
                continue
            for email in page_parser.emails:
                if email in EMAIL_NOISE or email.endswith((".png", ".jpg", ".jpeg", ".webp")):
                    continue
                key = (self.domain, email)
                if key not in results:
                    results[key] = {"domain": self.domain, "email": email, "source_url": source_url, "kind": "public page", "_sources": {source_url}}
                else:
                    results[key]["_sources"].add(source_url)
        if not results:
            errors.append("No publicly listed email addresses found on checked pages")
        rows: list[dict[str, str]] = []
        for row in results.values():
            sources = row.pop("_sources")
            row["kind"] = "public page" if len(sources) == 1 else f"{len(sources)} public pages"
            rows.append({key: str(value) for key, value in row.items()})
        return rows, errors


def scan_domains(raw_domains: str, max_pages: int, progress=None, cancel_event: threading.Event | None = None) -> dict:
    domains, invalid = parse_domains(raw_domains)
    rows: list[dict[str, str]] = []
    errors: list[dict[str, object]] = [{"domain": item, "message": "Invalid domain format"} for item in invalid]
    if progress:
        progress({"status": "started", "message": f"Queued {len(domains)} valid domain(s)"})
        for item in invalid:
            progress({"status": "error", "domain": item, "message": "Invalid domain format"})
    for domain in domains:
        if cancel_event and cancel_event.is_set():
            if progress:
                progress({"status": "cancelled", "message": "Scan stopped by user"})
            break
        if progress:
            progress({"status": "scanning", "domain": domain, "message": f"Scanning {domain}…"})
        try:
            found, messages = DomainScanner(domain, max_pages=max_pages, progress=progress, cancel_event=cancel_event).scan()
            rows.extend(found)
            for message in messages:
                errors.append({"domain": domain, "message": message})
            if progress:
                if found:
                    progress({"status": "found", "domain": domain, "message": f"Found {len(found)} unique email(s)"})
                elif messages:
                    progress({"status": "error", "domain": domain, "message": messages[0]})
                else:
                    progress({"status": "empty", "domain": domain, "message": "No public email found"})
        except Exception as exc:  # keep one problematic domain from stopping a batch
            message = f"Scan failed: {type(exc).__name__}"
            errors.append({"domain": domain, "message": message})
            if progress:
                progress({"status": "error", "domain": domain, "message": message})
    rows.sort(key=lambda row: (row["domain"], row["email"], row["source_url"]))
    return {"results": rows, "errors": errors, "scanned_domains": domains, "invalid_domains": invalid}


def update_job(job_id: str, event: dict[str, object] | None = None, **changes: object) -> None:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        if event:
            job.setdefault("logs", []).append({"time": time.strftime("%H:%M:%S"), **event})
        job.update(changes)


def run_scan_job(job_id: str, raw_domains: str, max_pages: int) -> None:
    update_job(job_id, status="running")
    try:
        cancel_event = CANCEL_EVENTS[job_id]
        result = scan_domains(raw_domains, max_pages, progress=lambda event: update_job(job_id, event=event), cancel_event=cancel_event)
        update_job(job_id, status="cancelled" if cancel_event.is_set() else "done", result=result)
    except Exception as exc:
        message = f"Scan failed: {type(exc).__name__}: {exc}"
        update_job(job_id, event={"status": "error", "message": message}, status="failed", result={"results": [], "errors": [{"domain": "batch", "message": message}]})


def start_scan_job(raw_domains: str, max_pages: int) -> str:
    job_id = uuid.uuid4().hex
    with JOBS_LOCK:
        JOBS[job_id] = {"status": "queued", "logs": [], "result": None}
        CANCEL_EVENTS[job_id] = threading.Event()
    threading.Thread(target=run_scan_job, args=(job_id, raw_domains, max_pages), daemon=True).start()
    return job_id


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "EmailFinderLocal/1.0"

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    def send_json(self, payload: dict, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.path == "/api/health":
            self.send_json({"ok": True})
            return
        parsed_request = urlparse(self.path)
        requested = parsed_request.path
        if requested == "/api/scan/status":
            job_id = parse_qs(parsed_request.query).get("job_id", [""])[0]
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                snapshot = dict(job) if job else None
                if snapshot is not None:
                    snapshot["logs"] = list(job.get("logs", []))
            if snapshot is None:
                self.send_json({"error": "Scan job not found."}, HTTPStatus.NOT_FOUND)
            else:
                self.send_json({"job_id": job_id, **snapshot})
            return
        if requested in {"/", "/index.html"}:
            body = (APP_DIR / "index.html").read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if requested in {"/app.js", "/styles.css"}:
            file_path = APP_DIR / requested.lstrip("/")
            content_type = "text/javascript; charset=utf-8" if requested.endswith(".js") else "text/css; charset=utf-8"
            body = file_path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if self.path not in {"/api/scan", "/api/scan/start", "/api/scan/cancel"}:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            if self.path == "/api/scan/cancel":
                job_id = str(payload.get("job_id", ""))
                event = CANCEL_EVENTS.get(job_id)
                if not event:
                    self.send_json({"error": "Scan job not found."}, HTTPStatus.NOT_FOUND)
                    return
                event.set()
                update_job(job_id, event={"status": "cancelled", "message": "Stop requested…"})
                self.send_json({"job_id": job_id, "status": "cancelling"})
                return
            raw_domains = str(payload.get("domains", ""))
            max_pages = int(payload.get("max_pages", MAX_PAGES_PER_DOMAIN))
            if not raw_domains.strip():
                self.send_json({"error": "Paste at least one domain."}, HTTPStatus.BAD_REQUEST)
                return
            if self.path == "/api/scan/start":
                self.send_json({"job_id": start_scan_job(raw_domains, max_pages), "status": "queued"})
            else:
                self.send_json(scan_domains(raw_domains, max_pages))
        except (ValueError, json.JSONDecodeError):
            self.send_json({"error": "Invalid scan request."}, HTTPStatus.BAD_REQUEST)


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), RequestHandler)
    print(f"Email Finder Dashboard running at http://{HOST}:{PORT}")
    print("Stop with Ctrl+C. Scan only domains you own or are authorized to assess.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
