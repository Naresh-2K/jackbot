from fyers_apiv3 import fyersModel
import datetime
import time
import requests

# ==============================
# 🔐 CREDENTIALS
# ==============================
client_id = "ZU83F7JOUF-100"

with open("token.txt", "r") as f:
    access_token = f.read().strip()

import os
from dotenv import load_dotenv

load_dotenv()

CLIENT_ID = os.getenv("CLIENT_ID")
SECRET_KEY = os.getenv("SECRET_KEY")
REDIRECT_URI = os.getenv("REDIRECT_URI", "http://127.0.0.1/")

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")


fyers = fyersModel.FyersModel(client_id=client_id, token=access_token)

# ============================== TOTP_SECRET = "7PPCSNZ35X6XRBLVRMQASCP2Z4A4UKBG"
# 🔁 GLOBALS
# ==============================
BOT_RUNNING = True
LAST_UPDATE_ID = None

ANALYZING_SENT = False
JACKPOT_STRIKES = []

EXPIRY_OVERRIDE = None
WAITING_SELECTION = False

NETWORK_DOWN = False
DEBUG = True

# ==============================
# 📊 INDEX CONFIG (FIXED)
# ==============================
INDICES = [
    # NSE
    {"name": "NIFTY", "symbol": "NSE:NIFTY50-INDEX", "step": 50, "opt": "NIFTY", "exch": "NSE"},
    {"name": "BANKNIFTY", "symbol": "NSE:NIFTYBANK-INDEX", "step": 100, "opt": "BANKNIFTY", "exch": "NSE"},
    {"name": "FINNIFTY", "symbol": "NSE:NIFTYFIN-INDEX", "step": 50, "opt": "FINNIFTY", "exch": "NSE"},
    {"name": "MIDCPNIFTY", "symbol": "NSE:MIDCPNIFTY-INDEX", "step": 25, "opt": "MIDCPNIFTY", "exch": "NSE"},
    {"name": "NIFTYNXT50", "symbol": "NSE:NIFTYNXT50-INDEX", "step": 50, "opt": "NIFTYNXT50", "exch": "NSE"},

    # BSE
    {"name": "SENSEX", "symbol": "BSE:SENSEX-INDEX", "step": 100, "opt": "SENSEX", "exch": "BSE"},
    {"name": "BANKEX", "symbol": "BSE:BANKEX-INDEX", "step": 100, "opt": "BANKEX", "exch": "BSE"},
]

# ==============================
# 📩 TELEGRAM
# ==============================
def send_telegram(msg):
    global NETWORK_DOWN
    try:
        requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            data={"chat_id": CHAT_ID, "text": msg},
            timeout=5
        )
    except:
        if not NETWORK_DOWN:
            NETWORK_DOWN = True
            print("🔴 Network Down")

# ==============================
# 📥 TELEGRAM COMMANDS
# ==============================
def check_telegram_commands():
    global LAST_UPDATE_ID, BOT_RUNNING
    global EXPIRY_OVERRIDE, WAITING_SELECTION

    try:
        res = requests.get(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
            params={"offset": LAST_UPDATE_ID + 1 if LAST_UPDATE_ID else None},
            timeout=5
        ).json()
    except:
        return

    if not res.get("ok"):
        return

    for upd in res["result"]:
        LAST_UPDATE_ID = upd["update_id"]

        if "message" not in upd:
            continue

        text = upd["message"].get("text", "").upper()

        if text == "STOP":
            BOT_RUNNING = False
            send_telegram("⛔ Bot stopped")

        elif text == "START":
            BOT_RUNNING = True
            send_telegram("🚀 Bot started")

        elif text == "CHANGE":
            WAITING_SELECTION = True
            send_telegram("Select expiry:\nNSE\nBSE")

        elif WAITING_SELECTION:
            if text in ["NSE", "BSE"]:
                EXPIRY_OVERRIDE = text
                WAITING_SELECTION = False
                send_telegram(f"✅ Switched to {text}")

# ==============================
# 📊 SPOT
# ==============================
def get_spot(symbol):
    try:
        res = fyers.quotes({"symbols": symbol})
        data = res.get("d", [])
        return data[0].get("v", {}).get("lp")
    except:
        return None

# ==============================
# 🎯 ATM + STRIKES
# ==============================
def get_atm(price, step):
    return round(price / step) * step

def generate_strikes(atm, step):
    return [atm - step, atm, atm + step]  # PRO DEBUG RANGE

# ==============================
# 📅 EXPIRY MODE
# ==============================
def is_last_weekday(day):
    today = datetime.date.today()
    next_week = today + datetime.timedelta(days=7)
    return today.weekday() == day and next_week.month != today.month

def wait_for_next_5min():
    now = datetime.datetime.now()
    seconds = now.minute % 5 * 60 + now.second
    wait = 300 - seconds
    time.sleep(wait)

def get_expiry_mode():
    if EXPIRY_OVERRIDE:
        return EXPIRY_OVERRIDE

    wd = datetime.date.today().weekday()

    # Tuesday -> NSE
    if wd == 1:
        return "NSE"

    # Friday -> BSE
    if wd == 4:
        return "BSE"

    return None

# ==============================
# 🏷️ OPTION SYMBOL
# ==============================
def get_option_symbol(opt, strike, typ, exch):
    year = datetime.date.today().strftime("%y")
    month = datetime.date.today().strftime("%b").upper()
    return f"{exch}:{opt}{year}{month}{strike}{typ}"
# ==============================
# 🔥 SIGNAL
# ==============================
def check_signal(symbol):
    global JACKPOT_STRIKES

    today = datetime.date.today().strftime("%Y-%m-%d")

    data = {
        "symbol": symbol,
        "resolution": "5",
        "date_format": "1",
        "range_from": today,
        "range_to": today,
        "cont_flag": "1"
    }

    try:
        res = fyers.history(data)
    except:
        return

    if not res or res.get("s") != "ok":
        return

    candles = res.get("candles")
    if not candles or len(candles) < 6:
        return

    last = candles[-2]

    ts = last[0]
    candle_time = datetime.datetime.fromtimestamp(ts).strftime("%H:%M")

    last = candles[-2]   # closed candle

    timestamp = last[0]
    candle_time = datetime.datetime.fromtimestamp(timestamp).strftime("%H:%M")

    o, c, v = last[1], last[4], last[5]

    if o < 10:
        return

    avg_vol = sum([x[5] for x in candles[-6:-1]]) / 5
    change = ((c - o) / o) * 100

    if DEBUG:
        if change >= 100:
            icon = "⚡"
        elif change >= 50:
            icon = "🟡"
        else:
            icon = "🟢" if c > o else "🔴"

        print(
            f"{icon} {candle_time} | {symbol.split(':')[1]} | "
            f"O:{round(o,2)} "
            f"C:{round(c,2)} "
            f"Δ:{round(change,2)}% "
            f"Vol:{int(v)}"
            )

# 🚀 JACK DETECTION
    if c > o and change >= 100 and v >= 1.5 * avg_vol:

        msg = (
            f"⚡ {candle_time} | {symbol} | "
            f"{round(change,2)}% | Vol:{int(v)}"
        )

        # ✅ store for final alert
        if msg not in JACKPOT_STRIKES:
            JACKPOT_STRIKES.append(msg)

        # ✅ OPTIONAL: instant alert (recommended)
            send_telegram(f"🚀 JACK FOUND\n{msg}")        
        
# ==============================
# 🚀 START
# ==============================
send_telegram("🚀 Bot Started")

# ==============================
# 🔁 MAIN LOOP (FIXED)
# ==============================
# ⏱️ Wait for first proper 5-min candle
wait_for_next_5min()

while True:
    try:
        check_telegram_commands()

        # 🛑 Network handling
        if NETWORK_DOWN:
            time.sleep(5)
            continue

        # 🛑 Bot stopped
        if not BOT_RUNNING:
            time.sleep(5)
            continue

        # 🎯 Get expiry mode ONCE
        mode = get_expiry_mode()

        if not mode:
            time.sleep(60)
            continue

        print(f"🧭 Mode detected: {mode}")

        # ✅ FILTER indices properly
        filtered_indices = []

        for cfg in INDICES:
            if "BSE" in mode and cfg["exch"] == "BSE":
                filtered_indices.append(cfg)
            elif "NSE" in mode and cfg["exch"] == "NSE":
                filtered_indices.append(cfg)

        # 🔍 Send analyzing message only once
        if not ANALYZING_SENT:
            send_telegram(f"🔍 Scanning {mode} indices...")
            print(f"\n🔍 Scanning {mode} indices...\n")
            ANALYZING_SENT = True

        # 🧠 Clear previous results
        JACKPOT_STRIKES.clear()

        # 📊 Scan ONLY filtered indices
        for cfg in filtered_indices:

            spot = get_spot(cfg["symbol"])
            if not spot:
                continue

            atm = get_atm(spot, cfg["step"])

            print(f"\n📊 {cfg['name']} | Spot: {round(spot,2)} | ATM: {atm}")

            for strike in generate_strikes(atm, cfg["step"]):
                for typ in ["CE", "PE"]:
                    symbol = get_option_symbol(cfg["opt"], strike, typ, cfg["exch"])
                    check_signal(symbol)

        # 🚀 Send results if found
        if JACKPOT_STRIKES:
            msg = "🚀 JACKS FOUND (last 5-min candle)\n\n" + "\n".join(JACKPOT_STRIKES)
            send_telegram(msg)
            print("\n" + msg + "\n")
            break

        # 🔴 Market close
        if datetime.datetime.now().time() >= datetime.time(15, 30):
            send_telegram("❌ Jack not found (Market Closed)")
            print("❌ Jack not found (Market Closed)")
            break

        # ⏱️ Wait for next candle
        print("⏱ Waiting for next 5-min candle...\n")
        wait_for_next_5min()
        time.sleep(2)

    except Exception as e:
        print("❌ Error:", e)

        # 📡 Network recovery
        if not NETWORK_DOWN:
            NETWORK_DOWN = True
            send_telegram("🔴 Network error! Bot paused...")

        while True:
            try:
                fyers.quotes({"symbols": "NSE:NIFTY50-INDEX"})
                NETWORK_DOWN = False
                send_telegram("🟢 Network restored! Bot resumed")
                break
            except:
                time.sleep(5)
