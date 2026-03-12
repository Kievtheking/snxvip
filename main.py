#!/usr/bin/env python3
import os
import io
import json
import uuid
import html
import random
import logging
import threading
from pathlib import Path
from datetime import datetime, timedelta

import requests
import pandas as pd
import mplfinance as mpf
import matplotlib.pyplot as plt
from flask import Flask
from pytz import timezone
from apscheduler.schedulers.blocking import BlockingScheduler
from dotenv import load_dotenv

# ------------------------------------------------------------
# Keep alive para Replit
# ------------------------------------------------------------
app = Flask(__name__)

@app.route('/')
def home():
    return '🤖 VIP SEÑAL X activo!'


def keep_alive():
    port = int(os.getenv('PORT', 3000))
    threading.Thread(
        target=app.run,
        kwargs={'host': '0.0.0.0', 'port': port},
        daemon=True,
    ).start()


# ------------------------------------------------------------
# Configuración general
# ------------------------------------------------------------
load_dotenv()
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
TZ = timezone('America/Sao_Paulo')


def parse_csv_env(value: str) -> list[str]:
    return [item.strip() for item in (value or '').split(',') if item.strip()]


PRIMARY_TOKEN = os.getenv('TELEGRAM_TOKEN', '').strip()
PRIMARY_CHAT_ID = os.getenv('TELEGRAM_CHAT_ID', '').strip()
TOKENS = parse_csv_env(os.getenv('TELEGRAM_BOT_TOKENS', ''))
CHAT_IDS = parse_csv_env(os.getenv('TELEGRAM_CHAT_IDS', ''))

if TOKENS or CHAT_IDS:
    if not TOKENS or not CHAT_IDS or len(TOKENS) != len(CHAT_IDS):
        raise RuntimeError('TELEGRAM_BOT_TOKENS y TELEGRAM_CHAT_IDS deben tener la misma cantidad de elementos.')
    CHANNELS = list(zip(TOKENS, CHAT_IDS))
else:
    if not PRIMARY_TOKEN or not PRIMARY_CHAT_ID:
        raise RuntimeError('Configura TELEGRAM_TOKEN y TELEGRAM_CHAT_ID, o bien TELEGRAM_BOT_TOKENS y TELEGRAM_CHAT_IDS.')
    CHANNELS = [(PRIMARY_TOKEN, PRIMARY_CHAT_ID)]

EXPIRY = int(os.getenv('TRADE_EXPIRY', '5'))
SIGNAL_LINK_URL = os.getenv('SIGNAL_LINK_URL', 'https://senalesxclub.com/pocket50').strip()
BONUS_CODE = os.getenv('BONUS_CODE', '50START').strip()
WIN_STICKER = os.getenv('WIN_STICKER', 'sticker.webp').strip()
RESULT_PROVIDER = os.getenv('RESULT_PROVIDER', 'twelvedata').strip().lower()
TWELVE_DATA_API_KEY = os.getenv('TWELVE_DATA_API_KEY', '').strip()
TWELVE_DATA_API_BASE_URL = os.getenv('TWELVE_DATA_API_BASE_URL', 'https://api.twelvedata.com').strip().rstrip('/')
RESULT_FETCH_RETRIES = int(os.getenv('RESULT_FETCH_RETRIES', '4'))
RESULT_FETCH_RETRY_DELAY_SECONDS = int(os.getenv('RESULT_FETCH_RETRY_DELAY_SECONDS', '12'))
RESULT_PRICE_DELAY_SECONDS = int(os.getenv('RESULT_PRICE_DELAY_SECONDS', '5'))
SIGNAL_CHART_INTERVAL = os.getenv('SIGNAL_CHART_INTERVAL', '1min').strip()
SIGNAL_CHART_OUTPUTSIZE = int(os.getenv('SIGNAL_CHART_OUTPUTSIZE', '60'))
SCOREBOARD_BANNER = os.getenv('SCOREBOARD_BANNER', 'vip_scoreboard_banner.jpg').strip()
SCOREBOARD_STORAGE = os.getenv('SCOREBOARD_STORAGE', 'vip_results.json').strip()

if RESULT_PROVIDER == 'twelvedata' and not TWELVE_DATA_API_KEY:
    raise RuntimeError('Define TWELVE_DATA_API_KEY no .env para validar resultados y generar gráficos del VIP.')

# Horarios VIP en UTC-3
SIGNAL_SLOTS = [
    (0, 0), (0, 40), (1, 20), (2, 0),
    (9, 0), (9, 35), (10, 10), (10, 45), (11, 20),
    (14, 30), (14, 55), (15, 20), (15, 45), (16, 10), (16, 35), (17, 0),
    (20, 0), (20, 20), (20, 40), (21, 0), (21, 15), (21, 35), (21, 55),
]
SCOREBOARD_TIME = (22, 0)
PAIRS = ['EURUSD', 'EURJPY', 'GBPJPY', 'USDJPY', 'AUDCAD', 'EURCAD', 'AUDJPY']
TWELVE_DATA_SYMBOLS = {
    'EURUSD': 'EUR/USD',
    'EURJPY': 'EUR/JPY',
    'GBPJPY': 'GBP/JPY',
    'USDJPY': 'USD/JPY',
    'AUDCAD': 'AUD/CAD',
    'EURCAD': 'EUR/CAD',
    'AUDJPY': 'AUD/JPY',
}

scheduler = BlockingScheduler(timezone=TZ)
active_signals: dict[str, dict] = {}
scoreboard_lock = threading.Lock()


# ------------------------------------------------------------
# Utilidades Telegram
# ------------------------------------------------------------
def telegram_api_request(token: str, method: str, payload=None, files=None):
    url = f'https://api.telegram.org/bot{token}/{method}'
    try:
        if files:
            form_payload = {}
            for key, value in (payload or {}).items():
                if isinstance(value, (dict, list)):
                    form_payload[key] = json.dumps(value, ensure_ascii=False)
                else:
                    form_payload[key] = value
            resp = requests.post(url, data=form_payload, files=files, timeout=25)
        else:
            resp = requests.post(url, json=payload or {}, timeout=25)
        resp.raise_for_status()
        data = resp.json()
        if not data.get('ok'):
            raise RuntimeError(data.get('description', 'Telegram API error'))
        return data.get('result')
    except Exception as exc:
        logging.error(f'Falha em {method} para token final {token[-6:]}: {exc}')
        return None


def send_html_message(token: str, chat_id: str, text: str, reply_to_message_id: int | None = None):
    payload = {
        'chat_id': chat_id,
        'text': text,
        'parse_mode': 'HTML',
        'link_preview_options': {'is_disabled': True},
    }
    if reply_to_message_id is not None:
        payload['reply_parameters'] = {'message_id': reply_to_message_id}
    return telegram_api_request(token, 'sendMessage', payload=payload)


def send_photo_message(token: str, chat_id: str, photo_bytes: bytes, caption: str | None = None, reply_to_message_id: int | None = None):
    payload = {'chat_id': chat_id}
    if caption:
        payload['caption'] = caption
        payload['parse_mode'] = 'HTML'
    if reply_to_message_id is not None:
        payload['reply_parameters'] = {'message_id': reply_to_message_id}
    return telegram_api_request(
        token,
        'sendPhoto',
        payload=payload,
        files={'photo': ('vip_signal_chart.png', photo_bytes, 'image/png')},
    )


def send_win_sticker(token: str, chat_id: str, reply_to_message_id: int | None = None):
    if not WIN_STICKER:
        return None

    payload = {'chat_id': chat_id}
    if reply_to_message_id is not None:
        payload['reply_parameters'] = {'message_id': reply_to_message_id}

    sticker_path = Path(WIN_STICKER)
    if sticker_path.exists() and sticker_path.is_file():
        with sticker_path.open('rb') as sticker_file:
            return telegram_api_request(
                token,
                'sendSticker',
                payload=payload,
                files={'sticker': (sticker_path.name, sticker_file, 'application/octet-stream')},
            )

    payload['sticker'] = WIN_STICKER
    return telegram_api_request(token, 'sendSticker', payload=payload)


def send_broadcast_html(text: str, reply_to_by_channel: dict | None = None, send_sticker_first: bool = False):
    results = []
    for idx, (token, chat_id) in enumerate(CHANNELS):
        reply_to = reply_to_by_channel.get(idx) if reply_to_by_channel else None
        if send_sticker_first:
            send_win_sticker(token, chat_id, reply_to_message_id=reply_to)
        results.append(send_html_message(token, chat_id, text, reply_to_message_id=reply_to))
    return results


def send_broadcast_photo(photo_buffer, caption: str | None = None, reply_to_by_channel: dict | None = None):
    if photo_buffer is None:
        return []
    raw = photo_buffer.getvalue() if hasattr(photo_buffer, 'getvalue') else photo_buffer
    results = []
    for idx, (token, chat_id) in enumerate(CHANNELS):
        reply_to = reply_to_by_channel.get(idx) if reply_to_by_channel else None
        results.append(send_photo_message(token, chat_id, raw, caption=caption, reply_to_message_id=reply_to))
    return results


# ------------------------------------------------------------
# Persistencia del placar VIP
# ------------------------------------------------------------
def today_key(now_local: datetime | None = None) -> str:
    now_local = now_local or datetime.now(TZ)
    return now_local.strftime('%Y-%m-%d')


def load_scoreboard() -> dict:
    path = Path(SCOREBOARD_STORAGE)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception as exc:
        logging.error(f'[scoreboard] No fue posible leer {path}: {exc}')
        return {}


def save_scoreboard(data: dict):
    path = Path(SCOREBOARD_STORAGE)
    tmp_path = path.with_suffix(path.suffix + '.tmp')
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp_path.replace(path)


def ensure_day_stats(data: dict, day: str) -> dict:
    if day not in data:
        data[day] = {
            'signals_sent': 0,
            'win_directo': 0,
            'win_gale_1': 0,
            'win_gale_2': 0,
            'loss': 0,
        }
    return data[day]


def increment_stat(key: str, amount: int = 1, day: str | None = None):
    day = day or today_key()
    with scoreboard_lock:
        data = load_scoreboard()
        stats = ensure_day_stats(data, day)
        stats[key] = int(stats.get(key, 0)) + amount
        save_scoreboard(data)


def read_today_stats(day: str | None = None) -> dict:
    day = day or today_key()
    with scoreboard_lock:
        data = load_scoreboard()
        stats = ensure_day_stats(data, day)
        return dict(stats)


# ------------------------------------------------------------
# Datos de mercado: Twelve Data
# ------------------------------------------------------------
def fetch_twelvedata_rate(pair: str):
    symbol = TWELVE_DATA_SYMBOLS.get(pair)
    if not symbol:
        return None
    url = f'{TWELVE_DATA_API_BASE_URL}/exchange_rate'
    params = {'symbol': symbol, 'apikey': TWELVE_DATA_API_KEY}
    try:
        resp = requests.get(url, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict) and data.get('status') == 'error':
            raise RuntimeError(data.get('message', 'Twelve Data error'))
        rate = data.get('rate')
        return float(rate) if rate is not None else None
    except Exception as exc:
        logging.error(f'[fetch_twelvedata_rate] {pair}: {exc}')
        return None


def fetch_twelvedata_time_series(pair: str, interval: str | None = None, outputsize: int | None = None):
    symbol = TWELVE_DATA_SYMBOLS.get(pair)
    if not symbol:
        return None
    interval = interval or SIGNAL_CHART_INTERVAL
    outputsize = outputsize or SIGNAL_CHART_OUTPUTSIZE
    url = f'{TWELVE_DATA_API_BASE_URL}/time_series'
    params = {
        'symbol': symbol,
        'interval': interval,
        'outputsize': outputsize,
        'timezone': 'America/Sao_Paulo',
        'apikey': TWELVE_DATA_API_KEY,
    }
    try:
        resp = requests.get(url, params=params, timeout=20)
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict) and data.get('status') == 'error':
            raise RuntimeError(data.get('message', 'Twelve Data error'))

        values = data.get('values') or []
        if not values:
            return None

        df = pd.DataFrame(values)
        required_cols = ['datetime', 'open', 'high', 'low', 'close']
        if any(col not in df.columns for col in required_cols):
            return None

        for col in ['open', 'high', 'low', 'close']:
            df[col] = pd.to_numeric(df[col], errors='coerce')
        if 'volume' in df.columns:
            df['volume'] = pd.to_numeric(df['volume'], errors='coerce').fillna(0)
        else:
            df['volume'] = 0

        df['datetime'] = pd.to_datetime(df['datetime'], errors='coerce')
        df = df.dropna(subset=['datetime', 'open', 'high', 'low', 'close']).sort_values('datetime')
        if df.empty:
            return None
        return df.set_index('datetime')[['open', 'high', 'low', 'close', 'volume']]
    except Exception as exc:
        logging.error(f'[fetch_twelvedata_time_series] {pair}: {exc}')
        return None


# ------------------------------------------------------------
# Señales, gráfico y explicación técnica
# ------------------------------------------------------------
def choose_signal_from_market_data(pair: str, df: pd.DataFrame) -> tuple[str, str]:
    work = df.copy()
    work['ema9'] = work['close'].ewm(span=9, adjust=False).mean()
    work['ema21'] = work['close'].ewm(span=21, adjust=False).mean()
    work['slope'] = work['close'].diff().fillna(0)
    last = work.iloc[-1]
    prev = work.iloc[-2] if len(work) > 1 else last

    bullish = (
        last['ema9'] >= last['ema21']
        and (last['close'] >= last['ema9'] or last['close'] >= prev['close'])
        and work['slope'].tail(4).sum() >= 0
    )
    direction = 'COMPRA' if bullish else 'VENTA'
    emoji = '🟢' if direction == 'COMPRA' else '🔴'
    return direction, emoji


def build_signal_chart(df: pd.DataFrame, pair: str, direction: str):
    try:
        work = df.copy().tail(max(40, min(len(df), SIGNAL_CHART_OUTPUTSIZE)))
        work['EMA 9'] = work['close'].ewm(span=9, adjust=False).mean()
        work['EMA 21'] = work['close'].ewm(span=21, adjust=False).mean()

        market_colors = mpf.make_marketcolors(
            up='#00c853',
            down='#ff1744',
            wick={'up': '#00e676', 'down': '#ff5252'},
            edge={'up': '#00e676', 'down': '#ff5252'},
            volume='inherit',
        )
        style = mpf.make_mpf_style(
            base_mpf_style='nightclouds',
            base_mpl_style='dark_background',
            marketcolors=market_colors,
            facecolor='#0f1116',
            figcolor='#0f1116',
            gridcolor='#2a2f38',
            y_on_right=True,
        )
        addplots = [
            mpf.make_addplot(work['EMA 9'], width=1.0),
            mpf.make_addplot(work['EMA 21'], width=1.0),
        ]

        title = f'{pair} • SESGO {direction}'
        buf = io.BytesIO()
        mpf.plot(
            work[['open', 'high', 'low', 'close', 'volume']],
            type='candle',
            style=style,
            title=title,
            addplot=addplots,
            volume=False,
            tight_layout=True,
            datetime_format='%H:%M',
            xrotation=0,
            savefig=dict(fname=buf, format='png', dpi=130, bbox_inches='tight', pad_inches=0.2),
            returnfig=False,
        )
        buf.seek(0)
        plt.close('all')
        return buf
    except Exception as exc:
        logging.error(f'[build_signal_chart] {pair}: {exc}')
        plt.close('all')
        return None


def build_market_based_explanation(pair: str, direction: str, df: pd.DataFrame) -> str:
    work = df.copy()
    work['ema9'] = work['close'].ewm(span=9, adjust=False).mean()
    work['ema21'] = work['close'].ewm(span=21, adjust=False).mean()
    delta = work['close'].diff().fillna(0)
    gains = delta.clip(lower=0).rolling(14).mean()
    losses = (-delta.clip(upper=0)).rolling(14).mean().replace(0, 1e-9)
    rs = gains / losses
    work['rsi14'] = (100 - (100 / (1 + rs))).bfill().fillna(50)

    last = work.iloc[-1]
    prev = work.iloc[-2] if len(work) > 1 else last
    recent_high = float(work['high'].tail(12).max())
    recent_low = float(work['low'].tail(12).min())

    if direction == 'COMPRA':
        bias = 'alcista'
        trigger = 'por encima'
        momentum = 'comprador'
        structure = 'máximos y mínimos crecientes'
        continuation = 'continuación al alza'
    else:
        bias = 'bajista'
        trigger = 'por debajo'
        momentum = 'vendedor'
        structure = 'presión bajista con secuencia descendente'
        continuation = 'continuación a la baja'

    return (
        f'Explicación técnica para {pair}: '\
        f'Sesgo {bias} respaldado por EMA 9 en {last["ema9"]:.5f} y EMA 21 en {last["ema21"]:.5f}, '\
        f'con precio cerrando {trigger} de la media rápida. El RSI de 14 periodos marca {last["rsi14"]:.1f}, '\
        f'manteniendo un impulso {momentum}. En la estructura reciente observamos {structure}, '\
        f'mientras el rango inmediato entre {recent_low:.5f} y {recent_high:.5f} deja espacio para {continuation}. '\
        f'La vela más reciente cerró en {last["close"]:.5f} frente a {prev["close"]:.5f} de la anterior, '\
        f'lo que mantiene la lectura alineada con la dirección enviada.'
    )


def build_fallback_explanation(pair: str, direction: str) -> str:
    bias = 'alcista' if direction == 'COMPRA' else 'bajista'
    side = 'compra' if direction == 'COMPRA' else 'venta'
    return (
        f'Explicación técnica para {pair}: El contexto intradía mantiene una lectura {bias}, '\
        f'con estructura favoreciendo el lado de {side} y continuidad probable mientras el precio respete la zona operativa actual.'
    )


def build_signal_message(pair: str, direction: str, emoji: str, entry_local: str) -> str:
    return ''.join([
        f'<b>{html.escape(pair)} — {html.escape(direction)} {emoji}</b>\n',
        f'⏰ Entrada: <b>{html.escape(entry_local)}</b>\n\n',
        f'• Duración: {EXPIRY}min\n',
        f'• Zona horaria: UTC-3\n',
        f'• 2 Gale opcional\n\n',
        f'🔗 <a href="{html.escape(SIGNAL_LINK_URL, quote=True)}">Haz clic aquí para acceder rápidamente a la corredora</a> '\
        f'(Usa el código <b>{html.escape(BONUS_CODE)}</b>)',
    ])


def build_win_text(pair: str, stage: int) -> str:
    labels = {0: 'WIN DIRECTO', 1: 'WIN GALE 1', 2: 'WIN GALE 2'}
    return f'<b>✅{html.escape(pair)} {labels.get(stage, "WIN")}✅</b>'


def build_loss_text() -> str:
    return '💔 Perdimos esa, pero volveremos más fuertes en la próxima. 🙏'


# ------------------------------------------------------------
# Validación de resultados
# ------------------------------------------------------------
def schedule_entry_capture(signal_id: str, run_at: datetime):
    scheduler.add_job(
        lambda sid=signal_id: capture_entry_price(sid),
        'date',
        run_date=run_at,
        misfire_grace_time=90,
        coalesce=True,
        id=f'signal-entry-{signal_id}',
        replace_existing=True,
    )


def schedule_leg_evaluation(signal_id: str, stage: int, run_at: datetime):
    scheduler.add_job(
        lambda sid=signal_id, st=stage: resolve_signal_leg(sid, st),
        'date',
        run_date=run_at,
        misfire_grace_time=90,
        coalesce=True,
        id=f'signal-result-{signal_id}-{stage}',
        replace_existing=True,
    )


def capture_entry_price(signal_id: str, fetch_retry: int = 0):
    signal = active_signals.get(signal_id)
    if not signal:
        logging.warning(f'[capture_entry_price] señal {signal_id} no encontrada')
        return

    pair = signal['pair']
    entry_price = fetch_twelvedata_rate(pair)
    if entry_price is None:
        if fetch_retry + 1 < RESULT_FETCH_RETRIES:
            retry_at = datetime.now(TZ) + timedelta(seconds=RESULT_FETCH_RETRY_DELAY_SECONDS)
            scheduler.add_job(
                lambda sid=signal_id, fr=fetch_retry + 1: capture_entry_price(sid, fr),
                'date',
                run_date=retry_at,
                misfire_grace_time=60,
                coalesce=True,
            )
            logging.warning(f'[capture_entry_price] sin precio para {pair}; retry {fetch_retry + 1}')
            return

        text = (
            f'⚠️ <b>RESULTADO NO DISPONIBLE</b>\n'
            f'{html.escape(pair)} — {html.escape(signal["direction"])}\n'
            f'No fue posible capturar el precio de entrada con Twelve Data.'
        )
        send_broadcast_html(text, reply_to_by_channel=signal['reply_map'])
        active_signals.pop(signal_id, None)
        return

    signal['leg_entry_prices'][0] = entry_price
    first_result_at = signal['entry_dt'] + timedelta(minutes=EXPIRY, seconds=RESULT_PRICE_DELAY_SECONDS)
    schedule_leg_evaluation(signal_id, 0, first_result_at)
    logging.info(f'[capture_entry_price] {pair} entrada capturada en {entry_price}')


def resolve_signal_leg(signal_id: str, stage: int, fetch_retry: int = 0):
    signal = active_signals.get(signal_id)
    if not signal:
        logging.warning(f'[resolve_signal_leg] señal {signal_id} no encontrada')
        return

    pair = signal['pair']
    direction = signal['direction']
    entry_price = signal['leg_entry_prices'].get(stage)
    close_price = fetch_twelvedata_rate(pair)

    if entry_price is None or close_price is None:
        if fetch_retry + 1 < RESULT_FETCH_RETRIES:
            retry_at = datetime.now(TZ) + timedelta(seconds=RESULT_FETCH_RETRY_DELAY_SECONDS)
            scheduler.add_job(
                lambda sid=signal_id, st=stage, fr=fetch_retry + 1: resolve_signal_leg(sid, st, fr),
                'date',
                run_date=retry_at,
                misfire_grace_time=60,
                coalesce=True,
            )
            logging.warning(f'[resolve_signal_leg] sin precio para {pair} etapa {stage}; retry {fetch_retry + 1}')
            return

        text = (
            f'⚠️ <b>RESULTADO NO DISPONIBLE</b>\n'
            f'{html.escape(pair)} — {html.escape(direction)}\n'
            f'No fue posible confirmar el resultado con Twelve Data.'
        )
        send_broadcast_html(text, reply_to_by_channel=signal['reply_map'])
        active_signals.pop(signal_id, None)
        return

    if direction == 'COMPRA':
        is_win = close_price > entry_price
    else:
        is_win = close_price < entry_price

    if is_win:
        text = build_win_text(pair, stage)
        send_broadcast_html(text, reply_to_by_channel=signal['reply_map'], send_sticker_first=True)
        increment_stat({0: 'win_directo', 1: 'win_gale_1', 2: 'win_gale_2'}[stage])
        active_signals.pop(signal_id, None)
        return

    if stage < 2:
        next_stage = stage + 1
        signal['leg_entry_prices'][next_stage] = close_price
        next_leg_end = signal['entry_dt'] + timedelta(minutes=EXPIRY * (next_stage + 1), seconds=RESULT_PRICE_DELAY_SECONDS)
        schedule_leg_evaluation(signal_id, next_stage, next_leg_end)
        logging.info(f'[resolve_signal_leg] {pair} {direction} no ganó en etapa {stage}; esperando etapa {next_stage}')
        return

    send_broadcast_html(build_loss_text(), reply_to_by_channel=signal['reply_map'])
    increment_stat('loss')
    active_signals.pop(signal_id, None)


# ------------------------------------------------------------
# Placar VIP de las 22:00
# ------------------------------------------------------------
def build_scoreboard_caption(stats: dict, day_str: str) -> str:
    sent = int(stats.get('signals_sent', 0))
    direct = int(stats.get('win_directo', 0))
    gale1 = int(stats.get('win_gale_1', 0))
    gale2 = int(stats.get('win_gale_2', 0))
    loss = int(stats.get('loss', 0))
    resolved = direct + gale1 + gale2 + loss
    pending = max(sent - resolved, 0)
    hit_rate = ((direct + gale1 + gale2) / resolved * 100) if resolved else 0.0

    return (
        '🏆 <b>PLACAR OFICIAL VIP SEÑAL X</b>\n\n'
        f'📅 Fecha: <b>{html.escape(day_str)}</b>\n'
        '━━━━━━━━━━━━━━━━━━━━\n'
        f'📡 Señales emitidas: <b>{sent}</b>\n'
        f'⏳ Pendientes por cerrar: <b>{pending}</b>\n'
        f'✅ WIN DIRECTO: <b>{direct}</b>\n'
        f'🔥 WIN GALE 1: <b>{gale1}</b>\n'
        f'⚡ WIN GALE 2: <b>{gale2}</b>\n'
        f'💔 LOSS: <b>{loss}</b>\n'
        '━━━━━━━━━━━━━━━━━━━━\n'
        f'🎯 Efectividad sobre resultados cerrados: <b>{hit_rate:.2f}%</b>\n\n'
        '🧠 Balance actualizado hasta este momento. '
        'Seguimos firmes, con disciplina y enfoque, en busca de más aciertos. 🚀'
    )


def send_daily_scoreboard():
    now_local = datetime.now(TZ)
    day = today_key(now_local)
    stats = read_today_stats(day)
    caption = build_scoreboard_caption(stats, day)

    banner_path = Path(SCOREBOARD_BANNER)
    if banner_path.exists() and banner_path.is_file():
        try:
            raw = banner_path.read_bytes()
            send_broadcast_photo(raw, caption=caption)
            logging.info(f'[scoreboard] placar enviado con banner para {day}')
            return
        except Exception as exc:
            logging.error(f'[scoreboard] fallo al enviar banner {banner_path}: {exc}')

    send_broadcast_html(caption)
    logging.info(f'[scoreboard] placar enviado en texto para {day}')


# ------------------------------------------------------------
# Generación del señal VIP
# ------------------------------------------------------------
def gen_signal():
    now_local = datetime.now(TZ)
    pair = None
    chart_df = None

    shuffled_pairs = PAIRS[:]
    random.shuffle(shuffled_pairs)
    for candidate in shuffled_pairs:
        df = fetch_twelvedata_time_series(candidate)
        if df is not None and len(df) >= 25:
            pair = candidate
            chart_df = df
            break

    if pair is None:
        pair = random.choice(PAIRS)
        direction = random.choice(['COMPRA', 'VENTA'])
        emoji = '🟢' if direction == 'COMPRA' else '🔴'
    else:
        direction, emoji = choose_signal_from_market_data(pair, chart_df)

    entry_dt = now_local + timedelta(minutes=10)
    entry_local = entry_dt.strftime('%H:%M')
    signal_text = build_signal_message(pair, direction, emoji, entry_local)

    sent_messages = send_broadcast_html(signal_text)
    reply_map = {}
    for idx, result in enumerate(sent_messages):
        if result and 'message_id' in result:
            reply_map[idx] = result['message_id']

    increment_stat('signals_sent')
    logging.info(f'[signal] enviado {pair} {direction} a las {now_local.strftime("%H:%M")}')

    if chart_df is not None:
        chart_buffer = build_signal_chart(chart_df, pair, direction)
        if chart_buffer is not None:
            send_broadcast_photo(
                chart_buffer,
                caption=f'📊 <b>{pair}</b> • Confirmación visual del setup {direction.lower()}',
                reply_to_by_channel=reply_map,
            )

    explanation = build_market_based_explanation(pair, direction, chart_df) if chart_df is not None else build_fallback_explanation(pair, direction)
    scheduler.add_job(
        lambda text=explanation, replies=reply_map: send_broadcast_html(text, reply_to_by_channel=replies),
        'date',
        run_date=now_local + timedelta(minutes=3),
        misfire_grace_time=60,
        coalesce=True,
    )

    signal_id = uuid.uuid4().hex
    active_signals[signal_id] = {
        'pair': pair,
        'direction': direction,
        'entry_dt': entry_dt,
        'reply_map': reply_map,
        'leg_entry_prices': {},
    }

    if RESULT_PROVIDER == 'twelvedata' and TWELVE_DATA_API_KEY:
        schedule_entry_capture(signal_id, entry_dt)
    else:
        logging.info('[signal] validación automática desactivada.')


# ------------------------------------------------------------
# Arranque
# ------------------------------------------------------------
def configure_scheduler():
    for hour, minute in SIGNAL_SLOTS:
        scheduler.add_job(
            gen_signal,
            'cron',
            hour=hour,
            minute=minute,
            misfire_grace_time=120,
            coalesce=True,
            id=f'signal-slot-{hour:02d}-{minute:02d}',
            replace_existing=True,
        )

    score_hour, score_minute = SCOREBOARD_TIME
    scheduler.add_job(
        send_daily_scoreboard,
        'cron',
        hour=score_hour,
        minute=score_minute,
        misfire_grace_time=120,
        coalesce=True,
        id='vip-daily-scoreboard',
        replace_existing=True,
    )

    slot_labels = ', '.join(f'{h:02d}:{m:02d}' for h, m in SIGNAL_SLOTS)
    logging.info(f'Señales VIP programadas en UTC-3: {slot_labels}')
    logging.info(f'Placar VIP programado diariamente a las {score_hour:02d}:{score_minute:02d} UTC-3')


if __name__ == '__main__':
    keep_alive()
    configure_scheduler()
    scheduler.start()
