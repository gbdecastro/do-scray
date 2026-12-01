from __future__ import annotations

import datetime as dt
import hashlib
import logging
import unicodedata
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

from ..helpers import DEFAULT_TARGET_TERMS
from ..models import EditionResult


class DocumentParser(HTMLParser):
    """Collect PDF and Drive links with their visible anchor labels."""

    def __init__(self) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self.href: str | None = None
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            self.href = dict(attrs).get("href")
            self.parts = []

    def handle_data(self, data):
        if self.href is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self.href is not None:
            self.links.append((" ".join(" ".join(self.parts).split()), self.href))
            self.href = None
            self.parts = []


def normalize(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold())
    return " ".join("".join(c for c in value if not unicodedata.combining(c)).split())


class CismetroCrawler:
    def __init__(
        self, session, output_dir, state_store, notifier,
        base_url="https://www.cismetro.com.br/convocacao-de-candidatos-para-admissao/",
        target_terms=DEFAULT_TARGET_TERMS,
    ):
        self.session = session
        self.output_dir = Path(output_dir)
        self.state_store = state_store
        self.notifier = notifier
        self.base_url = base_url
        self.target_terms = tuple(target_terms)
        self.session.headers.update(
            {
                "Accept": (
                    "text/html,application/xhtml+xml,application/xml;q=0.9,"
                    "image/avif,image/webp,*/*;q=0.8"
                ),
                "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.7",
                "Cache-Control": "no-cache",
                "Pragma": "no-cache",
                "Upgrade-Insecure-Requests": "1",
                "Sec-Fetch-Dest": "document",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Site": "none",
                "Sec-Fetch-User": "?1",
            }
        )

    def discover(self) -> list[tuple[str, str]]:
        logging.info(
            "CISMETRO: abrindo página de convocações com Chromium headless"
        )
        html = self.fetch_rendered_html()
        logging.info("CISMETRO: página de convocações recebida")
        parser = DocumentParser()
        parser.feed(html)
        found = {}
        for label, href in parser.links:
            url = urljoin(self.base_url, href)
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https"):
                continue
            if parsed.path.lower().endswith(".pdf") or "drive.google.com/file/d/" in url:
                found[url] = label or Path(parsed.path).name
        return list(found.items())

    def fetch_rendered_html(self) -> str:
        """Render the public page in a real browser without bypassing challenges."""
        try:
            from playwright.sync_api import Error as PlaywrightError
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except ImportError as exc:  # pragma: no cover - deployment guard
            raise RuntimeError("Playwright não está instalado para acessar o CISMETRO") from exc

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    headless=True,
                    args=["--disable-dev-shm-usage", "--no-sandbox"],
                )
                try:
                    page = browser.new_page(
                        locale="pt-BR",
                    )
                    origin = f"{urlparse(self.base_url).scheme}://{urlparse(self.base_url).netloc}/"
                    logging.info("CISMETRO: iniciando sessão pela página principal")
                    home_response = page.goto(
                        origin,
                        wait_until="domcontentloaded",
                        timeout=30_000,
                    )
                    if home_response is None or home_response.status >= 400:
                        status = home_response.status if home_response is not None else "sem resposta"
                        raise RuntimeError(
                            f"CISMETRO retornou HTTP {status} na página principal"
                        )
                    logging.info("CISMETRO: sessão iniciada; abrindo convocações")
                    response = page.goto(
                        self.base_url,
                        wait_until="domcontentloaded",
                        timeout=30_000,
                    )
                    if response is None:
                        raise RuntimeError("CISMETRO não retornou resposta no navegador")
                    if response.status >= 400:
                        raise RuntimeError(
                            f"CISMETRO retornou HTTP {response.status} no navegador"
                        )
                    page.wait_for_timeout(2_000)
                    return page.content()
                finally:
                    browser.close()
        except PlaywrightTimeoutError as exc:
            raise RuntimeError("Timeout de 30s ao abrir o CISMETRO no navegador") from exc
        except PlaywrightError as exc:
            raise RuntimeError(f"Falha do navegador ao abrir o CISMETRO: {exc}") from exc

    def run(self, force=False):
        state = self.state_store.load()
        summary = {"processed": 0, "skipped": 0, "match": 0, "no_match": 0, "errors": 0}
        documents = self.discover()
        logging.info("CISMETRO: %d documentos encontrados", len(documents))
        if not documents:
            raise RuntimeError("Nenhum PDF encontrado na pagina CISMETRO; verificar HTML e links")
        for url, title in documents:
            key = hashlib.sha256(url.encode()).hexdigest()[:20]
            if not force and key in state:
                summary["skipped"] += 1
                continue
            result = self.classify_document(key, url, title)
            summary["processed"] += 1
            summary[result.status] += 1
            state[key] = {
                "number": result.number, "url": url, "title": title,
                "status": result.status, "source_name": result.source_name,
                "matched_terms": result.matched_terms,
                "checked_at": result.checked_at,
                "saved_pdf": str(result.saved_pdf) if result.saved_pdf else None,
            }
            self.state_store.save(state)
            if result.status == "match":
                self.notifier.notify(result)
        return summary

    def classify_document(self, key: str, url: str, title: str) -> EditionResult:
        """Classify only link metadata; CISMETRO files are never downloaded."""
        searchable = normalize(f"{title} {url}")
        terms = [term for term in self.target_terms if normalize(term) in searchable]
        status = "match" if terms else "no_match"
        logging.info(
            "CISMETRO: documento classificado como %s sem download: %s",
            status,
            title or url,
        )
        return EditionResult(
            number=title or key,
            date="",
            url=url,
            source_name="CISMETRO Convocacoes",
            status=status,
            matched_terms=terms,
            saved_pdf=None,
            checked_at=dt.datetime.now().isoformat(timespec="seconds"),
        )
