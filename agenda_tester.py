#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Script Agenda+Clima v4.1 (Python)

Busca eventos da próxima semana na Google Agenda, filtra por local,
busca previsão diária via OWM e exibe resumo.
Requer autenticação Google e API Key OWM (via env var).
Imports corrigidos.
"""

# --- Imports Padrão ---
import datetime
import os.path
import logging
import requests
import json
import argparse
from pathlib import Path
import collections # Importado para Counter, pode ser removido se usar set/list apenas

# --- Imports Google API --- <<< ADICIONADOS/GARANTIDOS AQUI
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# Configuração básica de logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger()

# Escopo de leitura apenas
SCOPES = ["https://www.googleapis.com/auth/calendar.readonly"]

# Palavras-chave para identificar sua localização "casa" (lowercase)
HOME_LOCATION_KEYWORDS = ["sao carlos", "são carlos"]

# --- Funções Auxiliares ---

def parse_datetime_from_event(event_time_field):
    """Converte o campo 'date' ou 'dateTime' do evento em um objeto datetime."""
    # (Função da versão anterior - mantenha como está)
    time_str = event_time_field.get("dateTime", event_time_field.get("date"))
    is_all_day = 'T' not in time_str
    if not is_all_day:
        if time_str.endswith('Z'):
            return datetime.datetime.fromisoformat(time_str[:-1] + '+00:00'), is_all_day
        else:
            try: return datetime.datetime.fromisoformat(time_str), is_all_day
            except ValueError: return datetime.datetime.combine(datetime.date.fromisoformat(time_str.split('T')[0]), datetime.time.min), is_all_day
    else:
        return datetime.datetime.combine(datetime.date.fromisoformat(time_str), datetime.time.min), is_all_day

def buscar_previsao_5dias(localizacao_query, api_key):
    """Busca a previsão de 5 dias / 3 horas do OpenWeatherMap."""
    # (Função da versão anterior - mantenha como está)
    logger.info(f"Buscando previsão de 5 dias para: '{localizacao_query}'")
    params = { 'q': localizacao_query, 'appid': api_key, 'units': 'metric', 'lang': 'pt_br' }
    forecast_url = "https://api.openweathermap.org/data/2.5/forecast"
    try:
        response = requests.get(forecast_url, params=params, timeout=10)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.Timeout: logger.error(f"Timeout: {localizacao_query}"); return None
    except requests.exceptions.HTTPError as e:
        status = e.response.status_code
        msg = f"Erro HTTP {status}: {localizacao_query}"
        if status == 404: msg = f"Erro HTTP 404: Localização '{localizacao_query}' não encontrada pela API."
        elif status == 401: msg = f"Erro HTTP 401: Chave API inválida/não autorizada."
        logger.error(msg); return None
    except requests.exceptions.RequestException as e: logger.error(f"Erro Req: {localizacao_query}: {e}"); return None
    except Exception as e: logger.error(f"Erro Inesp. ao buscar previsão para '{localizacao_query}': {e}"); return None

# --- Função Principal ---
def main():
    """Autentica, busca eventos da próxima semana, filtra e busca previsão diária."""
    creds = None
    token_file = "token.json"
    credentials_file = "credentials.json" # Deve estar na mesma pasta

    # --- Bloco de Autenticação Google (Usa Credentials e InstalledAppFlow) ---
    if os.path.exists(token_file):
        try:
            creds = Credentials.from_authorized_user_file(token_file, SCOPES)
        except Exception as e:
             logging.warning(f"Não foi possível carregar {token_file}: {e}. Será necessário re-autenticar.") # Nome 'Credentials' agora existe

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as refresh_error:
                logging.error(f"Erro ao atualizar token: {refresh_error}"); creds = None
                try: os.remove(token_file)
                except OSError: pass
        # Se ainda não tem credencial, faz o fluxo de login
        if not creds:
             try:
                # Usa InstalledAppFlow (agora importado)
                flow = InstalledAppFlow.from_client_secrets_file(credentials_file, SCOPES)
                creds = flow.run_local_server(port=0)
             except FileNotFoundError:
                 logging.error(f"ERRO CRÍTICO: Arquivo '{credentials_file}' não encontrado.")
                 return
             except Exception as auth_error:
                 logging.error(f"Erro autenticação: {auth_error}")
                 return

        try:
            with open(token_file, "w") as token:
                token.write(creds.to_json())
            logging.info(f"Token salvo em {token_file}")
        except Exception as token_save_error:
             logging.error(f"Erro salvando token: {token_save_error}")

    if not creds:
         logging.error("Falha ao obter credenciais válidas.")
         return
    # --- Fim Bloco de Autenticação ---

    # --- Lê API Key do Clima ---
    OWM_API_KEY = os.environ.get("OWM_API_KEY")
    if not OWM_API_KEY:
        logger.error("ERRO CRÍTICO: Variável de ambiente OWM_API_KEY não definida.")
        return

    try:
        # --- Constrói Serviço Google Calendar (Usa build) ---
        service = build("calendar", "v3", credentials=creds)

        # --- Calcular Datas da Próxima Semana ---
        today = datetime.date.today()
        days_until_monday = (0 - today.weekday() + 7) % 7
        if days_until_monday == 0: days_until_monday = 7
        start_of_next_week = today + datetime.timedelta(days=days_until_monday)
        end_of_next_week = start_of_next_week + datetime.timedelta(days=6)
        time_min = datetime.datetime.combine(start_of_next_week, datetime.time.min).isoformat() + "Z"
        time_max = datetime.datetime.combine(end_of_next_week + datetime.timedelta(days=1), datetime.time.min).isoformat() + "Z"

        logging.info(f"Buscando eventos da próxima semana ({start_of_next_week.strftime('%d/%m')} a {end_of_next_week.strftime('%d/%m')})...")

        # --- Chamar a API Google Calendar (Usa HttpError) ---
        events_result = service.events().list(
                calendarId="primary", timeMin=time_min, timeMax=time_max,
                singleEvents=True, orderBy="startTime"
            ).execute()
        events = events_result.get("items", [])

        if not events:
            logging.info("Nenhum evento encontrado para a próxima semana.")
            return

        # --- Processar e Filtrar Eventos ---
        print("\n--- Relatório de Viagens Próxima Semana ---")
        found_away_event = False
        for event in events:
            summary = event.get('summary', 'Sem Título')
            start_field = event.get('start')
            end_field = event.get('end')
            location = event.get("location")

            if not start_field or not end_field: continue

            start_dt, start_is_all_day = parse_datetime_from_event(start_field)
            end_dt, end_is_all_day = parse_datetime_from_event(end_field)

            # Ajuste da string de duração (simplificado)
            duration = end_dt - start_dt
            duration_str = str(duration)

            start_str = start_dt.strftime('%d/%m %H:%M') if not start_is_all_day else start_dt.strftime('%d/%m (Dia todo)')
            end_str = end_dt.strftime('%d/%m %H:%M') if not end_is_all_day else end_dt.strftime('%d/%m (Dia todo)')

            is_away = False
            if location:
                location_lower = location.lower()
                if not any(keyword in location_lower for keyword in HOME_LOCATION_KEYWORDS):
                    is_away = True
            else:
                continue

            if is_away:
                found_away_event = True
                print(f"\n----------------------------------------")
                print(f"  Evento: {summary}")
                print(f"  Local: {location}")
                print(f"  Período: {start_str} a {end_str} (Duração Aprox.: {duration_str})")

                # --- Buscar e Processar Previsão do Tempo ---
                forecast_data = buscar_previsao_5dias(location, OWM_API_KEY)

                if forecast_data and 'list' in forecast_data:
                    print("  --- Previsão Diária para o Período (Próximos 5 dias da API) ---")
                    forecast_list = forecast_data.get('list', [])
                    daily_summary = {}

                    event_start_date = start_dt.date()
                    event_end_date = (end_dt - datetime.timedelta(days=1)).date() if end_is_all_day else end_dt.date()

                    for forecast_point in forecast_list:
                        try:
                            ts = forecast_point.get('dt')
                            if not ts: continue
                            forecast_dt_utc = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc)
                            forecast_date = forecast_dt_utc.date()

                            if event_start_date <= forecast_date <= event_end_date:
                                temp = forecast_point.get('main', {}).get('temp')
                                condition = forecast_point.get('weather', [{}])[0].get('description', 'N/A').capitalize()

                                if temp is not None:
                                    if forecast_date not in daily_summary:
                                        daily_summary[forecast_date] = {'temps': [], 'conditions': set()}
                                    daily_summary[forecast_date]['temps'].append(temp)
                                    daily_summary[forecast_date]['conditions'].add(condition)
                        except Exception as e:
                             logger.warning(f"Erro processando ponto da previsão {forecast_point.get('dt_txt', '')}: {e}")

                    if daily_summary:
                        sorted_dates = sorted(daily_summary.keys())
                        for date_key in sorted_dates:
                            if date_key > event_end_date: continue
                            day_data = daily_summary[date_key]
                            min_temp = min(day_data['temps'])
                            max_temp = max(day_data['temps'])
                            conditions_str = " / ".join(sorted(list(day_data['conditions'])))
                            print(f"    {date_key.strftime('%d/%m (%a)')}: Min {min_temp:.1f}°C / Máx {max_temp:.1f}°C, Condições: {conditions_str}")

                        last_forecast_date = sorted_dates[-1] if sorted_dates else event_start_date
                        # Compara datas diretamente
                        if event_end_date > last_forecast_date and (last_forecast_date - datetime.date.today()).days < 4 :
                             print("    (Nota: Previsão pode não cobrir todo o período do evento devido ao limite de 5 dias da API)")
                    else:
                         print("    -> Não há dados de previsão disponíveis da API para as datas do evento.")
                    print("  -----------------------------------------------------------------")
                else:
                    print("  -> Não foi possível obter a previsão do tempo detalhada para este local.")

        if not found_away_event:
            print("\nNenhum evento encontrado FORA de São Carlos com localização definida para a próxima semana.")

    except HttpError as error: # HttpError agora está definido
        logging.error(f"Ocorreu um erro na API Google Calendar: {error}")
    except Exception as e:
         logging.error(f"Ocorreu um erro geral: {e}")
         import traceback
         traceback.print_exc() # Mostra mais detalhes do erro

if __name__ == "__main__":
    main()
