import requests
from bs4 import BeautifulSoup
import csv
import os
from utils import load_config

BASE_URL = "https://www.noticiasagricolas.com.br"

def get_soup(url):
    """Retorna o objeto BeautifulSoup da URL fornecida."""
    response = requests.get(url)
    response.raise_for_status()
    return BeautifulSoup(response.text, "html.parser")

def get_sections():
    """Busca todas as seções de notícias do menu principal."""
    soup = get_soup(f"{BASE_URL}/noticias/")
    nav = soup.find('nav', id='main-nav')
    links = nav.select('li > a[href^="/noticias/"]')
    
    sections = {}
    for link in links:
        name = link.text.strip()
        url = BASE_URL + link['href']
        sections[name] = url

    return sections

def get_latest_news(section_url, max_news=10):
    """Retorna as últimas notícias de uma seção específica."""
    soup = get_soup(section_url)
    news_list = []
    items = soup.select('li.horizontal.com-hora')[:max_news]

    for item in items:
        link_tag = item.find('a', href=True)
        url = BASE_URL + link_tag['href']
        title = link_tag.find('h2').text.strip()
        time = item.find('span', class_='hora').text.strip()
        date_tag = item.find_previous('h3')
        date = date_tag.text.strip() if date_tag else ''

        news_list.append({
            'title': title,
            'url': url,
            'date': date,
            'time': time
        })

    return news_list

def save_news_csv(news, section_name, paths):
    """Salva as notícias obtidas em um CSV."""
    filename = f"{section_name.lower().replace('/', '_').replace(' ', '_')}.csv"
    filepath = os.path.join(paths['data_raw'], filename)

    with open(filepath, 'w', encoding='utf-8', newline='') as csvfile:
        fieldnames = ['title', 'url', 'date', 'time']
        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(news)

def main():
    paths, _ = load_config()
    sections = get_sections()

    for section_name, section_url in sections.items():
        print(f"Scraping section: {section_name}")
        latest_news = get_latest_news(section_url)
        save_news_csv(latest_news, section_name, paths)

        # Espaço reservado para futuras melhorias
        # Aqui você poderá implementar o acesso individual de cada notícia
        # e scraping detalhado do conteúdo completo.

if __name__ == "__main__":
    main()
