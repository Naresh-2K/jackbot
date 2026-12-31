from datetime import datetime, time
import os
import subprocess
import sys
import time as t_mod
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv
from fyers_apiv3 import fyersModel
import pytz
import requests

# ==============================
# 🔐 CONFIGURATION & CREDENTIALS
# ==============================
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TOKEN_PATH = os.path.join(BASE_DIR, "token.txt")
SCANNER_PATH = os.path.join(BASE_DIR, "scanner.py")

load_dotenv(os.path.join(BASE_DIR, ".env"))

CLIENT_ID = os.getenv("CLIENT_ID")
SECRET_KEY = os.getenv("SECRET_KEY")
REDIRECT_URI = os.getenv("REDIRECT_URI", "http://127.0.0.1/")

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = os.getenv("CHAT_ID")

# Define IST timezone
IST = pytz.timezone("Asia/Kolkata")

# NSE Trading Holidays for 2026 (Capital Market Segment)
EXCHANGE_HOLIDAYS_2026 = {
    "2026-01-26",  # Republic Day
    "2026-03-03",  # Holi
    "2026-03-26",  # Shri Ram Navami
    "2026-03-31",  # Shri Mahavir Jayanti
    "2026-04-03",  # Good Friday
    "2026-04-14",  # Dr. Baba Saheb Ambedkar Jayanti
    "2026-05-01",  # Maharashtra Day
    "2026-05-28",  # Bakri Eid
    "2026-06-26",  # Moharram
    "2026-09-14",  # Ganesh Chaturthi
    "2026-10-02",  # Mahatma Gandhi Jayanti
    "2026-10-20",  # Dussehra
    "2026-11-10",  # Diwali-Balipratipada
    "2026-11-24",  # Prakash Gurpurb Sri Guru Nanak Dev
    "2026-12-25",  # Christmas
}


def validate_env():
  required = ["CLIENT_ID", "SECRET_KEY", "BOT_TOKEN", "CHAT_ID"]
  missing = [k for k in required if not os.getenv(k)]
  if missing:
    raise RuntimeError(f"Missing env vars: {', '.join(missing)}")


def send_telegram(msg):
  try:
    requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        data={"chat_id": CHAT_ID, "text": msg},
        timeout=5,
    )
  except Exception as e:
    print("❌ Telegram send failed:", e)


def get_market_status():
  """Checks market status for 8:00 AM to 3:30 PM IST window on trading days."""
  now_ist = datetime.now(IST)
  current_date_str = now_ist.strftime("%Y-%m-%d")
  current_time = now_ist.time()
  weekday = now_ist.weekday()  # 0 = Monday, 6 = Sunday

  # 1. Check if weekend
  if weekday >= 5:
    return "CLOSED", "Market is closed (Weekend)."

  # 2. Check if trading holiday
  if current_date_str in EXCHANGE_HOLIDAYS_2026:
    return "CLOSED", f"Market is closed (Trading Holiday: {current_date_str})."

  # Time bounds
  pre_market_start = time(8, 0)  # Window starts at 8:00 AM
  market_open = time(9, 0)
  market_close = time(15, 30)

  if current_time < pre_market_start:
    return "BEFORE_HOURS", "Before operating hours (Earlier than 08:00 AM IST)."
  elif pre_market_start <= current_time < market_open:
    return "PRE_MARKET", "Pre-market preparation window (08:00 AM - 09:00 AM IST)."
  elif market_open <= current_time <= market_close:
    return "LIVE", "Market is live."
  else:
    return "CLOSED", "Market has closed for the day (After 03:30 PM IST)."


def is_token_valid():
  if not os.path.exists(TOKEN_PATH):
    return False
  try:
    with open(TOKEN_PATH, "r", encoding="utf-8") as f:
      token = f.read().strip()
    if not token:
      return False
    fyers = fyersModel.FyersModel(
        client_id=CLIENT_ID, token=token, log_path=""
    )
    response = fyers.get_profile()
    return response.get("s") == "ok" or response.get("code") == 200
  except Exception as e:
    print(f"⚠️ Token validation check failed: {e}")
    return False


def authenticate_via_telegram():
  session_fyers = fyersModel.SessionModel(
      client_id=CLIENT_ID,
      secret_key=SECRET_KEY,
      redirect_uri=REDIRECT_URI,
      response_type="code",
      grant_type="authorization_code",
  )
  auth_url = session_fyers.generate_authcode()

  print("📤 Sending login URL to Telegram...")
  send_telegram(
      "🔐 **Fyers Daily Authentication Required**\n\n"
      "1. Open this link and log in:\n"
      f"{auth_url}\n\n"
      "2. After logging in, copy the **full redirected URL** and reply to this"
      " chat with it."
  )

  print("⏳ Waiting for you to reply with the redirect URL on Telegram...")

  http = requests.Session()
  last_update_id = None
  consecutive_errors = 0

  # Drain/seed offset so we don't re-read stale messages
  try:
    res = http.get(
        f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
        params={"timeout": 0},
        timeout=(10, 15),
    ).json()
    if res.get("ok") and res.get("result"):
      last_update_id = res["result"][-1]["update_id"]
  except Exception:
    pass

  while True:
    params = {"timeout": 30}
    if last_update_id is not None:
      params["offset"] = last_update_id + 1

    try:
      resp = http.get(
          f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
          params=params,
          timeout=(10, 45),
      )
      resp.raise_for_status()
      res = resp.json()
      consecutive_errors = 0

      if res.get("ok"):
        for upd in res.get("result", []):
          last_update_id = upd["update_id"]
          msg = upd.get("message") or upd.get("edited_message")
          if not msg:
            continue

          # Optional safety: ignore messages from other chats
          if CHAT_ID and str(msg.get("chat", {}).get("id")) != str(CHAT_ID):
            continue

          text = (msg.get("text") or "").strip()
          if not text:
            continue

          if "auth_code=" in text:
            parsed_url = urlparse(text)
            query_params = parse_qs(parsed_url.query)
            if "auth_code" in query_params:
              return query_params["auth_code"][0]
            return text.split("auth_code=", 1)[1].split("&", 1)[0]
          if len(text) > 20 and "=" not in text:
            return text

    except requests.exceptions.ReadTimeout:
      # Normal long-poll timeout when no message arrived; keep looping quietly
      continue
    except requests.exceptions.ConnectionError as e:
      consecutive_errors += 1
      print(f"⚠️ Polling connection reset ({consecutive_errors}): {e}")
      http.close()
      http = requests.Session()
      t_mod.sleep(min(30, 2**consecutive_errors))
    except Exception as e:
      consecutive_errors += 1
      print(f"⚠️ Polling error ({consecutive_errors}): {e}")
      t_mod.sleep(min(30, 2 * consecutive_errors))

def exchange_and_save_token(auth_code):
  session = fyersModel.SessionModel(
      client_id=CLIENT_ID,
      secret_key=SECRET_KEY,
      redirect_uri=REDIRECT_URI,
      response_type="code",
      grant_type="authorization_code",
  )
  session.set_token(auth_code)
  response = session.generate_token()
  print("Fyers generate_token response:", response)

  access_token = (
      response.get("access_token") if isinstance(response, dict) else None
  )
  if access_token:
    with open(TOKEN_PATH, "w", encoding="utf-8") as f:
      f.write(access_token.strip())
    return True

  send_telegram(f"❌ Token exchange failed: {response}")
  return False


def main():
  validate_env()

  status, reason = get_market_status()

  # 1. If market is closed or before 8:00 AM, print reason and exit cleanly
  if status in ["CLOSED", "BEFORE_HOURS"]:
    print(f"⏳ The market is not live: {reason}")
    print("🚪 Exiting program. Set your Task Scheduler to run at 08:00 AM.")
    sys.exit(0)

  # 2. Pre-Market Window (8:00 AM - 9:00 AM) -> Authenticate and wait for bell
  if status == "PRE_MARKET":
    print("🔔 Pre-market window active (08:00 - 09:00 AM). Checking token...")
    if not is_token_valid():
      print("🔑 Token expired or missing. Executing Telegram login routine...")
      auth_code = authenticate_via_telegram()
      if auth_code and exchange_and_save_token(auth_code):
        print("✅ Token saved successfully for today's session!")
        send_telegram("✅ Token generated and saved. Waiting for 9:00 AM...")

    print("⏳ System ready. Waiting for market open at 09:00 AM IST...")

    # Sleep until 9:00 AM arrives
    while True:
      current_status, _ = get_market_status()
      if current_status == "LIVE":
        break
      t_mod.sleep(15)

  # 3. Live Market Hours (09:00 AM - 03:30 PM) -> Run scanner.py
  if not is_token_valid():
    print("🔑 Token missing during live hours. Authenticating...")
    auth_code = authenticate_via_telegram()
    if not auth_code or not exchange_and_save_token(auth_code):
      print("❌ Authentication failed during live hours.")
      sys.exit(1)

  print("🚀 Market is live! Launching scanner.py...")
  send_telegram("🚀 Market is live. Scanner started.")

  process = subprocess.Popen(
      [sys.executable, SCANNER_PATH], cwd=BASE_DIR
  )

  # Monitor loop: Terminate scanner the moment market closes past 3:30 PM
  while process.poll() is None:
    current_status, _ = get_market_status()
    if current_status != "LIVE":
      print("🔔 Market closed (3:30 PM). Terminating scanner process...")
      send_telegram("🔔 Market has closed for the day. Stopping scanner.")
      process.terminate()
      try:
        process.wait(timeout=5)
      except Exception:
        process.kill()
      break
    t_mod.sleep(10)

  print("👋 Program finished execution for today.")
  sys.exit(0)


if __name__ == "__main__":
  main()
