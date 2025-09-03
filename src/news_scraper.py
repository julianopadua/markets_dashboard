# noticias_agricolas_scraper.py
# Autor: Juliano E. S. Pádua + ajustes estruturados
# Requisitos: requests, bs4, pandas, urllib3 (para Retry), python-dateutil (opcional)
# pip install requests beautifulsoup4 pandas python-dateutil

import os
import re
import csv
import time
import json
import math
import string
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, asdict
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup, Tag
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import pandas as pd
from dateutil import parser as dateparser

from utils import load_config

BASE_URL = "https://www.noticiasagricolas.com.br"

# --------------- Modelos (dataclasses) ---------------

@dataclass
class NewsListItem:
    title: str
    url: str
    date: str   # string como aparece na listagem (ex: '03/09/2025')
    time: str   # string como aparece na listagem (ex: '16:44')

@dataclass
class ArticleDetail:
    url: str
    title: Optional[str] = None
    lead: Optional[str] = None
    content: Optional[str] = None
    author: Optional[str] = None
    date_published_iso: Optional[str] = None
    date_modified_iso: Optional[str] = None
    tags: Optional[List[str]] = None

# --------------- Cliente HTTP com retries ---------------

class HTTPClient:
    def __init__(self, base_headers: Optional[Dict[str, str]] = None, timeout: int = 20):
        self.session = requests.Session()
        self.timeout = timeout

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/128.0 Safari/537.36"
        }
        if base_headers:
            headers.update(base_headers)
        self.session.headers.update(headers)

        retry = Retry(
            total=5,
            connect=5,
            read=5,
            backoff_factor=0.5,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=frozenset(["GET", "HEAD"])
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=20, pool_maxsize=20)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

    def get_soup(self, url: str) -> BeautifulSoup:
        r = self.session.get(url, timeout=self.timeout)
        r.raise_for_status()
        return BeautifulSoup(r.text, "html.parser")

# --------------- Parser específico do site ---------------

class NoticiasAgricolasParser:
    @staticmethod
    def parse_sections(soup: BeautifulSoup) -> Dict[str, str]:
        """
        Busca seções do menu 'NOTÍCIAS'. Retorna {nome: url}.
        """
        nav = soup.find('nav', id='main-nav')
        if not nav:
            return {}

        # Seleciona links começando com /noticias/ (evita âncoras, TV ao vivo, etc.)
        links = nav.select('li > a[href^="/noticias/"]')
        sections = {}
        seen = set()

        for a in links:
            name = (a.get_text() or "").strip()
            href = a.get("href", "").strip()
            if not name or not href or "#" in href:
                continue
            full = urljoin(BASE_URL, href)
            # Evita duplicados e entradas genéricas fora de /noticias/
            key = (name, full)
            if key in seen:
                continue
            seen.add(key)
            sections[name] = full

        return sections

    @staticmethod
    def _select_list_items(soup: BeautifulSoup) -> List[Tag]:
        """
        Na listagem de uma seção, as notícias recentes costumam estar como <li class='horizontal com-hora'>.
        Mantém flexível com um fallback.
        """
        items = soup.select('li.horizontal.com-hora')
        if not items:
            # Fallback genérico: cards com horário
            items = soup.select('li[class*="hora"], li.horizontal')
        return items

    @staticmethod
    def parse_section_list(soup: BeautifulSoup, max_news: int = 10) -> List[NewsListItem]:
        items = NoticiasAgricolasParser._select_list_items(soup)[:max_news]
        out: List[NewsListItem] = []

        for item in items:
            link_tag = item.find('a', href=True)
            if not link_tag:
                continue
            url = urljoin(BASE_URL, link_tag['href'])

            # título dentro de <h2> no card
            h2 = link_tag.find('h2')
            title = (h2.get_text() if h2 else link_tag.get_text()).strip()

            # hora
            time_tag = item.find('span', class_='hora')
            time_str = time_tag.get_text(strip=True) if time_tag else ""

            # data está geralmente em um <h3> (título de grupo) próximo
            date_tag = item.find_previous('h3')
            date_str = date_tag.get_text(strip=True) if date_tag else ""

            out.append(NewsListItem(title=title, url=url, date=date_str, time=time_str))

        return out

    @staticmethod
    def _extract_jsonld_article(soup: BeautifulSoup) -> Optional[dict]:
        for script in soup.find_all("script", {"type": "application/ld+json"}):
            try:
                data = json.loads(script.string or "")
                # Pode vir objeto único ou lista
                if isinstance(data, dict) and data.get("@type") in ("NewsArticle", "Article"):
                    return data
                if isinstance(data, list):
                    for it in data:
                        if isinstance(it, dict) and it.get("@type") in ("NewsArticle", "Article"):
                            return it
            except Exception:
                continue
        return None

    @staticmethod
    def _text_or_none(tag: Optional[Tag]) -> Optional[str]:
        if not tag:
            return None
        txt = tag.get_text(separator="\n", strip=True)
        return txt or None

    @staticmethod
    def parse_article(soup: BeautifulSoup, url: str) -> ArticleDetail:
        """
        Extrai título, lead, conteúdo, autor, datas.
        """
        # Título
        h1 = soup.select_one('h1.page-title')
        title = NoticiasAgricolasParser._text_or_none(h1)

        # Lead (chamada)
        lead_div = soup.select_one('div.lead')
        lead = NoticiasAgricolasParser._text_or_none(lead_div)

        # Conteúdo principal
        # Normalmente em <div class="materia"> com <p>...
        content_div = soup.select_one('div.materia')
        paragraphs = []
        if content_div:
            # Pega apenas p, h2, h3; evita blocos de anúncios/scripts
            for tag in content_div.find_all(['p', 'h2', 'h3'], recursive=True):
                t = tag.get_text(" ", strip=True)
                if t:
                    paragraphs.append(t)
        content = "\n\n".join(paragraphs) if paragraphs else None

        # Autor e datas (preferir JSON-LD)
        jsonld = NoticiasAgricolasParser._extract_jsonld_article(soup)
        author = None
        date_published_iso = None
        date_modified_iso = None

        if jsonld:
            # autor pode estar como objeto ou string
            auth = jsonld.get("author")
            if isinstance(auth, dict):
                author = auth.get("name")
            elif isinstance(auth, list) and auth:
                if isinstance(auth[0], dict):
                    author = auth[0].get("name")
                else:
                    author = str(auth[0])
            elif isinstance(auth, str):
                author = auth

            # datas
            dp = jsonld.get("datePublished")
            dm = jsonld.get("dateModified")
            # Normaliza em ISO se der
            try:
                if dp:
                    date_published_iso = dateparser.parse(dp).isoformat()
            except Exception:
                date_published_iso = dp
            try:
                if dm:
                    date_modified_iso = dateparser.parse(dm).isoformat()
            except Exception:
                date_modified_iso = dm

        # Se faltar published, tenta puxar do div.datas => "Publicado em 03/09/2025 16:44"
        if not date_published_iso:
            datas_div = soup.select_one('div.datas')
            if datas_div:
                m = re.search(r'(\d{2}/\d{2}/\d{4})\s+(\d{2}:\d{2})', datas_div.get_text(" ", strip=True))
                if m:
                    try:
                        dp2 = dateparser.parse(f"{m.group(1)} {m.group(2)}", dayfirst=True)
                        date_published_iso = dp2.isoformat()
                    except Exception:
                        pass

        # Tags (opcional)
        tags_list = []
        for a in soup.select('div.tags ul li a'):
            t = a.get_text(strip=True)
            if t:
                tags_list.append(t)
        tags = tags_list or None

        return ArticleDetail(
            url=url,
            title=title,
            lead=lead,
            content=content,
            author=author,
            date_published_iso=date_published_iso,
            date_modified_iso=date_modified_iso,
            tags=tags
        )

# --------------- Scraper orquestrador ---------------

class NewsScraper:
    def __init__(self, http: Optional[HTTPClient] = None, max_workers: int = 8, polite_delay: float = 0.0):
        self.http = http or HTTPClient()
        self.parser = NoticiasAgricolasParser()
        self.max_workers = max_workers
        self.polite_delay = polite_delay  # delay pequeno entre requisições, se quiser

        logging.basicConfig(level=logging.INFO, format='[%(levelname)s] %(message)s')

    def get_sections(self) -> Dict[str, str]:
        soup = self.http.get_soup(f"{BASE_URL}/noticias/")
        return self.parser.parse_sections(soup)

    def get_latest_news(self, section_url: str, max_news: int = 10) -> List[NewsListItem]:
        soup = self.http.get_soup(section_url)
        return self.parser.parse_section_list(soup, max_news=max_news)

    def _fetch_article(self, url: str) -> ArticleDetail:
        if self.polite_delay:
            time.sleep(self.polite_delay)
        soup = self.http.get_soup(url)
        return self.parser.parse_article(soup, url)

    def enrich_with_article_content(self, items: List[NewsListItem]) -> List[dict]:
        """
        Para cada item da listagem, visita a URL e agrega lead/conteúdo/datas/autor.
        Retorna lista de dicionários prontos para DataFrame.
        """
        out: List[dict] = []

        # ThreadPool para paralelizar coleta das páginas internas
        from concurrent.futures import ThreadPoolExecutor, as_completed
        futures = {}
        with ThreadPoolExecutor(max_workers=self.max_workers) as ex:
            for it in items:
                futures[ex.submit(self._fetch_article, it.url)] = it

            for fut in as_completed(futures):
                it = futures[fut]
                try:
                    art = fut.result()
                except Exception as e:
                    logging.warning(f"[WARN] Falha ao abrir {it.url}: {e}")
                    # Ainda assim devolve o que tinha da listagem
                    out.append({
                        "title": it.title,
                        "url": it.url,
                        "date_list": it.date,
                        "time_list": it.time,
                        "lead": None,
                        "content": None,
                        "author": None,
                        "date_published_iso": None,
                        "date_modified_iso": None,
                    })
                    continue

                out.append({
                    "title": art.title or it.title,
                    "url": it.url,
                    "date_list": it.date,
                    "time_list": it.time,
                    "lead": art.lead,
                    "content": art.content,
                    "author": art.author,
                    "date_published_iso": art.date_published_iso,
                    "date_modified_iso": art.date_modified_iso,
                    "tags": ", ".join(art.tags) if art.tags else None
                })

        return out

    @staticmethod
    def _safe_filename(text: str) -> str:
        # normaliza para nome de arquivo
        valid = f"{text}".lower()
        valid = valid.replace('/', '_').replace(' ', '_')
        # remove caracteres estranhos
        allowed = f"-_.{string.ascii_letters}{string.digits}çáàãâéêíóôõúü"
        return ''.join(ch for ch in valid if ch in allowed)

    def to_dataframe(self, rows: List[dict]) -> pd.DataFrame:
        df = pd.DataFrame(rows)
        # Ordena por data publicada se existir, senão por data/hora da listagem (textual)
        if "date_published_iso" in df.columns and df["date_published_iso"].notna().any():
            df = df.sort_values(by=["date_published_iso"], ascending=False, na_position="last")
        return df.reset_index(drop=True)

    def save_section_csv(self, df: pd.DataFrame, section_name: str, paths: Dict[str, str]) -> str:
        os.makedirs(paths["data_raw"], exist_ok=True)
        fname = f"{self._safe_filename(section_name)}.csv"
        fpath = os.path.join(paths["data_raw"], fname)

        # Colunas principais: compatível com teu CSV + extras
        columns = [
            "title", "url",
            # campos de listagem para conferência
            "date_list", "time_list",
            # campos enriquecidos
            "date_published_iso", "date_modified_iso", "author", "lead", "content", "tags"
        ]
        present = [c for c in columns if c in df.columns]
        df[present].to_csv(fpath, index=False, encoding="utf-8")
        return fpath

    def scrape_section(self, section_name: str, section_url: str, max_news: int = 10) -> pd.DataFrame:
        items = self.get_latest_news(section_url, max_news=max_news)
        rows = self.enrich_with_article_content(items)
        return self.to_dataframe(rows)

# --------------- Execução (exemplo de uso) ---------------

def main():
    paths, _ = load_config()
    scraper = NewsScraper(max_workers=8, polite_delay=0.0)

    sections = scraper.get_sections()
    if not sections:
        print("[ERR] Nenhuma seção encontrada em /noticias/")
        return

    # Exemplo: raspar todas as seções que o menu retornar (limite 10 por seção)
    # e salvar CSV para cada uma. Trabalhamos com DataFrames in-memory,
    # sem depender do CSV no fluxo.
    dfs_por_secao: Dict[str, pd.DataFrame] = {}

    for section_name, section_url in sections.items():
        try:
            df = scraper.scrape_section(section_name, section_url, max_news=10)
            dfs_por_secao[section_name] = df
            csv_path = scraper.save_section_csv(df, section_name, paths)
            print(f"[OK] {section_name}: {len(df)} notícias salvas em {csv_path}")
        except Exception as e:
            print(f"[WARN] {section_name}: falha ao raspar ({e})")

    # Exibir uma amostra da base "Agronegócio", se existir
    alvo = "Agronegócio"
    if alvo in dfs_por_secao:
        print(f"[OK] Exibindo amostra de '{alvo}':")
        # Mostra só colunas principais na amostra para não poluir o terminal
        base_cols = ["title", "url", "date_list", "time_list", "date_published_iso"]
        cols = [c for c in base_cols if c in dfs_por_secao[alvo].columns]
        print(dfs_por_secao[alvo][cols].head(5).to_string(index=False))
    else:
        print("[INFO] Seção 'Agronegócio' não encontrada no menu.")

if __name__ == "__main__":
    main()
