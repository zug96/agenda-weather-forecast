#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Script Clima v1.1.0

Busca a previsão do tempo atual para uma cidade (configurável via CLI)
usando a API OpenWeatherMap e exibe no terminal.
Lê API Key da variável de ambiente OWM_API_KEY.
"""

import requests
import os
import json # Embora requests.json() funcione, importar pode ser útil para erros
import argparse # Importa argparse
from datetime import datetime # Útil para logs ou timestamps futuros
import logging

# --- Constantes e Configuração Inicial ---
# Configuração do Logging BÁSICO (antes de saber o path final, se mover para config)
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger()

# --- Funções ---
# (Poderíamos mover a lógica de busca e display para funções depois)

# --- Lógica Principal ---
if __name__ == "__main__":

    # --- Configuração do Argument Parser ---
    parser = argparse.ArgumentParser(
        description="Busca informações do clima atual de uma cidade usando OpenWeatherMap.",
        epilog="Exemplo: python3 clima.py -c 'Rio de Janeiro,BR'"
        )
    parser.add_argument(
        "-c", "--city",
        type=str,
        default="Sao Carlos,BR", # Valor padrão se nenhum argumento for passado
        help="Cidade e código do país (ISO 3166-1 alpha-2), ex: 'London,UK', 'Sao Paulo,BR'."
    )
    # Futuramente: adicionar argumentos para --units, --lang
    # parser.add_argument("-u", "--units", choices=['metric', 'imperial', 'standard'], default='metric', help="Unidades de medida.")
    # parser.add_argument("-l", "--lang", type=str, default='pt_br', help="Código de idioma.")

    # --- Processa os Argumentos ---
    args = parser.parse_args()

    # --- Obtém Configurações (API Key do Env Var, outras dos args/padrões) ---
    API_KEY = os.environ.get("OWM_API_KEY")
    if not API_KEY:
        logger.error("ERRO CRÍTICO: A variável de ambiente OWM_API_KEY não está definida.")
        logger.error("Execute no terminal: export OWM_API_KEY='sua_chave_aqui'")
        logger.error("(Adicione ao ~/.bashrc ou ~/.profile para persistência)")
        exit(1)

    # Usa a cidade do argumento ou o padrão
    CIDADE = args.city
    # Mantém unidades e idioma fixos por enquanto (poderiam vir de args)
    UNITS = "metric"
    LANGUAGE = "pt_br"

    # URL Base da API
    BASE_URL = "https://api.openweathermap.org/data/2.5/weather"
    request_url = f"{BASE_URL}?q={CIDADE}&appid={API_KEY}&units={UNITS}&lang={LANGUAGE}"

    logger.info(f"Buscando previsão do tempo para: '{CIDADE}'...")

    # --- Faz a Requisição e Processa a Resposta ---
    try:
        response = requests.get(request_url)
        response.raise_for_status() # Verifica erros HTTP (4xx, 5xx)
        data = response.json()

        # --- Extrai os Dados (com verificação usando .get) ---
        main_data = data.get('main', {})
        weather_data = data.get('weather', [{}])[0]
        wind_data = data.get('wind', {})
        sys_data = data.get('sys', {})

        nome_cidade = data.get('name', CIDADE.split(',')[0]) # Usa o nome da API ou o fornecido
        pais = sys_data.get('country', CIDADE.split(',')[-1] if ',' in CIDADE else '')
        descricao_clima = weather_data.get('description', 'N/A')
        temp_atual = main_data.get('temp', 'N/A')
        sensacao_termica = main_data.get('feels_like', 'N/A')
        temp_min = main_data.get('temp_min', 'N/A')
        temp_max = main_data.get('temp_max', 'N/A')
        umidade = main_data.get('humidity', 'N/A')
        velocidade_vento_ms = wind_data.get('speed', 'N/A')

        velocidade_vento_kmh = 'N/A'
        if isinstance(velocidade_vento_ms, (int, float)):
            velocidade_vento_kmh = round(velocidade_vento_ms * 3.6, 1)

        # --- Exibe o Resultado Formatado ---
        print("\n" + "="*35)
        print(f" Clima Atual em: {nome_cidade}, {pais}")
        print("="*35)
        print(f" Condição: {descricao_clima.capitalize()}")
        print(f" 🌡️ Temp.: {temp_atual}°C (Min: {temp_min}°C / Máx: {temp_max}°C)")
        print(f" 🤔 Sensação: {sensacao_termica}°C")
        print(f" 💧 Umidade: {umidade}%")
        print(f" 💨 Vento: {velocidade_vento_kmh} km/h")
        print("="*35)

    # Tratamento de Erros
    except requests.exceptions.HTTPError as http_err:
        if response.status_code == 401:
            logger.error("ERRO: Problema de autenticação. Verifique sua Chave de API (OWM_API_KEY).")
        elif response.status_code == 404:
            logger.error(f"ERRO: Cidade '{CIDADE}' não encontrada pela API.")
        else:
            logger.error(f"ERRO HTTP: {http_err} - Status Code: {response.status_code}")
    except requests.exceptions.RequestException as req_err:
        logger.error(f"ERRO de Requisição: {req_err}")
    except json.JSONDecodeError:
        logger.error("ERRO: Falha ao decodificar a resposta JSON da API.")
    except KeyError as key_err:
        logger.error(f"ERRO ao processar os dados recebidos: Chave não encontrada - {key_err}")
        logger.debug("Dados recebidos:", data) # Log debug para dados crus
    except Exception as e:
        logger.error(f"Ocorreu um erro inesperado: {e}")
