#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Script Agenda Forecast v2.2 (Python) - FINAL MODIFICADO

Busca eventos, filtra, obtém coords/previsão diária (OneCall) e ENVIA RELATÓRIO POR EMAIL.
Exibe Temp. Média e Sensação Térmica Diurna. Coluna "Resumo" removida.
Requer auth Google, API Key OWM (env var) e credenciais de Email (env var com Senha de App).
"""

# --- Imports ---
import datetime
import os
import logging
import requests
import json
# import argparse # argparse não estava sendo usado, removido
from pathlib import Path
import smtplib # Para enviar email
from email.message import EmailMessage # Para construir o email

import os
from dotenv import load_dotenv

# Carrega as variáveis do arquivo .env
load_dotenv()

# Acessa os valores das variáveis de ambiente
credentials_json = os.getenv("CREDENTIALS_JSON")
token = os.getenv("TOKEN")

print(f"Credenciais .json: {credentials_json}")
print(f"ID de Token: {token}")


# --- Imports Google API ---
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# Configuração básica de logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger()

# --- Constantes e Configs ---
SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]
HOME_LOCATION_KEYWORDS = ["sao carlos", "são carlos"] # Palavras para identificar local de casa
HOME_DIR = Path.home()
# Assume config.json e credenciais/token na pasta do script ou em ~/Scripts
try:
    script_path = Path(__file__).resolve()
    CONFIG_FILE_PATH = script_path.parent / "config.json"
    CREDENTIALS_FILE = script_path.parent / "credentials.json"
    TOKEN_FILE = script_path.parent / "token.json"
    if not CONFIG_FILE_PATH.is_file():
        logger.warning(f"'{CONFIG_FILE_PATH}' não encontrado, tentando em '~/Scripts/'...")
        CONFIG_FILE_PATH = HOME_DIR / "Scripts" / "config.json"
        CREDENTIALS_FILE = HOME_DIR / "Scripts" / "credentials.json"
        TOKEN_FILE = HOME_DIR / "Scripts" / "token.json"
except NameError: # Fallback se rodando interativamente (onde __file__ não existe)
    logger.warning("__file__ não definido, usando '~/Scripts/' como padrão para config/creds.")
    CONFIG_FILE_PATH = HOME_DIR / "Scripts" / "config.json"
    CREDENTIALS_FILE = HOME_DIR / "Scripts" / "credentials.json"
    TOKEN_FILE = HOME_DIR / "Scripts" / "token.json"

# --- Funções ---

def load_config(config_path: Path) -> dict | None:
    logger.info(f"Tentando carregar config de '{config_path}'...") # Log inicial
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
        # Validação mínima - SÓ PRECISA de log_file_path para ESTE script
        if "log_file_path" not in config:
            logger.error(f"ERRO: Chave 'log_file_path' faltando em '{config_path}'.")
            return None
        logger.info(f"Configuração carregada de '{config_path}'")
        return config
    except FileNotFoundError:
        logger.error(f"ERRO CRÍTICO: Arquivo de configuração '{config_path}' não encontrado.")
        return None
    except json.JSONDecodeError:
        logger.error(f"ERRO CRÍTICO: Arquivo de configuração '{config_path}' contém JSON inválido.")
        return None
    except Exception as e:
        logger.error(f"ERRO CRÍTICO ao carregar config '{config_path}': {e}")
        return None

def resolve_path(path_str: str) -> Path:
    """Expande '~' e retorna um objeto Path resolvido."""
    return Path(path_str).expanduser().resolve(strict=False)

def setup_logging(log_file_path_str: str) -> logging.Logger | None:
    """Configura o logging para arquivo e console."""
    try:
        log_file_path = resolve_path(log_file_path_str)
        log_file_path.parent.mkdir(parents=True, exist_ok=True) # Cria diretório pai se não existir

        log_formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        log_level = logging.INFO

        logger = logging.getLogger() # Pega o logger raiz
        logger.setLevel(log_level)

        # Remove handlers existentes para evitar duplicação se a função for chamada mais de uma vez
        if logger.hasHandlers():
            logger.handlers.clear()

        # Handler para arquivo
        file_handler = logging.FileHandler(log_file_path, encoding='utf-8')
        file_handler.setFormatter(log_formatter)
        logger.addHandler(file_handler)

        # Handler para console
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(log_formatter)
        logger.addHandler(console_handler)

        logger.info(f"Logging configurado. Saída no console e no arquivo: '{log_file_path}'")
        return logger
    except Exception as e:
        # Se o logging falhar, tenta printar o erro no console
        print(f"ERRO CRÍTICO AO CONFIGURAR LOGGING para '{log_file_path_str}': {e}")
        return None

def parse_datetime_from_event(event_time_field):
    """Interpreta campos de data/hora do Google Calendar, retornando datetime e flag all_day."""
    # (Função igual à versão anterior)
    time_str = event_time_field.get("dateTime", event_time_field.get("date"))
    is_all_day = 'T' not in time_str # Verifica se tem 'T' para separar data e hora

    if not is_all_day:
        # É um evento com hora definida
        if time_str.endswith('Z'): # Formato UTC
            dt_obj = datetime.datetime.fromisoformat(time_str[:-1] + '+00:00')
        else:
            try: # Tenta formato ISO com timezone
                dt_obj = datetime.datetime.fromisoformat(time_str)
            except ValueError: # Fallback se timezone não estiver no formato ISO completo
                 try:
                     # Tenta parsear apenas data e hora, assumindo fuso local se não especificado
                     dt_obj = datetime.datetime.fromisoformat(time_str.split('+')[0].split('-')[0]) # Simplificado, pode precisar ajustar
                     logger.warning(f"Fuso horário não totalmente reconhecido em '{time_str}', usando fuso local.")
                 except Exception as e:
                     logger.error(f"Erro ao parsear dateTime '{time_str}': {e}")
                     # Como último fallback, pega só a data
                     dt_obj = datetime.datetime.combine(datetime.date.fromisoformat(time_str.split('T')[0]), datetime.time.min)

    else: # É um evento "All day"
        dt_obj = datetime.datetime.combine(datetime.date.fromisoformat(time_str), datetime.time.min)

    return dt_obj, is_all_day

def get_coordinates(location_query, api_key):
    """Busca coordenadas (lat, lon) para uma localização usando OWM Geocoding API."""
    # (Função igual à versão anterior)
    logger.info(f"Geocoding: Buscando coords para '{location_query}'")
    geo_url = "http://api.openweathermap.org/geo/1.0/direct"
    params = {'q': location_query, 'limit': 1, 'appid': api_key}
    try:
        response = requests.get(geo_url, params=params, timeout=10)
        response.raise_for_status() # Levanta erro para status HTTP 4xx/5xx
        data = response.json()
        if data and isinstance(data, list):
            lat, lon = data[0].get('lat'), data[0].get('lon')
            if lat is not None and lon is not None:
                logger.info(f"Geocoding: Coords encontradas: Lat={lat}, Lon={lon}")
                return lat, lon
            else:
                logger.warning(f"Geocoding: Lat/Lon não encontrados na resposta para '{location_query}'. Resposta: {data[0]}")
                return None
        else:
            logger.warning(f"Geocoding: Nenhum resultado para '{location_query}'. Resposta: {data}")
            return None
    except requests.exceptions.RequestException as e:
        logger.error(f"Erro de Rede/HTTP no Geocoding para '{location_query}': {e}")
        return None
    except Exception as e:
        logger.error(f"Erro Inesperado no Geocoding para '{location_query}': {e}")
        return None

def buscar_previsao_onecall(lat, lon, api_key):
    """Busca previsão diária usando OWM One Call 3.0 API."""
    # (Função igual à versão anterior)
    logger.info(f"OneCall API: Buscando previsão para Lat={lat}, Lon={lon}")
    one_call_url = "https://api.openweathermap.org/data/3.0/onecall"
    params = {
        'lat': lat,
        'lon': lon,
        'appid': api_key,
        'units': 'metric',
        'lang': 'pt_br',
        'exclude': 'current,minutely,hourly,alerts' # Exclui partes não usadas
    }
    try:
        response = requests.get(one_call_url, params=params, timeout=15)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        logger.error(f"Erro de Rede/HTTP na OneCall API Lat={lat},Lon={lon}: {e}")
        return None
    except Exception as e:
        logger.error(f"Erro Inesperado na OneCall API Lat={lat},Lon={lon}: {e}")
        return None

# --- FUNÇÃO MODIFICADA: Formatar Corpo do Email ---
def format_email_body_html(away_events, start_week_str, end_week_str):
    """Formata os dados dos eventos e previsões como uma string HTML simples."""
    if not away_events:
        return None # Retorna None para indicar que não há relatório a enviar

    # --- Cabeçalho HTML e Estilos ---
    html_body = f"""
    <html>
    <head>
     <style>
        body {{ font-family: sans-serif; line-height: 1.4; }}
        h2 {{ color: #2e6c80; border-bottom: 1px solid #ccc; padding-bottom: 5px; }}
        h3 {{ margin-bottom: 5px; margin-top: 15px; color: #333;}}
        .event-block {{ margin-bottom: 25px; padding-bottom: 15px; border-bottom: 1px dashed #eee; }}
        table {{ border-collapse: collapse; margin-top: 10px; width: 95%; }}
        th, td {{ border: 1px solid #ddd; padding: 6px; text-align: left; font-size: 0.9em;}}
        th {{ background-color: #f2f2f2; }}
     </style>
    </head>
    <body>
    <h2>📅 Relatório de Previsão do Tempo para Viagens ({start_week_str} a {end_week_str})</h2>
    """
    # --- Fim Cabeçalho ---

    for event_data in away_events:
        html_body += "<div class='event-block'>\n"
        html_body += f"<h3>{event_data['summary']}</h3>\n"
        html_body += f"<p><strong>📍 Local:</strong> {event_data['location']}<br/>\n"
        html_body += f"<strong>🗓️ Período:</strong> {event_data['start_str']} a {event_data['end_str']} (Duração: {event_data['duration_str']})</p>\n"

        if event_data['forecast']:
            # --- ALTERAÇÃO: Cabeçalho da Tabela SEM Resumo ---
            html_body += "<table>\n<tr><th>Data</th><th>Média (°C)</th><th>Sensação (°C)</th><th>Condição</th></tr>\n" # Removido <th>Resumo</th>
            # --- FIM ALTERAÇÃO ---

            sorted_dates = sorted(event_data['forecast'].keys())
            for date_key in sorted_dates:
                 day_data = event_data['forecast'][date_key]

                 # --- Pegar e formatar Média e Sensação ---
                 avg_str = f"{day_data['avg']:.1f}" if isinstance(day_data['avg'], (int, float)) else day_data['avg']
                 feels_like_str = day_data['feels_like'] # Já vem formatado ou 'N/A'
                 condition_str = day_data['condition']
                 # --- Fim Pegar ---

                 # --- ALTERAÇÃO: Linha da tabela SEM Resumo ---
                 html_body += f"<tr><td>{date_key.strftime('%d/%m (%a)')}</td><td>{avg_str}</td><td>{feels_like_str}</td><td>{condition_str}</td></tr>\n" # Removida a célula do summary
                 # --- FIM ALTERAÇÃO ---

            html_body += "</table>\n"
            if event_data['forecast_limited']:
                 html_body += "<p><small><em>(Nota: Previsão pode não cobrir todo o período do evento devido ao limite da API)</em></small></p>\n"
        else:
            html_body += "<p><em>Previsão do tempo não disponível para este local/período.</em></p>\n"
        html_body += "</div>\n" # Fim event-block

    # --- Rodapé HTML ---
    html_body += """
    <p><small>Relatório gerado automaticamente.</small></p>
    </body></html>
    """
    # --- Fim Rodapé ---
    return html_body

# --- Função Enviar Email (sem alterações internas) ---
def send_email(subject, html_body, to_addr, from_addr, password):
    """Envia um email usando Gmail SMTP com TLS."""
    if not html_body: # Não envia se o corpo estiver vazio (nenhum evento fora)
         logger.info("Nenhum evento 'fora' encontrado para reportar. Email não enviado.")
         return True # Considera sucesso pois não havia nada a enviar

    logger.info(f"Preparando para enviar email para: {to_addr}")
    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = from_addr
    msg['To'] = to_addr
    msg.set_content("Seu cliente de email não suporta HTML. Ative-o para ver o relatório.") # Fallback texto puro
    msg.add_alternative(html_body, subtype='html') # Corpo principal em HTML

    try:
        # Conecta ao SMTP do Gmail (Porta 587 usa STARTTLS)
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.ehlo()       # Protocolo ESMTP
            server.starttls()   # Inicia segurança TLS
            server.ehlo()       # Reidentifica após TLS
            logger.info("Tentando login no servidor SMTP...")
            server.login(from_addr, password) # <<< USA SENHA DE APP AQUI
            logger.info("Login SMTP bem-sucedido. Enviando mensagem...")
            server.send_message(msg)
            logger.info("Email enviado com sucesso!")
            return True
    except smtplib.SMTPAuthenticationError:
        logger.error("ERRO de Autenticação SMTP: Verifique seu EMAIL_SENDER e EMAIL_PASSWORD (Senha de App).")
        logger.error("Verifique também se o acesso a apps menos seguros ou Senha de App está correto na conta Google.")
        return False
    except smtplib.SMTPServerDisconnected:
         logger.error("ERRO SMTP: Servidor desconectou inesperadamente.")
         return False
    except smtplib.SMTPException as e:
        logger.error(f"Erro SMTP Geral ao enviar email: {e}")
        return False
    except Exception as e:
        logger.error(f"Erro inesperado ao enviar email: {e}")
        import traceback
        traceback.print_exc() # Loga o traceback completo para erros inesperados
        return False


# --- Função Principal ---
def main():
    """ Script principal """
    # Carrega config JSON
    config = load_config(CONFIG_FILE_PATH)
    if config is None: exit(1)

    # Configura logging usando path do config
    logger = setup_logging(config["log_file_path"])
    if logger is None: exit(1)

    # Processa configs (dentro de um try para pegar erros)
    try:
        OWM_API_KEY = os.environ.get("OWM_API_KEY")
        EMAIL_SENDER = os.environ.get("EMAIL_SENDER")
        EMAIL_PASSWORD = os.environ.get("EMAIL_PASSWORD")
        EMAIL_RECIPIENT = os.environ.get("EMAIL_RECIPIENT")

        if not OWM_API_KEY: logger.error("ERRO CRÍTICO: Variável OWM_API_KEY não definida."); exit(1)
        if not all([EMAIL_SENDER, EMAIL_PASSWORD, EMAIL_RECIPIENT]):
             logger.error("ERRO CRÍTICO: Variáveis EMAIL_SENDER, EMAIL_PASSWORD, e EMAIL_RECIPIENT precisam ser definidas.")
             exit(1)

    except Exception as e:
        logger.error(f"Erro ao processar variáveis de ambiente ou configuração: {e}")
        exit(1)

    # Autenticação Google Calendar
    creds = None
    if TOKEN_FILE.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
        except Exception as e:
            logging.warning(f"Não foi possível carregar {TOKEN_FILE}, tentando reautenticar: {e}")
            try: os.remove(TOKEN_FILE) # Remove token inválido/corrompido
            except OSError: pass

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            logger.info("Token expirado, tentando refresh...")
            try:
                creds.refresh(Request())
            except Exception as refresh_error:
                logging.error(f"Erro no refresh do token, reautenticação necessária: {refresh_error}")
                creds = None
                if TOKEN_FILE.exists(): # Remove token que falhou no refresh
                    try: os.remove(TOKEN_FILE)
                    except OSError: pass
        if not creds:
             logger.info("Nenhuma credencial válida encontrada, iniciando fluxo de autenticação...")
             try:
                if not CREDENTIALS_FILE.exists():
                     logging.error(f"ERRO CRÍTICO: Arquivo de credenciais '{CREDENTIALS_FILE}' não encontrado. Baixe-o do Google Cloud Console.")
                     exit(1)
                flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
                creds = flow.run_local_server(port=0)
             except Exception as auth_error:
                logging.error(f"Erro durante o fluxo de autenticação: {auth_error}")
                exit(1)
        # Salva as credenciais para a próxima execução
        try:
            TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True) # Garante que diretório existe
            with open(TOKEN_FILE, "w") as token:
                token.write(creds.to_json())
            logging.info(f"Token salvo em {TOKEN_FILE}")
        except Exception as token_save_error:
            logging.error(f"Erro ao salvar o token: {token_save_error}")

    if not creds:
        logging.error("Falha crítica ao obter credenciais Google.")
        exit(1)

    # Início do processo principal
    logger.info("==============================================")
    logger.info("--- Iniciando Script Agenda Forecast v2.2 ---") # Versão atualizada
    logger.info("==============================================")

    try:
        service = build("calendar", "v3", credentials=creds)
        # Calcular Datas da Próxima Semana (iniciando na próxima segunda)
        today = datetime.date.today()
        days_until_monday = (0 - today.weekday() + 7) % 7
        if days_until_monday == 0: days_until_monday = 7 # Garante que seja a *próxima* segunda
        start_of_next_week = today + datetime.timedelta(days=days_until_monday)
        end_of_next_week = start_of_next_week + datetime.timedelta(days=6)
        # Formato UTC para API Google Calendar
        time_min = datetime.datetime.combine(start_of_next_week, datetime.time.min).isoformat() + "Z"
        time_max = datetime.datetime.combine(end_of_next_week + datetime.timedelta(days=1), datetime.time.min).isoformat() + "Z"
        start_week_str = start_of_next_week.strftime('%d/%m/%Y')
        end_week_str = end_of_next_week.strftime('%d/%m/%Y')

        logging.info(f"Buscando eventos da próxima semana ({start_week_str} a {end_week_str})...")
        events_result = service.events().list(
             calendarId="primary",
             timeMin=time_min,
             timeMax=time_max,
             maxResults=100, # Busca um número razoável de eventos
             singleEvents=True,
             orderBy="startTime"
        ).execute()
        events = events_result.get("items", [])

        if not events:
            logger.info("Nenhum evento encontrado para a próxima semana.")
            # Considera se quer enviar um email de "nada encontrado" ou apenas sair
            # send_email(f"Nenhum evento para {start_week_str} - {end_week_str}", "<body>Nenhum evento agendado encontrado para a próxima semana.</body>", EMAIL_RECIPIENT, EMAIL_SENDER, EMAIL_PASSWORD)
            exit(0)

        away_events_data = [] # Lista para guardar dados para o email

        # Processar Eventos
        for event in events:
            summary = event.get('summary', 'Sem Título')
            start_field = event.get('start')
            end_field = event.get('end')
            location = event.get("location")

            if not start_field or not end_field:
                logger.warning(f"Evento '{summary}' ignorado (sem data de início ou fim).")
                continue

            try:
                start_dt, start_is_all_day = parse_datetime_from_event(start_field)
                end_dt, end_is_all_day = parse_datetime_from_event(end_field)
            except Exception as parse_err:
                logger.error(f"Erro ao parsear data do evento '{summary}': {parse_err}")
                continue

            # Ajuste para duração e exibição de eventos 'all-day'
            if start_is_all_day and end_is_all_day:
                 # Google Calendar define 'end' para o dia *seguinte* em eventos all-day
                 # Para cálculo de duração e previsão, consideramos até o dia anterior
                 end_dt_adjusted = end_dt - datetime.timedelta(days=1)
                 if start_dt.date() == end_dt_adjusted.date(): # Evento de 1 dia inteiro
                     duration_str = "1 dia"
                     end_str = "" # Não mostra data final para evento de 1 dia
                 else: # Evento de múltiplos dias inteiros
                     duration = end_dt_adjusted.date() - start_dt.date() + datetime.timedelta(days=1)
                     duration_str = f"{duration.days} dias"
                     end_str = f"a {end_dt_adjusted.strftime('%d/%m')}"
                 start_str = start_dt.strftime('%d/%m')
                 event_end_date_for_forecast = end_dt_adjusted.date()

            else: # Evento com hora marcada
                 end_dt_adjusted = end_dt
                 duration = end_dt - start_dt
                 duration_str = str(duration).split('.')[0]
                 start_str = start_dt.strftime('%d/%m %H:%M')
                 end_str = end_dt.strftime('a %d/%m %H:%M') if end_dt.date() != start_dt.date() else f"às {end_dt.strftime('%H:%M')}"
                 event_end_date_for_forecast = end_dt.date()

            event_start_date = start_dt.date()


            is_away = False
            if location:
                location_lower = location.lower()
                if not any(keyword in location_lower for keyword in HOME_LOCATION_KEYWORDS):
                    is_away = True
                else:
                    logger.info(f"Evento '{summary}' em '{location}' ignorado (local da casa).")
            else:
                logger.info(f"Evento '{summary}' ignorado (sem local definido).")
                continue

            if is_away:
                logger.info(f"Evento encontrado fora: '{summary}' em '{location}'")
                event_info = {
                    "summary": summary,
                    "location": location,
                    "start_str": start_str,
                    "end_str": end_str, # Usando end_str formatado
                    "duration_str": duration_str, # Usando duration_str formatado
                    "forecast": None,
                    "forecast_limited": False
                }
                coords = get_coordinates(location, OWM_API_KEY)
                if coords:
                    lat, lon = coords
                    forecast_data = buscar_previsao_onecall(lat, lon, OWM_API_KEY)
                    if forecast_data and 'daily' in forecast_data:
                        daily_forecast_list = forecast_data.get('daily', [])
                        daily_summary = {}

                        # --- INÍCIO DO BLOCO MODIFICADO PARA MÉDIA E SENS. TÉRMICA ---
                        for daily_point in daily_forecast_list:
                            try:
                                ts = daily_point.get('dt')
                                if not ts: continue
                                forecast_date = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).date()

                                # Processar apenas se a data estiver dentro do período do evento
                                if event_start_date <= forecast_date <= event_end_date_for_forecast:
                                    temp_data = daily_point.get('temp', {})
                                    feels_like_data = daily_point.get('feels_like', {})

                                    min_temp = temp_data.get('min')
                                    max_temp = temp_data.get('max')
                                    feels_like_day = feels_like_data.get('day')

                                    avg_temp = 'N/A'
                                    if isinstance(min_temp, (int, float)) and isinstance(max_temp, (int, float)):
                                        avg_temp = (min_temp + max_temp) / 2
                                    elif isinstance(min_temp, (int, float)):
                                         avg_temp = min_temp
                                    elif isinstance(max_temp, (int, float)):
                                         avg_temp = max_temp

                                    feels_like_str = f"{feels_like_day:.1f}" if isinstance(feels_like_day, (int, float)) else 'N/A'

                                    condition = daily_point.get('weather', [{}])[0].get('description', 'N/A').capitalize()
                                    # summary_desc = daily_point.get('summary', '') # <<< LINHA REMOVIDA

                                    # Armazena os dados SEM o summary
                                    daily_summary[forecast_date] = {
                                        'avg': avg_temp,
                                        'feels_like': feels_like_str,
                                        'condition': condition
                                        # 'summary': summary_desc # <<< CHAVE REMOVIDA
                                    }
                            except Exception as e:
                                logger.warning(f"Erro processando ponto diário {ts}: {e}")
                        # --- FIM DO BLOCO MODIFICADO ---

                        if daily_summary:
                            event_info["forecast"] = daily_summary
                            sorted_dates = sorted(daily_summary.keys())
                            last_forecast_date = sorted_dates[-1] if sorted_dates else event_start_date

                            if event_end_date_for_forecast > last_forecast_date and (last_forecast_date - datetime.date.today()).days < 7:
                                 event_info["forecast_limited"] = True
                                 logger.warning(f"Previsão para '{summary}' pode estar limitada. Última data: {last_forecast_date.strftime('%d/%m')}, Fim evento: {event_end_date_for_forecast.strftime('%d/%m')}")
                        else: logger.warning(f"Nenhuma previsão diária encontrada para as datas do evento '{summary}'")
                    else: logger.warning(f"Não foi possível obter dados 'daily' da API OneCall para '{location}'")
                else: logger.warning(f"Não foi possível obter coordenadas para '{location}'")
                away_events_data.append(event_info)

        # --- Fim do Loop de Eventos ---

        # --- Enviar o Email ---
        if away_events_data:
            subject = f"Previsão do Tempo para Viagens ({start_week_str} - {end_week_str})"
            html_body = format_email_body_html(away_events_data, start_week_str, end_week_str)

            if html_body:
                 send_email(subject, html_body, EMAIL_RECIPIENT, EMAIL_SENDER, EMAIL_PASSWORD)
            else: # Isso não deve acontecer se away_events_data não for vazio, mas por segurança
                 logger.info("Corpo do email vazio inesperadamente, nenhum email enviado.")
        else:
            logger.info("Nenhum evento 'fora' encontrado para a próxima semana. Nenhum email enviado.")

    # --- Tratamento de Erros Finais ---
    except HttpError as error:
        logger.error(f"Ocorreu um erro na API Google Calendar: {error}")
        # Adicionar mais detalhes se for erro de autenticação
        if error.resp.status == 401:
             logger.error("Erro de autenticação com Google Calendar. Verifique/remova o token.json e tente novamente.")
        elif error.resp.status == 403:
             logger.error("Erro de permissão com Google Calendar. Verifique se a API está habilitada no Google Cloud Console e se as permissões (SCOPES) estão corretas.")

    except Exception as e:
         logger.error(f"Ocorreu um erro geral não tratado no processamento principal: {e}")
         import traceback
         traceback.print_exc() # Log completo para depuração

    logger.info("--- Script Agenda Forecast Concluído ---")

if __name__ == "__main__":
    main()
