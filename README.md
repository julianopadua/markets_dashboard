# Notícias Agrícolas — Scraper OOP

Coletor orientado a objetos para o portal **Notícias Agrícolas** que:
- descobre seções no menu **Notícias**,
- coleta as últimas notícias de cada seção (título, URL, data, hora),
- acessa **cada URL** e extrai **lead + conteúdo completo + metadados**,
- trabalha com **DataFrames** em memória (fluxo principal),
- **também** persiste em **CSV** para conferência,
- apresenta logs de status no padrão `[OK] ...` / `[WARN] ...`.

> Projeto pensado para ser extensível: o `NewsScraper` é um orquestrador genérico; o parser do site fica isolado em `NoticiasAgricolasParser`. Dá para plugar outros sites repetindo a mesma interface.

---

## Tabela de Conteúdos

1. [Arquitetura](#arquitetura)
2. [Fluxo de Dados](#fluxo-de-dados)
3. [Classes Principais](#classes-principais)
   - [HTTPClient](#httpclient)
   - [NoticiasAgricolasParser](#noticiasagricolasparser)
   - [NewsScraper](#newsscraper)
   - [Modelos de Dados](#modelos-de-dados)
4. [Extração de Listagens](#extração-de-listagens)
5. [Extração de Artigos](#extração-de-artigos)
6. [DataFrames & Colunas](#dataframes--colunas)
7. [Persistência em CSV](#persistência-em-csv)
8. [Configuração via `load_config`](#configuração-via-load_config)
9. [Concorrência, Requisições e Robustez](#concorrência-requisições-e-robustez)
10. [Customizações Comuns](#customizações-comuns)
11. [Boas Práticas e Limites](#boas-práticas-e-limites)
12. [Saída de Log (padrão de status)](#saída-de-log-padrão-de-status)
13. [Roadmap de Extensões](#roadmap-de-extensões)
14. [Licença](#licença)

---

## Arquitetura

```

┌──────────────────────────────────────────────────────────┐
│                         NewsScraper                      │
│  - orquestra scraping de seções e artigos                │
│  - retorna DataFrames e salva CSV                        │
└───────────────▲───────────────────────────▲──────────────┘
│                           │
uses    │                    uses    │
│                           │
┌───────────────┴──────────────┐   ┌────────┴─────────────────────┐
│        HTTPClient            │   │   NoticiasAgricolasParser    │
│  - Session + Retry + headers │   │  - Seletores e parse (HTML)  │
└──────────────────────────────┘   └───────────────────────────────┘

Modelos:

* NewsListItem (itens da listagem)
* ArticleDetail (artigo individual)

````

---

## Fluxo de Dados

1. **Descobrir seções** em `/noticias/` via menu (`<nav id="main-nav">`).
2. **Para cada seção**, baixar a listagem e extrair itens (`title`, `url`, `date`, `time`).
3. **Para cada URL**, abrir a página interna e coletar:
   - `lead` (`div.lead`)
   - `conteúdo` (`div.materia` com `<p>`, `<h2>`, `<h3>`)
   - metadados (autor, datas) a partir de **JSON-LD** (`<script type="application/ld+json">`) com fallback para `div.datas`.
4. **Construir DataFrame** unificado por seção.
5. **Salvar CSV** para conferência (sem quebrar o fluxo principal em memória).

---

## Classes Principais

### `HTTPClient`

Cliente HTTP com `requests.Session`, cabeçalho de User-Agent, **retries** (conexão, status 429/5xx), e timeouts. Fornece:

```python
soup = http_client.get_soup(url)  # -> BeautifulSoup
````

**Por que importa?**

* Confiabilidade (retries/backoff).
* Reuso da conexão (pool).
* Ponto único para ajustar headers, proxy, timeout, etc.

---

### `NoticiasAgricolasParser`

Responsável por todo **parsing** do HTML o do portal:

* `parse_sections(soup) -> Dict[str, str]`
  Extrai o mapa `{nome_da_secao: url_absoluta}` a partir do menu.

* `parse_section_list(soup, max_news) -> List[NewsListItem]`
  Seletores para cartões da listagem (`li.horizontal.com-hora`) com fallback.

* `parse_article(soup, url) -> ArticleDetail`
  Extrai título, lead, conteúdo, autor, datas (preferindo JSON-LD), e tags.

**Por que importa?**

* Isolamento dos seletores; se o site mudar, você mexe só aqui.
* Mantém o orquestrador (`NewsScraper`) limpo e estável.

---

### `NewsScraper`

Camada de **orquestração** que:

* Descobre seções,
* Coleta listagens,
* **Paraleliza** a visita às páginas internas,
* Constrói DataFrames e salva CSV.

Principais métodos:

```python
scraper.get_sections() -> Dict[str, str]
scraper.get_latest_news(section_url: str, max_news: int = 10) -> List[NewsListItem]
scraper.enrich_with_article_content(items: List[NewsListItem]) -> List[dict]
scraper.to_dataframe(rows: List[dict]) -> pd.DataFrame
scraper.save_section_csv(df: pd.DataFrame, section_name: str, paths: Dict[str, str]) -> str
scraper.scrape_section(section_name: str, section_url: str, max_news: int = 10) -> pd.DataFrame
```

**Por que importa?**

* Interface única de alto nível para usar no resto do projeto.
* Permite alternar entre fluxos só-em-memória e persistidos.
* `max_workers` e `polite_delay` controlam performance vs. gentileza.

---

### Modelos de Dados

```python
@dataclass
class NewsListItem:
    title: str
    url: str
    date: str   # data como aparece na listagem (ex: '03/09/2025')
    time: str   # hora como aparece na listagem (ex: '16:44')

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
```

**Por que importa?**

* Tipagem explícita melhora manutenção e testes.
* Facilita serialização e inspeção.

---

## Extração de Listagens

Seletores usados (com fallback):

```python
# Item da listagem (card)
items = soup.select('li.horizontal.com-hora')[:max_news]
# Título (no h2 do <a>)
title = link_tag.find('h2').text.strip()
# Hora
time = item.find('span', class_='hora').text.strip()
# Data (procurada na <h3> anterior, que agrupa a listagem por dia)
date_tag = item.find_previous('h3')
date = date_tag.text.strip() if date_tag else ''
```

**Racional:** cards podem variar; por isso, há um fallback genérico para `'li[class*="hora"], li.horizontal'` caso o CSS mude em algumas seções.

---

## Extração de Artigos

Ordem de preferência:

1. **JSON-LD** (`NewsArticle` / `Article`) → `datePublished`, `dateModified`, `author`, `headline`.
2. **HTML**:

   * Título: `h1.page-title`
   * Lead: `div.lead`
   * Conteúdo: `div.materia` (coleta `<p>`, `<h2>`, `<h3>` em texto limpo)
   * Fallback para datas: `div.datas` com regex `DD/MM/YYYY HH:MM`
   * Tags: `div.tags ul li a`

Exemplo de parse de conteúdo:

```python
content_div = soup.select_one('div.materia')
paragraphs = []
if content_div:
    for tag in content_div.find_all(['p', 'h2', 'h3'], recursive=True):
        t = tag.get_text(" ", strip=True)
        if t:
            paragraphs.append(t)
content = "\n\n".join(paragraphs) if paragraphs else None
```

**Por que importa?**

* JSON-LD é mais estável e padronizado; reduz fragilidade a mudanças visuais.
* Fallbacks garantem resiliência quando o JSON-LD faltar.

---

## DataFrames & Colunas

O `NewsScraper.to_dataframe` normaliza a saída em um `DataFrame` com colunas:

| Coluna               | Descrição                                               |
| -------------------- | ------------------------------------------------------- |
| `title`              | Título final (prioriza o do artigo; senão, da listagem) |
| `url`                | URL absoluta do artigo                                  |
| `date_list`          | Data da listagem (texto cru — ex.: `03/09/2025`)        |
| `time_list`          | Hora da listagem (texto cru — ex.: `16:44`)             |
| `lead`               | Chamada/lead do artigo                                  |
| `content`            | Corpo do texto (parágrafos e subtítulos concatenados)   |
| `author`             | Autor (se presente no JSON-LD/HTML)                     |
| `date_published_iso` | Data de publicação em ISO 8601 (se disponível)          |
| `date_modified_iso`  | Data de modificação em ISO 8601 (se disponível)         |
| `tags`               | Tags do artigo em string separada por vírgulas          |

Ordenação: quando `date_published_iso` existe, o DataFrame é ordenado descrescente por essa coluna.

---

## Persistência em CSV

Persistência é auxiliar (para conferência). O fluxo principal permanece em memória.

```python
csv_path = scraper.save_section_csv(df, section_name, paths)
# Salva em paths['data_raw'] com nome normalizado (snake case)
```

**Formato:**

* Codificação `UTF-8`
* Cabeçalho
* Colunas focadas em conferência: ver tabela acima

---

## Configuração via `load_config`

O scraper espera que `utils.load_config()` retorne:

```python
paths, config = load_config()
# paths deve conter 'data_raw' (entre outros que você já usa no projeto)
# Exemplo mínimo:
# paths = {
#   "data_raw": "<caminho/para/data_raw>",
#   ...
# }
```

**Por que importa?**

* Mantém padrão com o resto do teu ecossistema (YAML/config centralizada).
* Evita hardcode de diretórios na lógica do scraper.

---

## Concorrência, Requisições e Robustez

* **Concorrência:** `ThreadPoolExecutor(max_workers=8)` para visitar páginas internas.
* **Delay opcional:** `polite_delay` entre requisições (default 0.0).
* **Retries:** `urllib3.Retry` (total=5; backoff exponencial 0.5; `status_forcelist=[429,500,502,503,504]`).
* **Timeouts:** `timeout=20s` por requisição.
* **Headers:** User-Agent desktop comum.

**Por que importa?**

* Performance sem agredir o servidor.
* Estabilidade em face de respostas 5xx/429 e intermitência de rede.

---

## Customizações Comuns

### Limitar a algumas seções específicas

```python
sections = scraper.get_sections()
alvo = {k: v for k, v in sections.items() if k in {"Agronegócio", "Soja"}}
for name, url in alvo.items():
    df = scraper.scrape_section(name, url, max_news=15)
```

### Aumentar gentileza e reduzir paralelismo

```python
scraper = NewsScraper(max_workers=4, polite_delay=0.2)
```

### Ajustar seletores (site mudou)

* Edite apenas `NoticiasAgricolasParser.parse_section_list` e/ou `parse_article`.
* Evite mexer no `NewsScraper`: ele só orquestra.

### Salvar em outros formatos (ex.: Parquet)

(Extensão simples no `NewsScraper` se você quiser):

```python
df.to_parquet(".../agronegocio.parquet", index=False)
```

---

## Boas Práticas e Limites

* **Seja gentil:** ajuste `max_workers` e `polite_delay` se for coletar muitas páginas.
* **Evite sobrecarga:** não dispare dezenas de execuções simultâneas.
* **Respeite termos de uso e robots.txt** do site-alvo.
* **Persistência opcional:** CSV é só para conferência; conduza o pipeline direto com DataFrames.

---

## Saída de Log (padrão de status)

Mensagens exemplares no terminal:

```
[OK] Agronegócio: 10 notícias salvas em .../data_raw/agronegócio.csv
[OK] Exibindo amostra de 'Agronegócio':
                                             title  ...       date_published_iso
 Agro Plus é reconhecido pelo MAPA...             ...  2025-09-03T16:44:11-03:00
 ...
```

Erros pontuais de rede/página:

```
[WARN] Falha ao abrir https://...: 502 Server Error: Bad Gateway
```

---

## Roadmap de Extensões

* [ ] Persistência opcional em **Parquet** (colunas longas como `content` ficam mais confortáveis).
* [ ] **Desduplicação** por URL (hash) em uma store leve (SQLite/Parquet).
* [ ] **Outros portais** usando a mesma interface (criar novos parsers e reaproveitar `NewsScraper`).
* [ ] **CLI** minimal para disparar coleções por seção/limite.
* [ ] **Testes de contrato** para seletores críticos.

---

## Licença

Uso interno/estudo. Ajuste conforme a política do projeto.


