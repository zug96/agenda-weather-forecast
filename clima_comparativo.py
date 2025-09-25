#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import requests
import os
import logging
from tabulate import tabulate
import json # Import json
from pathlib import Path # Import pathlib

# --- Configurações Iniciais ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
HOME_DIR = Path.home()
# Assume config está em ~/Scripts/config.json (ajuste se necessário)
CONFIG_FILE_PATH = HOME_DIR / "Scripts" / "config.json"

# --- Função para Carregar Config --- (Simples)
def load_weather_config(config_path):
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
        if "weather_cities" not in config:
            logging.error(f"Chave 'weather_cities' não encontrada em {config_path}")
            return None, None
        api_key = os.environ.get("OWM_API_KEY")
        if not api_key:
             logging.error("ERRO CRÍTICO: Variável de ambiente OWM_API_KEY não definida.")
             return None, None
        return config["weather_cities"], api_key
    except FileNotFoundError:
        logging.error(f"Arquivo de configuração não encontrado: {config_path}")
        return None, None
    except Exception as e:
        logging.error(f"Erro ao carregar configuração de {config_path}: {e}")
        return None, None

# --- Função para Buscar Clima --- (Sem alterações da versão anterior)
def buscar_clima(cidade, api_key):
    UNITS = "metric"
    LANGUAGE = "pt_br"
    BASE_URL = "https://api.openweathermap.org/data/2.5/weather"
    request_url = f"{BASE_URL}?q={cidade}&appid={api_key}&units={UNITS}&lang={LANGUAGE}"
    try:
        response = requests.get(request_url, timeout=10)
        response.raise_for_status()
        data = response.json()
        main = data.get('main', {})
        weather = data.get('weather', [{}])[0]
        wind = data.get('wind', {})
        sys_data = data.get('sys', {})
        vento_kmh = 'N/A'
        if isinstance(wind.get('speed'), (int, float)):
            vento_kmh = round(wind.get('speed') * 3.6, 1)
        return {
            "Cidade": f"{data.get('name', cidade.split(',')[0])}, {sys_data.get('country', '')}",
            "Condição": weather.get('description', 'N/A').capitalize(),
            "Temp (°C)": main.get('temp', 'N/A'),
            "Sensação (°C)": main.get('feels_like', 'N/A'),
            "Umidade (%)": main.get('humidity', 'N/A'),
            "Vento (km/h)": vento_kmh
        }
    # (Blocos except permanecem os mesmos...)
    except requests.exceptions.Timeout: logging.error(f"Timeout: {cidade}"); return None
    except requests.exceptions.HTTPError as e: logging.error(f"Erro HTTP {e.response.status_code}: {cidade}"); return None
    except requests.exceptions.RequestException as e: logging.error(f"Erro Req: {cidade}: {e}"); return None
    except Exception as e: logging.error(f"Erro Inesp.: {cidade}: {e}"); return None


# --- Script Principal ---
if __name__ == "__main__":
    logging.info("Carregando configuração...")
    # Carrega a lista de cidades e API key
    CIDADES, API_KEY = load_weather_config(CONFIG_FILE_PATH)

    if CIDADES is None or API_KEY is None:
        logging.error("Falha ao carregar configurações ou API Key. Abortando.")
        exit(1)

    logging.info(f"Cidades a verificar: {CIDADES}")
    logging.info("Iniciando busca comparativa de clima...")
    resultados_clima = []

    for cidade_query in CIDADES:
        logging.info(f"Buscando dados para: {cidade_query}")
        dados = buscar_clima(cidade_query, API_KEY)
        if dados:
            resultados_clima.append(dados)
        else:
            logging.warning(f"Não foi possível obter dados para {cidade_query}")

    if not resultados_clima:
        logging.warning("Nenhum dado de clima foi obtido com sucesso.")
        exit()

    headers = {
        "Cidade": "Cidade", "Condição": "Condição", "Temp (°C)": "Temp (°C)",
        "Sensação (°C)": "Sensação (°C)", "Umidade (%)": "Umidade (%)",
        "Vento (km/h)": "Vento (km/h)"
    }
    print("\n--- Relatório Comparativo do Clima Atual ---")
    try:
        print(tabulate(resultados_clima, headers=headers, tablefmt="grid", missingval="N/A"))
    except Exception as e:
        logging.error(f"Erro ao gerar tabela com tabulate: {e}")
        print("Erro ao formatar tabela.")

    logging.info("Busca comparativa de clima concluída.")
