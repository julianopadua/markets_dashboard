import os
import yaml
import os
import requests
from bs4 import BeautifulSoup
from tqdm import tqdm
import csv
import zipfile
import pandas as pd

def load_config():
    """Carrega o config.yaml e cria os diretórios especificados se não existirem."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(script_dir, "..", "config.yaml")

    with open(config_path, "r", encoding="utf-8") as file:
        config = yaml.safe_load(file)

    # Construção de paths absolutos
    paths = {
        "script_dir": script_dir,
        "data_raw": os.path.join(script_dir, config["paths"]["data_raw"]),
        "data_processed": os.path.join(script_dir, config["paths"]["data_processed"]),
        "data_consolidated": os.path.join(script_dir, config["paths"]["data_consolidated"]),
        "src": os.path.join(script_dir, config["paths"]["src"]),
        "log": os.path.join(script_dir, config["paths"]["log"]),
        "log_downloads": os.path.join(script_dir, config["paths"]["log"], config["files"]["log_downloads"]),
        "log_processamento": os.path.join(script_dir, config["paths"]["log"], "processamento.log"),
    }

    # Criação das pastas principais se não existirem
    for key in ["data_raw", "data_processed", "data_consolidated", "src", "log"]:
        os.makedirs(paths[key], exist_ok=True)

    return paths, config