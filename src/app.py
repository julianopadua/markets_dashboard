import streamlit as st
import pandas as pd
import os
from utils import load_config

# Carregar os paths do projeto
paths, _ = load_config()
DATA_PATH = paths["data_raw"]

# Função para listar os mercados disponíveis (arquivos .csv)
def get_available_markets():
    files = [f for f in os.listdir(DATA_PATH) if f.endswith(".csv")]
    markets = [f.replace(".csv", "").replace("_", " ").title() for f in files]
    file_map = dict(zip(markets, files))  # Mapear nome exibido → nome do arquivo
    return markets, file_map

# Função para carregar o DataFrame de um mercado específico
def load_market_news(csv_filename):
    filepath = os.path.join(DATA_PATH, csv_filename)
    df = pd.read_csv(filepath)
    return df

# Configurações da interface
st.set_page_config(page_title="Dashboard de Notícias do Agro", layout="wide")

st.title("📈 Dashboard de Notícias do Mercado Agro")

# Menu lateral para seleção de mercado
st.sidebar.header("Selecione um mercado")
markets, file_map = get_available_markets()

if not markets:
    st.warning("Nenhum dado encontrado. Execute o scraper antes de iniciar o dashboard.")
else:
    selected_market = st.sidebar.selectbox("Mercado", markets)

    # Carrega e exibe os dados
    df = load_market_news(file_map[selected_market])

    st.subheader(f"Últimas notícias de: {selected_market}")
    st.dataframe(df, use_container_width=True)

    # Espaço reservado para análises futuras com NLP, resumo, wordcloud etc.
    st.markdown("#### 🔍 Em breve: Análises de conteúdo e sentimento das notícias.")
