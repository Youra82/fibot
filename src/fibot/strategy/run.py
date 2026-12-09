# src/fibot/strategy/run.py
# FiBot — Strategy Entry Point

import os
import sys
import json
import logging
import argparse
import time
from logging.handlers import RotatingFileHandler

import ccxt

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.append(os.path.join(PROJECT_ROOT, 'src'))

from fibot.utils.papier import echtgeld_aktiv, startkapital


def _lade_settings() -> dict:
    try:
        with open(os.path.join(PROJECT_ROOT, 'settings.json'), 'r', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


# Papiermodus vor dem Import des trade_managers festlegen (dessen Tracker-Ordner haengt davon ab).
# master_runner setzt FIBOT_PAPIER; beim Handstart entscheidet settings.json "echtgeld".
SETTINGS = _lade_settings()
if os.environ.get('FIBOT_PAPIER') not in ('0', '1'):
    os.environ['FIBOT_PAPIER'] = '0' if echtgeld_aktiv(SETTINGS) else '1'
PAPIER = os.environ['FIBOT_PAPIER'] == '1'
# Zwilling (master_runner, settings.json echtgeld.zwilling): Papierlauf neben dem Echtgeld-Lauf -> ohne Telegram,
# eigene Logdatei, damit sich die Logs der beiden Laeufe nicht mischen
ZWILLING = PAPIER and os.environ.get('FIBOT_ZWILLING') == '1'
PAPIER_KONTO = os.path.join(PROJECT_ROOT, 'artifacts', 'papier', 'konto.json')

from fibot.utils.exchange import Exchange, PapierExchange
from fibot.utils.telegram import send_message
from fibot.utils.trade_manager import full_trade_cycle
from fibot.utils.guardian import guardian_decorator


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
def setup_logging(symbol: str, timeframe: str) -> logging.Logger:
    safe = f"{symbol.replace('/', '').replace(':', '')}_{timeframe}"
    log_dir = os.path.join(PROJECT_ROOT, 'logs')
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, f'fibot_{safe}{"_zwilling" if ZWILLING else ""}.log')

    logger_name = f'fibot_{safe}'
    logger = logging.getLogger(logger_name)
    if not logger.handlers:
        logger.setLevel(logging.INFO)
        fh = RotatingFileHandler(log_file, maxBytes=5*1024*1024, backupCount=3)
        fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
        logger.addHandler(fh)
        ch = logging.StreamHandler()
        ch.setFormatter(logging.Formatter(
            f'%(asctime)s [fibot/{safe}] %(levelname)s: %(message)s', datefmt='%H:%M:%S'))
        logger.addHandler(ch)
        logger.propagate = False
    return logger


# ---------------------------------------------------------------------------
# Config loader
# ---------------------------------------------------------------------------
def load_config(symbol: str, timeframe: str) -> dict:
    configs_dir = os.path.join(PROJECT_ROOT, 'src', 'fibot', 'strategy', 'configs')
    safe = f"{symbol.replace('/', '').replace(':', '')}_{timeframe}"
    config_path = os.path.join(configs_dir, f"config_{safe}_fib.json")

    if not os.path.exists(config_path):
        raise FileNotFoundError(
            f"Config nicht gefunden: {config_path}\n"
            f"Bitte erstelle die Datei oder führe run_pipeline.sh aus.")

    with open(config_path, 'r') as f:
        config = json.load(f)

    required = ['market', 'strategy', 'risk']
    for key in required:
        if key not in config:
            raise ValueError(f"Config unvollständig: '{key}' fehlt in {config_path}")

    return config


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="FiBot — Fibonacci Trading Bot")
    parser.add_argument('--symbol',    required=True,  help="Handelspaar (z.B. BTC/USDT:USDT)")
    parser.add_argument('--timeframe', required=True,  help="Zeitrahmen (z.B. 4h)")
    args = parser.parse_args()

    symbol    = args.symbol
    timeframe = args.timeframe
    logger    = setup_logging(symbol, timeframe)

    try:
        params  = load_config(symbol, timeframe)
        secrets_path = os.path.join(PROJECT_ROOT, 'secret.json')
        if PAPIER and not os.path.exists(secrets_path):
            secrets = {}                      # Papier braucht keine Schluessel (Telegram dann aus)
        else:
            with open(secrets_path, 'r') as f:
                secrets = json.load(f)

        accounts      = secrets.get('fibot', [])
        if isinstance(accounts, dict):
            accounts = [accounts]
        telegram_cfg  = {} if ZWILLING else secrets.get('telegram', {})
        if PAPIER:
            accounts = [{'name': 'PAPIER'}]   # ein gemeinsames Papierkonto, nie eine echte Order

        if not accounts:
            logger.critical("Kein 'fibot'-Account in secret.json gefunden.")
            sys.exit(1)

    except FileNotFoundError as e:
        logger.critical(f"Datei nicht gefunden: {e}")
        sys.exit(1)
    except ValueError as e:
        logger.critical(f"Config-Fehler: {e}")
        sys.exit(1)
    except Exception as e:
        logger.critical(f"Initialisierungsfehler: {e}", exc_info=True)
        sys.exit(1)

    guarded_cycle = guardian_decorator(full_trade_cycle)

    for account in accounts:
        account_name = account.get('name', 'Standard')
        logger.info(f"Starte FiBot für {symbol} ({timeframe}) | Account: {account_name}")
        try:
            if PAPIER:
                exchange = PapierExchange(PAPIER_KONTO, startkapital(SETTINGS, 100.0))
            else:
                exchange = Exchange(account)
            guarded_cycle(exchange, params, telegram_cfg, logger)
        except ccxt.AuthenticationError:
            logger.critical("Authentifizierungsfehler! API-Keys prüfen.")
            sys.exit(1)

    logger.info(f">>> FiBot Lauf abgeschlossen: {symbol} ({timeframe}) <<<")


if __name__ == "__main__":
    main()
