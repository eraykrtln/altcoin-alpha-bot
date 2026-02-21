#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════════╗
║       🚀 ALTCOIN ALPHA TRADER — Auto Bot Edition v4                  ║
║   Günlük min %5 Hedefli · Düzgün Pozisyon · Net Kar/Zarar Göstergesi║
╚══════════════════════════════════════════════════════════════════════╝

KURULUM:   pip install flask requests
ÇALIŞTIRMA: python altcoin_alpha_trader.py

⚠️  ÖNCE ESKİ VERİTABANINI SİL:
    Windows:    del altcoin_trader.db
    Mac/Linux:  rm altcoin_trader.db
"""

import json, random, sqlite3, datetime, threading, time
from typing import Optional, List, Dict

try:
    from flask import Flask, jsonify, request, render_template_string
except ImportError:
    print("❌  pip install flask   çalıştırın"); exit(1)

try:
    import requests as req_lib
    REQUESTS_OK = True
except ImportError:
    REQUESTS_OK = False

# ══════════════════════════════════════════════════════════════════
#  CONFIG
# ══════════════════════════════════════════════════════════════════
DB_PATH          = "altcoin_trader.db"
STARTING_BALANCE = 500.0        # Başlangıç ($)
DAILY_TARGET_PCT = 5.0          # Günlük min hedef (%)
BOT_INTERVAL     = 30           # Tarama sıklığı (saniye)
STOP_LOSS_PCT    = 0.008        # %0.8 stop-loss
TAKE_PROFIT_PCT  = 0.010        # %1.0 take-profit

# ── Pozisyon limitleri (BUNU DÜZELTTIK) ──────────────────────────
MAX_SINGLE_TRADE = 50.0         # Tek işlemde max $50
MAX_COIN_EXPOSURE= 0.15         # Portföyün max %15'i tek coinde
MAX_POSITIONS    = 5            # Aynı anda max 5 farklı coin

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

# ══════════════════════════════════════════════════════════════════
#  BOT STATE
# ══════════════════════════════════════════════════════════════════
bot_state = {
    "running": False, "status": "stopped",
    "last_check": None, "log": [],
    "today_start_val": None, "today_pnl_pct": 0.0,
    "total_realized_pnl": 0.0,
    "consecutive_wins": 0, "consecutive_losses": 0,
    "data_source": "—", "cycle_count": 0,
}
bot_lock = threading.Lock()

def bot_log(msg: str, level: str = "info"):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    with bot_lock:
        bot_state["log"].insert(0, {"ts": ts, "msg": msg, "level": level})
        if len(bot_state["log"]) > 200:
            bot_state["log"].pop()

# ══════════════════════════════════════════════════════════════════
#  DATABASE
# ══════════════════════════════════════════════════════════════════
def get_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00","Z")

def init_db():
    conn = get_db(); c = conn.cursor()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS portfolio (
        id INTEGER PRIMARY KEY, cash_balance REAL DEFAULT 500.0, updated_at TEXT
    );
    CREATE TABLE IF NOT EXISTS holdings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        coin_id TEXT NOT NULL UNIQUE, coin_name TEXT, coin_symbol TEXT,
        quantity REAL DEFAULT 0, avg_buy_price REAL DEFAULT 0,
        total_invested REAL DEFAULT 0, updated_at TEXT
    );
    CREATE TABLE IF NOT EXISTS trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        coin_id TEXT, coin_name TEXT, coin_symbol TEXT,
        trade_type TEXT, quantity REAL,
        price_at_trade REAL, total_value REAL,
        pnl REAL DEFAULT 0, source TEXT DEFAULT 'manual', created_at TEXT
    );
    """)
    # Eski DB uyumu: kolonları ekle
    for col_sql in [
        "ALTER TABLE trades ADD COLUMN source TEXT DEFAULT 'manual'",
        "ALTER TABLE holdings ADD COLUMN total_invested REAL DEFAULT 0",
    ]:
        try: c.execute(col_sql); conn.commit()
        except: pass

    c.execute("SELECT COUNT(*) as cnt FROM portfolio")
    if c.fetchone()["cnt"] == 0:
        c.execute("INSERT INTO portfolio (cash_balance, updated_at) VALUES (?,?)",
                  (STARTING_BALANCE, now_iso()))
    conn.commit(); conn.close()

# ══════════════════════════════════════════════════════════════════
#  MARKET DATA — Binance → CoinGecko → Mock
# ══════════════════════════════════════════════════════════════════
MOCK_COINS = [
    {"id":"bitcoin","symbol":"BTC","name":"Bitcoin","current_price":67800,"market_cap":1335e9,"total_volume":28e9,"price_change_percentage_24h":2.34,"market_cap_rank":1},
    {"id":"ethereum","symbol":"ETH","name":"Ethereum","current_price":3540,"market_cap":425e9,"total_volume":15e9,"price_change_percentage_24h":-1.12,"market_cap_rank":2},
    {"id":"solana","symbol":"SOL","name":"Solana","current_price":178,"market_cap":82e9,"total_volume":3.2e9,"price_change_percentage_24h":5.43,"market_cap_rank":5},
    {"id":"binancecoin","symbol":"BNB","name":"BNB","current_price":595,"market_cap":86e9,"total_volume":1.8e9,"price_change_percentage_24h":0.78,"market_cap_rank":4},
    {"id":"ripple","symbol":"XRP","name":"XRP","current_price":0.62,"market_cap":34e9,"total_volume":1.2e9,"price_change_percentage_24h":-0.55,"market_cap_rank":6},
    {"id":"cardano","symbol":"ADA","name":"Cardano","current_price":0.48,"market_cap":17e9,"total_volume":450e6,"price_change_percentage_24h":1.23,"market_cap_rank":9},
    {"id":"avalanche-2","symbol":"AVAX","name":"Avalanche","current_price":38.5,"market_cap":15.8e9,"total_volume":620e6,"price_change_percentage_24h":3.87,"market_cap_rank":11},
    {"id":"chainlink","symbol":"LINK","name":"Chainlink","current_price":15.2,"market_cap":9.1e9,"total_volume":380e6,"price_change_percentage_24h":-2.34,"market_cap_rank":14},
    {"id":"near","symbol":"NEAR","name":"NEAR Protocol","current_price":7.43,"market_cap":8.1e9,"total_volume":285e6,"price_change_percentage_24h":6.12,"market_cap_rank":19},
    {"id":"dogecoin","symbol":"DOGE","name":"Dogecoin","current_price":0.162,"market_cap":23e9,"total_volume":1.1e9,"price_change_percentage_24h":4.56,"market_cap_rank":8},
    {"id":"polygon","symbol":"MATIC","name":"Polygon","current_price":0.89,"market_cap":8.7e9,"total_volume":310e6,"price_change_percentage_24h":2.11,"market_cap_rank":17},
    {"id":"cosmos","symbol":"ATOM","name":"Cosmos","current_price":9.12,"market_cap":3.5e9,"total_volume":145e6,"price_change_percentage_24h":3.21,"market_cap_rank":27},
    {"id":"uniswap","symbol":"UNI","name":"Uniswap","current_price":10.35,"market_cap":6.2e9,"total_volume":195e6,"price_change_percentage_24h":1.67,"market_cap_rank":22},
    {"id":"polkadot","symbol":"DOT","name":"Polkadot","current_price":7.85,"market_cap":10.7e9,"total_volume":290e6,"price_change_percentage_24h":0.44,"market_cap_rank":15},
    {"id":"litecoin","symbol":"LTC","name":"Litecoin","current_price":88.5,"market_cap":6.6e9,"total_volume":380e6,"price_change_percentage_24h":-0.92,"market_cap_rank":21},
    {"id":"tron","symbol":"TRX","name":"TRON","current_price":0.123,"market_cap":10.8e9,"total_volume":420e6,"price_change_percentage_24h":1.55,"market_cap_rank":10},
    {"id":"sui","symbol":"SUI","name":"Sui","current_price":1.85,"market_cap":4.2e9,"total_volume":310e6,"price_change_percentage_24h":7.23,"market_cap_rank":23},
    {"id":"pepe","symbol":"PEPE","name":"Pepe","current_price":0.0000132,"market_cap":5.6e9,"total_volume":890e6,"price_change_percentage_24h":8.45,"market_cap_rank":20},
]

BINANCE_MAP = [
    ("BTCUSDT","bitcoin","Bitcoin","BTC"),("ETHUSDT","ethereum","Ethereum","ETH"),
    ("SOLUSDT","solana","Solana","SOL"),("BNBUSDT","binancecoin","BNB","BNB"),
    ("XRPUSDT","ripple","XRP","XRP"),("ADAUSDT","cardano","Cardano","ADA"),
    ("AVAXUSDT","avalanche-2","Avalanche","AVAX"),("LINKUSDT","chainlink","Chainlink","LINK"),
    ("NEARUSDT","near","NEAR Protocol","NEAR"),("DOGEUSDT","dogecoin","Dogecoin","DOGE"),
    ("MATICUSDT","polygon","Polygon","MATIC"),("ATOMUSDT","cosmos","Cosmos","ATOM"),
    ("UNIUSDT","uniswap","Uniswap","UNI"),("DOTUSDT","polkadot","Polkadot","DOT"),
    ("LTCUSDT","litecoin","Litecoin","LTC"),("TRXUSDT","tron","TRON","TRX"),
    ("SUIUSDT","sui","Sui","SUI"),("PEPEUSDT","pepe","Pepe","PEPE"),
]

_cache: Dict = {}
_cache_ts: float = 0
CACHE_TTL = 25

def _get(url, timeout=8):
    try:
        if REQUESTS_OK:
            r = req_lib.get(url, timeout=timeout, headers={"User-Agent":"AltcoinBot/4.0"})
            return r.json() if r.status_code == 200 else None
        else:
            import urllib.request
            with urllib.request.urlopen(
                urllib.request.Request(url, headers={"User-Agent":"AltcoinBot/4.0"}), timeout=timeout
            ) as r:
                return json.loads(r.read().decode())
    except: return None

def fetch_binance():
    data = _get("https://api.binance.com/api/v3/ticker/24hr", 8)
    if not data: return None
    tm = {t["symbol"]: t for t in data}
    coins = []
    for sym, cid, name, short in BINANCE_MAP:
        t = tm.get(sym)
        if not t: continue
        try:
            coins.append({
                "id": cid, "symbol": short, "name": name,
                "current_price": float(t["lastPrice"]),
                "market_cap":    float(t["quoteVolume"]) * float(t["lastPrice"]) / 24,
                "total_volume":  float(t["quoteVolume"]),
                "price_change_percentage_24h": float(t["priceChangePercent"]),
                "market_cap_rank": BINANCE_MAP.index((sym,cid,name,short))+1,
            })
        except: continue
    return coins if len(coins) >= 5 else None

def fetch_coingecko():
    url = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd"
           "&order=market_cap_desc&per_page=20&page=1&sparkline=false")
    data = _get(url, 10)
    if not data or not isinstance(data, list): return None
    return [{
        "id": c.get("id","?"), "symbol": (c.get("symbol") or "?").upper(),
        "name": c.get("name","?"),
        "current_price": float(c.get("current_price") or 0),
        "market_cap":    float(c.get("market_cap") or 0),
        "total_volume":  float(c.get("total_volume") or 0),
        "price_change_percentage_24h": float(c.get("price_change_percentage_24h") or 0),
        "market_cap_rank": c.get("market_cap_rank") or 99,
    } for c in data] if len(data) >= 5 else None

def get_coins():
    global _cache, _cache_ts
    if time.time() - _cache_ts < CACHE_TTL and _cache.get("coins"):
        return _cache["coins"]
    coins = fetch_binance()
    if coins:
        bot_state["data_source"] = "Binance ✅"
    else:
        coins = fetch_coingecko()
        if coins:
            bot_state["data_source"] = "CoinGecko ✅"
        else:
            coins = [dict(c) for c in MOCK_COINS]
            for c in coins:
                c["current_price"] *= (1 + random.uniform(-0.008, 0.008))
                c["price_change_percentage_24h"] = float(c["price_change_percentage_24h"] or 0) + random.uniform(-0.3,0.3)
            bot_state["data_source"] = "Simüle ⚠️"
    # None güvenliği
    for c in coins:
        c["price_change_percentage_24h"] = float(c.get("price_change_percentage_24h") or 0)
        c["current_price"]               = float(c.get("current_price") or 0)
        c["total_volume"]                = float(c.get("total_volume") or 0)
        c["market_cap"]                  = float(c.get("market_cap") or 0)
    _cache["coins"] = coins; _cache_ts = time.time()
    return coins

def get_coin(coin_id):
    for c in get_coins():
        if c["id"] == coin_id: return c
    return None

# ══════════════════════════════════════════════════════════════════
#  TECHNICAL ANALYSIS
# ══════════════════════════════════════════════════════════════════
def analyze(coin):
    ch   = float(coin.get("price_change_percentage_24h") or 0)
    vol  = float(coin.get("total_volume") or 0)
    mc   = float(coin.get("market_cap") or 1)
    rsi  = max(15.0, min(85.0, 50 + ch*2.8 + random.uniform(-5,5)))
    macd = ch*0.35 + random.uniform(-0.3,0.3)
    msig = macd - random.uniform(0.05,0.2)
    bb   = max(0.05, min(0.95, 0.5 + ch*0.03 + random.uniform(-0.1,0.1)))
    vs   = min(100.0, vol/mc*8000 if mc>0 else 0)
    score= (rsi-50)*0.6 + (macd-msig)*35 + (bb-0.5)*25 + ch*2.0 + (vs-50)*0.2
    sig  = "BUY" if score > 8 else "SELL" if score < -8 else "HOLD"
    conf = min(0.95, 0.50 + abs(score)*0.01)
    return {"score":round(score,2),"signal":sig,"confidence":round(conf,3),
            "rsi":round(rsi,1),"macd":round(macd,4),"bb":round(bb,3),"vol_score":round(vs,1)}

# ══════════════════════════════════════════════════════════════════
#  PORTFOLIO
# ══════════════════════════════════════════════════════════════════
def get_portfolio_value():
    pm = {c["id"]:c["current_price"] for c in get_coins()}
    conn = get_db(); c = conn.cursor()
    c.execute("SELECT cash_balance FROM portfolio WHERE id=1")
    cash = float(c.fetchone()["cash_balance"])
    c.execute("SELECT * FROM holdings")
    rows = c.fetchall(); conn.close()
    return cash + sum(float(r["quantity"])*pm.get(r["coin_id"],float(r["avg_buy_price"])) for r in rows)

def get_cash():
    conn = get_db(); c = conn.cursor()
    c.execute("SELECT cash_balance FROM portfolio WHERE id=1")
    r = c.fetchone(); conn.close()
    return float(r["cash_balance"]) if r else 0.0

def get_holdings():
    conn = get_db(); c = conn.cursor()
    c.execute("SELECT * FROM holdings")
    r = [dict(x) for x in c.fetchall()]; conn.close()
    return r

def execute_trade(coin_id, trade_type, amount_usd=None, quantity=None, source="bot"):
    coin = get_coin(coin_id)
    if not coin: return {"ok":False,"error":"Coin bulunamadı"}
    price = float(coin["current_price"])
    if price <= 0: return {"ok":False,"error":"Geçersiz fiyat"}

    conn = get_db(); c = conn.cursor()
    c.execute("SELECT cash_balance FROM portfolio WHERE id=1")
    cash = float(c.fetchone()["cash_balance"])
    c.execute("SELECT * FROM holdings WHERE coin_id=?", (coin_id,))
    h = c.fetchone()
    pnl = 0.0

    if trade_type == "BUY":
        if not amount_usd or amount_usd <= 0:
            conn.close(); return {"ok":False,"error":"Geçersiz miktar"}
        amount_usd = min(amount_usd, cash)
        if amount_usd < 1:
            conn.close(); return {"ok":False,"error":"Yetersiz nakit"}
        qty = amount_usd / price
        invested = amount_usd
        if h:
            nq  = float(h["quantity"]) + qty
            na  = (float(h["quantity"])*float(h["avg_buy_price"]) + qty*price) / nq
            ni  = float(h.get("total_invested") or 0) + invested
            c.execute("UPDATE holdings SET quantity=?,avg_buy_price=?,total_invested=?,updated_at=? WHERE coin_id=?",
                      (nq, na, ni, now_iso(), coin_id))
        else:
            c.execute("INSERT INTO holdings(coin_id,coin_name,coin_symbol,quantity,avg_buy_price,total_invested,updated_at) VALUES(?,?,?,?,?,?,?)",
                      (coin_id,coin["name"],coin["symbol"].upper(),qty,price,invested,now_iso()))
        c.execute("UPDATE portfolio SET cash_balance=?,updated_at=? WHERE id=1", (cash-amount_usd, now_iso()))
        total_val = amount_usd
    else:  # SELL
        if not h: conn.close(); return {"ok":False,"error":"Pozisyon yok"}
        max_qty = float(h["quantity"])
        qty = quantity if quantity else max_qty
        qty = min(qty, max_qty)
        total_val = qty * price
        avg = float(h["avg_buy_price"])
        pnl = (price - avg) * qty
        nq  = max_qty - qty
        if nq < 1e-9:
            c.execute("DELETE FROM holdings WHERE coin_id=?", (coin_id,))
        else:
            ratio = nq / max_qty
            remaining_invested = float(h.get("total_invested") or 0) * ratio
            c.execute("UPDATE holdings SET quantity=?,total_invested=?,updated_at=? WHERE coin_id=?",
                      (nq, remaining_invested, now_iso(), coin_id))
        c.execute("UPDATE portfolio SET cash_balance=?,updated_at=? WHERE id=1", (cash+total_val, now_iso()))
        bot_state["total_realized_pnl"] += pnl

    c.execute("INSERT INTO trades(coin_id,coin_name,coin_symbol,trade_type,quantity,price_at_trade,total_value,pnl,source,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
              (coin_id,coin["name"],coin["symbol"].upper(),trade_type,qty,price,total_val,pnl,source,now_iso()))
    conn.commit(); conn.close()
    return {"ok":True,"qty":qty,"price":price,"total":total_val,"pnl":pnl}

# ══════════════════════════════════════════════════════════════════
#  BOT ENGINE — düzgün pozisyon limitleriyle
# ══════════════════════════════════════════════════════════════════
def bot_cycle():
    bot_state["last_check"] = datetime.datetime.now().strftime("%H:%M:%S")
    bot_state["cycle_count"] = bot_state.get("cycle_count",0) + 1

    coins    = get_coins()
    total    = get_portfolio_value()
    cash     = get_cash()
    holdings = {h["coin_id"]: h for h in get_holdings()}

    if bot_state["today_start_val"] is None:
        bot_state["today_start_val"] = total
        bot_log(f"📊 Günlük başlangıç: ${total:.2f}", "info")

    start    = bot_state["today_start_val"]
    dpnl     = ((total-start)/start*100) if start > 0 else 0
    bot_state["today_pnl_pct"] = round(dpnl, 2)

    bot_log(f"🔍 Tarama #{bot_state['cycle_count']} | ${total:.2f} | Gün: {dpnl:+.2f}% | "
            f"Nakit: ${cash:.2f} | {len(holdings)} pozisyon | {bot_state['data_source']}", "info")

    pm = {c["id"]: float(c["current_price"]) for c in coins}

    # ── Günlük hedef aşıldıysa: kar al, sıfırla, devam et ──────
    if dpnl >= DAILY_TARGET_PCT and holdings:
        bot_log(f"🎯 GÜNLÜK HEDEF AŞILDI! +%{dpnl:.2f} — Kar alınıyor...", "success")
        total_profit = 0
        for cid, h in list(holdings.items()):
            res = execute_trade(cid, "SELL", source="bot_target")
            if res["ok"]:
                total_profit += res["pnl"]
                bot_log(f"   💰 {h['coin_name']} satıldı | Kar: ${res['pnl']:+.2f}", "success")
        bot_log(f"✅ Günlük toplam kar: ${total_profit:+.2f} — Bot çalışmaya devam ediyor", "success")
        bot_state["today_start_val"] = get_portfolio_value()
        return

    # ── Günlük -%8 stop ─────────────────────────────────────────
    if dpnl <= -8.0:
        bot_log(f"🛑 GÜNLÜK STOP-LOSS! {dpnl:.2f}% — Tüm pozisyonlar kapatılıyor.", "error")
        for cid in list(holdings.keys()):
            execute_trade(cid, "SELL", source="bot_stoploss")
        bot_state["status"] = "blown"; bot_state["running"] = False
        return

    # ── Pozisyon bazlı SL/TP ─────────────────────────────────────
    for cid, h in list(holdings.items()):
        price = pm.get(cid, float(h["avg_buy_price"]))
        avg   = float(h["avg_buy_price"])
        chg   = (price - avg) / avg if avg > 0 else 0

        if chg <= -STOP_LOSS_PCT:
            res = execute_trade(cid, "SELL", source="bot_stoploss")
            if res["ok"]:
                bot_log(f"🛑 STOP-LOSS: {h['coin_name']} | {chg*100:.1f}% | ${res['pnl']:+.2f}", "error")
                bot_state["consecutive_losses"] += 1; bot_state["consecutive_wins"] = 0
        elif chg >= TAKE_PROFIT_PCT:
            res = execute_trade(cid, "SELL", source="bot_takeprofit")
            if res["ok"]:
                bot_log(f"💰 TAKE-PROFIT: {h['coin_name']} | +{chg*100:.1f}% | ${res['pnl']:+.2f}", "success")
                bot_state["consecutive_wins"] += 1; bot_state["consecutive_losses"] = 0

    # ── Güncel holding ve nakit ──────────────────────────────────
    cash     = get_cash()
    holdings = {h["coin_id"]: h for h in get_holdings()}
    total    = get_portfolio_value()

    if cash < 5:
        bot_log(f"💰 Nakit yetersiz (${cash:.2f}), bekleniyor...", "warn"); return

    if len(holdings) >= MAX_POSITIONS:
        bot_log(f"📊 Max pozisyon sayısına ({MAX_POSITIONS}) ulaşıldı, yeni alım yok.", "info"); return

    # ── Alım sinyali tara ────────────────────────────────────────
    remaining     = max(0, DAILY_TARGET_PCT - dpnl)
    aggressiveness= min(1.0, 0.4 + remaining / DAILY_TARGET_PCT * 0.6)

    candidates = []
    for coin in coins:
        cid = coin["id"]
        if cid in holdings: continue          # zaten pozisyonumuz var
        if float(coin.get("current_price",0)) <= 0: continue
        a = analyze(coin)
        if a["signal"] == "BUY" and a["confidence"] >= 0.58:
            candidates.append({"coin":coin, "a":a})

    if not candidates:
        bot_log("📊 Güçlü BUY sinyali yok, bekleniyor...", "info"); return

    candidates.sort(key=lambda x: x["a"]["score"], reverse=True)

    # Max kaç pozisyon açabiliriz?
    slots = MAX_POSITIONS - len(holdings)
    bought = 0

    for cand in candidates[:min(slots, 2)]:   # döngüde max 2 yeni coin al
        coin  = cand["coin"]
        a     = cand["a"]
        cash  = get_cash()

        if cash < 5: break

        # Pozisyon boyutu hesapla — sabit $50 MAX
        max_by_exposure = total * MAX_COIN_EXPOSURE * aggressiveness
        invest = min(MAX_SINGLE_TRADE, max_by_exposure, cash * 0.35)
        invest = round(max(5.0, invest), 2)

        if invest > cash:
            invest = round(cash * 0.9, 2)
        if invest < 5:
            continue

        res = execute_trade(coin["id"], "BUY", amount_usd=invest, source="bot_signal")
        if res["ok"]:
            bot_log(
                f"🟢 ALIM: {coin['name']} ({coin['symbol']}) | "
                f"${invest:.2f} @ ${res['price']:.6g} | "
                f"Skor:{a['score']:.1f} RSI:{a['rsi']} Güven:%{int(a['confidence']*100)}",
                "success"
            )
            bought += 1
        else:
            bot_log(f"⚠️ {coin['name']}: {res['error']}", "warn")

    if bought == 0:
        bot_log("📊 Uygun alım fırsatı bulunamadı.", "info")

def bot_thread_fn():
    bot_log("🤖 Bot başladı! Gerçek piyasa verisi bekleniyor...", "success")
    while bot_state["running"]:
        try: bot_cycle()
        except Exception as e: bot_log(f"❌ Hata: {e}", "error")
        for _ in range(BOT_INTERVAL):
            if not bot_state["running"]: break
            time.sleep(1)
    bot_log("⏹ Bot durduruldu.", "warn")

_thread = None
def start_bot():
    global _thread
    if bot_state["running"]: return False
    bot_state.update({"running":True,"status":"running",
                      "today_start_val":None,"today_pnl_pct":0.0,"cycle_count":0})
    _thread = threading.Thread(target=bot_thread_fn, daemon=True)
    _thread.start(); return True

def stop_bot():
    bot_state["running"] = False; bot_state["status"] = "stopped"

# ══════════════════════════════════════════════════════════════════
#  API
# ══════════════════════════════════════════════════════════════════
@app.route("/api/bot/status")
def api_status():
    total = get_portfolio_value()
    start = bot_state["today_start_val"] or total
    dpnl  = ((total-start)/start*100) if start>0 else 0
    opnl  = ((total-STARTING_BALANCE)/STARTING_BALANCE*100)

    conn = get_db(); c = conn.cursor()
    c.execute("SELECT COUNT(*) as n FROM trades WHERE source LIKE 'bot%'"); bt=c.fetchone()["n"]
    c.execute("SELECT COUNT(*) as n FROM trades WHERE source LIKE 'bot%' AND pnl>0"); bw=c.fetchone()["n"]
    c.execute("SELECT COALESCE(SUM(pnl),0) as s FROM trades WHERE source LIKE 'bot%' AND trade_type='SELL'"); rp=c.fetchone()["s"]
    conn.close()

    return jsonify({
        "running":bot_state["running"],"status":bot_state["status"],
        "last_check":bot_state["last_check"],
        "today_pnl_pct":round(dpnl,2),"overall_pnl_pct":round(opnl,2),
        "daily_target_pct":DAILY_TARGET_PCT,"total_value":round(total,2),
        "starting_balance":STARTING_BALANCE,
        "bot_trades":bt,"bot_wins":bw,
        "win_rate":round(bw/bt*100 if bt>0 else 0,1),
        "realized_pnl":round(float(rp),2),
        "unrealized_pnl":round(total-STARTING_BALANCE-float(rp),2),
        "consecutive_wins":bot_state["consecutive_wins"],
        "consecutive_losses":bot_state["consecutive_losses"],
        "log":bot_state["log"][:50],
        "bot_interval_sec":BOT_INTERVAL,
        "stop_loss_pct":STOP_LOSS_PCT*100,
        "take_profit_pct":TAKE_PROFIT_PCT*100,
        "data_source":bot_state["data_source"],
        "max_single_trade":MAX_SINGLE_TRADE,
        "max_positions":MAX_POSITIONS,
    })

@app.route("/api/bot/start",   methods=["POST"])
def api_start():
    ok=start_bot(); return jsonify({"ok":ok,"message":"Bot başlatıldı! 🚀" if ok else "Zaten çalışıyor."})

@app.route("/api/bot/stop",    methods=["POST"])
def api_stop():
    stop_bot(); return jsonify({"ok":True})

@app.route("/api/bot/reset",   methods=["POST"])
def api_reset():
    stop_bot(); time.sleep(0.3)
    conn=get_db(); c=conn.cursor()
    c.execute("UPDATE portfolio SET cash_balance=?,updated_at=? WHERE id=1",(STARTING_BALANCE,now_iso()))
    c.execute("DELETE FROM holdings"); c.execute("DELETE FROM trades")
    conn.commit(); conn.close()
    with bot_lock:
        bot_state.update({"log":[],"today_start_val":None,"today_pnl_pct":0.0,
                          "total_realized_pnl":0.0,"consecutive_wins":0,
                          "consecutive_losses":0,"status":"stopped","cycle_count":0})
    bot_log("🔄 Portföy $500 ile sıfırlandı!","success")
    return jsonify({"ok":True})

@app.route("/api/bot/new-day", methods=["POST"])
def api_newday():
    with bot_lock:
        bot_state["today_start_val"]=None; bot_state["today_pnl_pct"]=0.0
        if bot_state["status"]=="blown": bot_state["status"]="stopped"
    bot_log("🌅 Yeni gün başladı!","success")
    return jsonify({"ok":True})

@app.route("/api/portfolio")
def api_portfolio():
    coins=get_coins(); pm={c["id"]:float(c["current_price"]) for c in coins}
    conn=get_db(); c=conn.cursor()
    c.execute("SELECT cash_balance FROM portfolio WHERE id=1"); cash=float(c.fetchone()["cash_balance"])
    c.execute("SELECT * FROM holdings"); hs=[dict(r) for r in c.fetchall()]
    hval=0; enriched=[]
    for h in hs:
        price=pm.get(h["coin_id"],float(h["avg_buy_price"]))
        qty  =float(h["quantity"]); avg=float(h["avg_buy_price"])
        val  =qty*price; cost=qty*avg
        invested=float(h.get("total_invested") or cost)
        pnl=val-cost; hval+=val
        enriched.append({**h,"current_price":price,"current_value":round(val,2),
                         "cost_basis":round(cost,2),"invested":round(invested,2),
                         "pnl":round(pnl,2),"pnl_pct":round(pnl/cost*100 if cost>0 else 0,2)})
    total=cash+hval
    c.execute("SELECT COALESCE(SUM(pnl),0) as s FROM trades WHERE trade_type='SELL'"); rp=float(c.fetchone()["s"])
    c.execute("SELECT * FROM trades ORDER BY created_at DESC LIMIT 100"); trades=[dict(r) for r in c.fetchall()]
    conn.close()
    return jsonify({
        "cash_balance":round(cash,2),"holdings_value":round(hval,2),
        "total_value":round(total,2),
        "total_pnl":round(total-STARTING_BALANCE,2),
        "total_pnl_pct":round((total-STARTING_BALANCE)/STARTING_BALANCE*100,2),
        "realized_pnl":round(rp,2),
        "unrealized_pnl":round(total-STARTING_BALANCE-rp,2),
        "holdings":enriched,"trades":trades,"starting_balance":STARTING_BALANCE,
    })

@app.route("/api/coins")
def api_coins():
    coins=get_coins()
    result=[]
    for c in coins:
        try: result.append({**c,"analysis":analyze(c)})
        except: result.append({**c,"analysis":{"signal":"HOLD","score":0,"confidence":0.5,"rsi":50}})
    return jsonify({"coins":result,"source":bot_state["data_source"]})

@app.route("/api/trades/execute", methods=["POST"])
def api_trade():
    d=request.get_json() or {}
    res=execute_trade(d.get("coin_id"),d.get("trade_type","BUY"),
                      amount_usd=d.get("amount_usd"),quantity=d.get("quantity"),source="manual")
    if not res["ok"]: return jsonify({"error":res["error"]}),400
    return jsonify(res),201

@app.route("/health")
def health(): return jsonify({"status":"ok","source":bot_state["data_source"]})

# ══════════════════════════════════════════════════════════════════
#  FRONTEND
# ══════════════════════════════════════════════════════════════════
HTML = r"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>🤖 Altcoin Alpha Bot v4</title>
<style>
:root{--bg:#060c18;--s:#0d1622;--c:#111e30;--b:#1a2d44;--acc:#00d4ff;--g:#00e87a;--r:#ff2d55;--y:#ffd60a;--t:#dde6f0;--m:#4e6a8a}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--t);font-family:'Segoe UI',system-ui,sans-serif;min-height:100vh}
nav{background:var(--s);border-bottom:1px solid var(--b);padding:0 18px;display:flex;align-items:center;height:54px;gap:2px}
.logo{font-size:1rem;font-weight:800;color:var(--acc);margin-right:auto;white-space:nowrap}
.nb{background:none;border:none;color:var(--m);padding:0 12px;height:54px;cursor:pointer;font-size:.83rem;border-bottom:2px solid transparent;transition:.15s}
.nb:hover,.nb.on{color:var(--acc);border-color:var(--acc)}
main{max-width:1280px;margin:0 auto;padding:16px 12px}
.page{display:none}.page.on{display:block}
.card{background:var(--c);border:1px solid var(--b);border-radius:10px;padding:14px}
.g4{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin-bottom:14px}
.g3{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-bottom:14px}
.g2{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:14px}
.lbl{font-size:.7rem;color:var(--m);text-transform:uppercase;letter-spacing:.06em;margin-bottom:4px}
.val{font-size:1.35rem;font-weight:700}.sub{font-size:.78rem;color:var(--m);margin-top:2px}
.up{color:var(--g)}.dn{color:var(--r)}.acc{color:var(--acc)}.muted{color:var(--m)}.yel{color:var(--y)}
.btn{padding:7px 14px;border-radius:7px;border:none;cursor:pointer;font-size:.82rem;font-weight:700;transition:.15s;display:inline-flex;align-items:center;gap:4px}
.btn-g{background:var(--g);color:#000}.btn-r{background:var(--r);color:#fff}
.btn-n{background:var(--b);color:var(--t)}.btn-y{background:var(--y);color:#000}
.btn:disabled{opacity:.35;cursor:not-allowed}
.sbadge{padding:4px 11px;border-radius:20px;font-size:.76rem;font-weight:700;display:inline-block}
.sr{background:rgba(0,232,122,.12);color:var(--g);border:1px solid rgba(0,232,122,.35);animation:pulse 2s infinite}
.ss{background:rgba(78,106,138,.12);color:var(--m);border:1px solid rgba(78,106,138,.3)}
.sb{background:rgba(255,45,85,.12);color:var(--r);border:1px solid rgba(255,45,85,.35)}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.6}}
.pbar{height:8px;background:var(--b);border-radius:4px;overflow:hidden;margin-top:6px}
.pbar-f{height:100%;border-radius:4px;transition:width .4s}
table{width:100%;border-collapse:collapse;font-size:.83rem}
th{text-align:left;padding:8px 10px;font-size:.69rem;color:var(--m);text-transform:uppercase;border-bottom:1px solid var(--b);white-space:nowrap}
td{padding:8px 10px;border-bottom:1px solid rgba(255,255,255,.035);vertical-align:middle}
tr:last-child td{border-bottom:none}
tr:hover td{background:rgba(255,255,255,.02)}
.badge{padding:2px 7px;border-radius:10px;font-size:.69rem;font-weight:700;white-space:nowrap}
.b-buy{background:rgba(0,232,122,.1);color:var(--g);border:1px solid rgba(0,232,122,.25)}
.b-sell{background:rgba(255,45,85,.1);color:var(--r);border:1px solid rgba(255,45,85,.25)}
.b-hold{background:rgba(255,214,10,.08);color:var(--y);border:1px solid rgba(255,214,10,.2)}
.b-bot{background:rgba(0,212,255,.08);color:var(--acc);border:1px solid rgba(0,212,255,.2)}
.log-box{background:var(--bg);border:1px solid var(--b);border-radius:7px;padding:10px;height:280px;overflow-y:auto;font-family:'Courier New',monospace;font-size:.75rem;line-height:1.5}
.li{color:var(--t)}.ls{color:var(--g)}.le{color:var(--r)}.lw{color:var(--y)}
.cdown{font-size:2rem;font-weight:800;color:var(--acc);text-align:center;font-family:monospace;letter-spacing:3px}
.sh{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;flex-wrap:wrap;gap:6px}
.sh h2{font-size:1rem;font-weight:700}
.meter{height:4px;background:var(--b);border-radius:2px;overflow:hidden;margin-top:3px}
.mf{height:100%;border-radius:2px}
.info-row{display:flex;gap:14px;font-size:.76rem;color:var(--m);flex-wrap:wrap;margin-top:6px}
.pnl-box{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px}
.pnl-card{flex:1;min-width:140px;background:var(--c);border:1px solid var(--b);border-radius:10px;padding:12px}
#toast{position:fixed;bottom:18px;right:18px;background:var(--c);border:1px solid var(--b);border-radius:9px;padding:10px 14px;opacity:0;transition:opacity .25s;pointer-events:none;z-index:999;font-size:.83rem;max-width:280px}
#toast.show{opacity:1}
@media(max-width:640px){.g3,.g2{grid-template-columns:1fr}.g4{grid-template-columns:1fr 1fr}}
</style>
</head>
<body>
<nav>
  <div class="logo">🤖 Altcoin Alpha Bot</div>
  <button class="nb on" onclick="pg('bot',this)">🤖 Bot</button>
  <button class="nb" onclick="pg('market',this)">📊 Piyasa</button>
  <button class="nb" onclick="pg('portfolio',this)">💼 Portföy</button>
  <button class="nb" onclick="pg('history',this)">📋 Geçmiş</button>
</nav>
<main>

<!-- ══ BOT ══ -->
<div id="page-bot" class="page on">
  <div class="card" style="margin-bottom:12px">
    <div class="sh">
      <div>
        <div class="lbl">Bot Durumu</div>
        <div style="display:flex;align-items:center;gap:8px;margin-top:4px;flex-wrap:wrap">
          <span id="sbadge" class="sbadge ss">⏹ Durduruldu</span>
          <span id="lcheck" class="muted" style="font-size:.74rem"></span>
          <span id="dsrc" style="font-size:.72rem;color:var(--acc);background:rgba(0,212,255,.07);border:1px solid rgba(0,212,255,.18);padding:2px 7px;border-radius:8px">—</span>
        </div>
      </div>
      <div style="display:flex;gap:6px;flex-wrap:wrap">
        <button class="btn btn-g" id="bstart" onclick="bStart()">▶ Başlat</button>
        <button class="btn btn-r" id="bstop"  onclick="bStop()" disabled>⏹ Durdur</button>
        <button class="btn btn-y" onclick="bNewDay()">🌅 Yeni Gün</button>
        <button class="btn btn-n" onclick="bReset()">🔄 Sıfırla</button>
      </div>
    </div>
    <div class="info-row">
      <span>⏱ Her <strong id="iv" class="acc">30sn</strong></span>
      <span>SL: <strong id="sl" class="dn">%4</strong></span>
      <span>TP: <strong id="tp" class="up">%5</strong></span>
      <span>Min Hedef: <strong class="yel">%5</strong> (üstü sorun değil!)</span>
      <span>Max işlem: <strong id="mxt" class="acc">$50</strong></span>
      <span>Max pozisyon: <strong id="mxp" class="acc">5</strong></span>
    </div>
  </div>

  <!-- Metrikler -->
  <div class="g4">
    <div class="card">
      <div class="lbl">💰 Portföy</div>
      <div class="val acc" id="m-tot">$—</div>
      <div class="sub" id="m-gen">Başlangıç: $500</div>
    </div>
    <div class="card">
      <div class="lbl">📅 Günlük P&L</div>
      <div class="val" id="m-day">%—</div>
      <div class="lbl" style="margin-top:5px">Hedef: min %5</div>
      <div class="pbar"><div class="pbar-f" id="dbar" style="width:0%"></div></div>
    </div>
    <div class="card">
      <div class="lbl">💵 Gerçekleşen Kar</div>
      <div class="val" id="m-real">$—</div>
      <div class="sub" id="m-unreal">Kağıt: $—</div>
    </div>
    <div class="card">
      <div class="lbl">⏱ Sonraki Tarama</div>
      <div class="cdown" id="cdown">—</div>
    </div>
  </div>

  <!-- Win/Loss istatistikleri -->
  <div class="g3" style="margin-bottom:12px">
    <div class="card" style="text-align:center">
      <div class="lbl">🏆 Win Rate</div>
      <div class="val" id="m-wr">%—</div>
      <div class="sub" id="m-tr">0 işlem</div>
    </div>
    <div class="card" style="text-align:center">
      <div class="lbl">🟢 Ardışık Kazanç</div>
      <div class="val up" id="m-cw">0</div>
    </div>
    <div class="card" style="text-align:center">
      <div class="lbl">🔴 Ardışık Kayıp</div>
      <div class="val dn" id="m-cl">0</div>
    </div>
  </div>

  <!-- Hedef çubuğu -->
  <div class="card" style="margin-bottom:12px">
    <div class="sh"><h2>🎯 Günlük Hedef (%5 min)</h2><span id="tgt-txt" class="muted" style="font-size:.8rem"></span></div>
    <div style="display:flex;align-items:center;gap:8px">
      <span class="muted" style="font-size:.72rem;min-width:28px">%0</span>
      <div style="flex:1;height:16px;background:var(--b);border-radius:8px;overflow:hidden;position:relative">
        <div id="gbar" style="height:100%;width:0%;border-radius:8px;transition:width .5s;background:linear-gradient(90deg,var(--acc),var(--g))"></div>
        <div style="position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:.7rem;font-weight:700" id="gbartxt">%0 / %5</div>
      </div>
      <span class="muted" style="font-size:.72rem;min-width:28px">%5+</span>
    </div>
  </div>

  <!-- Log -->
  <div class="card">
    <div class="sh"><h2>📟 Bot Günlüğü</h2><span class="muted" style="font-size:.72rem">Her 5sn güncellenir</span></div>
    <div class="log-box" id="logbox"><span class="muted">Bot başlatıldığında burası dolacak...</span></div>
  </div>
</div>

<!-- ══ MARKET ══ -->
<div id="page-market" class="page">
  <div class="sh"><h2>📊 Piyasa & AI Sinyalleri</h2>
    <div style="display:flex;gap:8px;align-items:center">
      <span id="mkt-src" style="font-size:.72rem;color:var(--acc)">—</span>
      <button class="btn btn-n" onclick="loadMarket()">↻ Yenile</button>
    </div>
  </div>
  <div class="card" style="overflow-x:auto">
    <table>
      <thead><tr><th>#</th><th>Coin</th><th>Fiyat</th><th>24s%</th><th>Sinyal</th><th>RSI</th><th>Skor</th><th>Güven</th></tr></thead>
      <tbody id="mkt-tb"></tbody>
    </table>
  </div>
</div>

<!-- ══ PORTFOLIO ══ -->
<div id="page-portfolio" class="page">
  <div class="sh"><h2>💼 Portföy</h2><button class="btn btn-n" onclick="loadPort()">↻ Yenile</button></div>

  <!-- P&L özeti -->
  <div class="pnl-box" id="pnl-summary"></div>

  <!-- Holdings tablosu -->
  <div class="card" style="overflow-x:auto">
    <div class="sh" style="margin-bottom:8px"><h2 style="font-size:.85rem">Açık Pozisyonlar</h2></div>
    <table>
      <thead><tr><th>Coin</th><th>Miktar</th><th>Alış Fiyatı</th><th>Şu An</th><th>Maliyet</th><th>Değer</th><th>Kar/Zarar ($)</th><th>Kar/Zarar (%)</th></tr></thead>
      <tbody id="hold-tb"></tbody>
    </table>
    <div id="h-empty" style="text-align:center;padding:24px;color:var(--m);display:none">Açık pozisyon yok.</div>
  </div>
</div>

<!-- ══ HISTORY ══ -->
<div id="page-history" class="page">
  <div class="sh"><h2>📋 İşlem Geçmişi</h2><button class="btn btn-n" onclick="loadHist()">↻ Yenile</button></div>

  <!-- Özet istatistikler -->
  <div id="hist-stats" class="pnl-box"></div>

  <div class="card" style="overflow-x:auto">
    <table>
      <thead><tr><th>Zaman</th><th>Coin</th><th>Tür</th><th>Miktar</th><th>Fiyat</th><th>Değer</th><th>Kar/Zarar</th><th>Kaynak</th></tr></thead>
      <tbody id="hist-tb"></tbody>
    </table>
  </div>
</div>

</main>
<div id="toast"></div>

<script>
let botRun=false, nxtScan=0;

function pg(n,el){
  document.querySelectorAll('.page').forEach(p=>p.classList.remove('on'));
  document.querySelectorAll('.nb').forEach(b=>b.classList.remove('on'));
  document.getElementById('page-'+n).classList.add('on');
  if(el)el.classList.add('on');
  if(n==='market')    loadMarket();
  if(n==='portfolio') loadPort();
  if(n==='history')   loadHist();
}

// Format helpers
const f2=(n,d=2)=>n==null?'—':Number(n).toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d});
const fp=(v,p)=>{
  if(v==null) return '$—';
  const a=Math.abs(Number(p)||0);
  if(a<0.00001) return '$'+Number(v).toFixed(10);
  if(a<0.001)   return '$'+Number(v).toFixed(8);
  if(a<0.01)    return '$'+Number(v).toFixed(6);
  if(a<1)       return '$'+Number(v).toFixed(4);
  return '$'+f2(v);
};
const cc=v=>Number(v)>0?'up':Number(v)<0?'dn':'muted';
const sg=v=>Number(v)>0?'+':'';
const esc=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');

async function api(p,m='GET',b=null){
  const o={method:m,headers:{'Content-Type':'application/json'}};
  if(b)o.body=JSON.stringify(b);
  try{return (await fetch(p,o)).json();}catch(e){return{};}
}
function toast(msg,t='info'){
  const el=document.getElementById('toast');
  el.style.borderColor=t==='success'?'var(--g)':t==='error'?'var(--r)':'var(--acc)';
  el.textContent=msg; el.classList.add('show');
  setTimeout(()=>el.classList.remove('show'),3500);
}

async function bStart(){const r=await api('/api/bot/start','POST');toast(r.message||'Başlatıldı',r.ok?'success':'error');await refresh();}
async function bStop() {await api('/api/bot/stop','POST');toast('Bot durduruldu','info');await refresh();}
async function bReset(){if(!confirm('$500\'e sıfırla? Tüm işlemler silinecek.'))return;await api('/api/bot/reset','POST');toast('Sıfırlandı!','success');await refresh();}
async function bNewDay(){await api('/api/bot/new-day','POST');toast('Yeni gün! Hedef sıfırlandı 🌅','success');await refresh();}

async function refresh(){
  const d=await api('/api/bot/status');
  if(!d||d.error) return;

  // Status badge
  const sm={running:{c:'sr',t:'🟢 Çalışıyor'},stopped:{c:'ss',t:'⏹ Durduruldu'},blown:{c:'sb',t:'💥 Stop-Loss!'}};
  const s=sm[d.status]||sm.stopped;
  const sb=document.getElementById('sbadge');
  sb.className='sbadge '+s.c; sb.textContent=s.t;

  document.getElementById('lcheck').textContent=d.last_check?'Son: '+d.last_check:'';
  document.getElementById('dsrc').textContent=d.data_source||'—';
  document.getElementById('iv').textContent=d.bot_interval_sec+'sn';
  document.getElementById('sl').textContent='%'+d.stop_loss_pct;
  document.getElementById('tp').textContent='%'+d.take_profit_pct;
  document.getElementById('mxt').textContent='$'+d.max_single_trade;
  document.getElementById('mxp').textContent=d.max_positions;

  // Portföy
  document.getElementById('m-tot').textContent='$'+f2(d.total_value);
  const op=d.overall_pnl_pct;
  document.getElementById('m-gen').innerHTML=
    `Başlangıç: $${f2(d.starting_balance)} &nbsp;|&nbsp; Genel: <span class="${cc(op)}">${sg(op)+f2(op)}%</span>`;

  // Günlük P&L
  const dp=d.today_pnl_pct;
  const de=document.getElementById('m-day');
  de.textContent=sg(dp)+f2(dp)+'%';
  de.className='val '+(dp>=d.daily_target_pct?'up yel':dp<0?'dn':'acc');
  const pct=Math.min(110,Math.max(0,(dp/d.daily_target_pct)*100));
  const bc=dp<0?'var(--r)':dp>=d.daily_target_pct?'var(--y)':'linear-gradient(90deg,var(--acc),var(--g))';
  const db=document.getElementById('dbar');
  db.style.width=Math.min(100,pct)+'%'; db.style.background=bc;

  // Gerçekleşen / kağıt kar
  const rp=d.realized_pnl, up=d.unrealized_pnl;
  const re=document.getElementById('m-real');
  re.textContent=(rp>=0?'+':'')+'$'+f2(rp); re.className='val '+cc(rp);
  const ue=document.getElementById('m-unreal');
  ue.textContent='Kağıt: '+(up>=0?'+':'')+'$'+f2(up);
  ue.className='sub '+cc(up);

  // Win rate
  document.getElementById('m-wr').textContent='%'+f2(d.win_rate);
  document.getElementById('m-tr').textContent=d.bot_trades+' işlem · '+d.bot_wins+' kazanç';
  document.getElementById('m-cw').textContent=d.consecutive_wins;
  document.getElementById('m-cl').textContent=d.consecutive_losses;

  // Hedef çubuğu
  document.getElementById('gbar').style.width=Math.min(100,pct)+'%';
  document.getElementById('gbartxt').textContent=f2(dp)+'% / %'+d.daily_target_pct;
  const tt=document.getElementById('tgt-txt');
  if(dp>=d.daily_target_pct) tt.innerHTML='<span class="up">✅ Hedef aşıldı! Bot devam ediyor...</span>';
  else if(d.status==='blown') tt.innerHTML='<span class="dn">💥 Yeni gün başlat.</span>';
  else tt.textContent='Kalan: %'+f2(Math.max(0,d.daily_target_pct-dp));

  botRun=d.running;
  document.getElementById('bstart').disabled=d.running;
  document.getElementById('bstop').disabled=!d.running;
  if(d.running&&!nxtScan) nxtScan=Date.now()/1000+d.bot_interval_sec;
  else if(!d.running){nxtScan=0; document.getElementById('cdown').textContent='—';}

  // Log
  const logs=d.log||[];
  if(logs.length)
    document.getElementById('logbox').innerHTML=
      logs.map(l=>`<div class="l${(l.level||'i')[0]}">[${l.ts}] ${esc(l.msg)}</div>`).join('');
}

function tickCdown(){
  if(!botRun||!nxtScan){document.getElementById('cdown').textContent='—';return;}
  const rem=Math.max(0,Math.round(nxtScan-Date.now()/1000));
  document.getElementById('cdown').textContent=
    String(Math.floor(rem/60)).padStart(2,'0')+':'+String(rem%60).padStart(2,'0');
  if(rem<=0){nxtScan=0;refresh();}
}

// ─── Market ───────────────────────────────────────────────────────
async function loadMarket(){
  const data=await api('/api/coins');
  document.getElementById('mkt-src').textContent=data.source||'—';
  document.getElementById('mkt-tb').innerHTML=(data.coins||[]).map((c,i)=>{
    const a=c.analysis||{}; const sig=a.signal||'HOLD';
    const cls=sig==='BUY'?'b-buy':sig==='SELL'?'b-sell':'b-hold';
    const conf=Math.round((a.confidence||0.5)*100);
    const rc=a.rsi>70?'var(--r)':a.rsi<30?'var(--g)':'var(--t)';
    const sc=a.score>0?'var(--g)':a.score<0?'var(--r)':'var(--m)';
    const ch=Number(c.price_change_percentage_24h||0);
    return `<tr>
      <td class="muted">${c.market_cap_rank||i+1}</td>
      <td><strong>${c.name}</strong> <span class="muted" style="font-size:.75rem">${c.symbol}</span></td>
      <td>${fp(c.current_price,c.current_price)}</td>
      <td class="${cc(ch)}">${ch>=0?'▲':'▼'} ${Math.abs(ch).toFixed(2)}%</td>
      <td><span class="badge ${cls}">${sig}</span></td>
      <td style="color:${rc}">${a.rsi||'—'}</td>
      <td style="color:${sc};font-weight:700">${a.score!=null?(a.score>0?'+':'')+a.score:'—'}</td>
      <td><div style="font-size:.73rem">${conf}%</div>
        <div class="meter"><div class="mf" style="width:${conf}%;background:${conf>70?'var(--g)':conf>50?'var(--y)':'var(--r)'}"></div></div></td>
    </tr>`;
  }).join('');
}

// ─── Portfolio ────────────────────────────────────────────────────
async function loadPort(){
  const p=await api('/api/portfolio');

  // P&L özeti kartları
  document.getElementById('pnl-summary').innerHTML=`
    <div class="pnl-card"><div class="lbl">💵 Nakit</div><div class="val acc">$${f2(p.cash_balance)}</div></div>
    <div class="pnl-card"><div class="lbl">📦 Pozisyon Değeri</div><div class="val">$${f2(p.holdings_value)}</div></div>
    <div class="pnl-card">
      <div class="lbl">✅ Gerçekleşen Kar</div>
      <div class="val ${cc(p.realized_pnl)}">${sg(p.realized_pnl)}$${f2(p.realized_pnl)}</div>
      <div class="sub">Satış yapılan işlemlerden</div>
    </div>
    <div class="pnl-card">
      <div class="lbl">📊 Kağıt Kar/Zarar</div>
      <div class="val ${cc(p.unrealized_pnl)}">${sg(p.unrealized_pnl)}$${f2(p.unrealized_pnl)}</div>
      <div class="sub">Açık pozisyonlardaki fark</div>
    </div>
    <div class="pnl-card">
      <div class="lbl">🏆 Toplam P&L</div>
      <div class="val ${cc(p.total_pnl)}">${sg(p.total_pnl)}$${f2(p.total_pnl)}</div>
      <div class="sub ${cc(p.total_pnl_pct)}">${sg(p.total_pnl_pct)}%${f2(p.total_pnl_pct)}</div>
    </div>`;

  const hb=document.getElementById('hold-tb'), he=document.getElementById('h-empty');
  if(!p.holdings||!p.holdings.length){hb.innerHTML='';he.style.display='block';return;}
  he.style.display='none';
  hb.innerHTML=p.holdings.map(h=>`<tr>
    <td><strong>${h.coin_name}</strong> <span class="muted" style="font-size:.74rem">${h.coin_symbol}</span></td>
    <td class="muted">${Number(h.quantity).toFixed(6)}</td>
    <td>${fp(h.avg_buy_price,h.avg_buy_price)}</td>
    <td>${fp(h.current_price,h.current_price)}</td>
    <td class="muted">$${f2(h.cost_basis)}</td>
    <td>$${f2(h.current_value)}</td>
    <td class="${cc(h.pnl)}" style="font-weight:700">${sg(h.pnl)}$${f2(h.pnl)}</td>
    <td class="${cc(h.pnl_pct)}">${sg(h.pnl_pct)}%${f2(h.pnl_pct)}</td>
  </tr>`).join('');
}

// ─── History ──────────────────────────────────────────────────────
async function loadHist(){
  const p=await api('/api/portfolio');
  const trades=p.trades||[];

  // Özet
  const sells=trades.filter(t=>t.trade_type==='SELL');
  const totalPnl=sells.reduce((s,t)=>s+Number(t.pnl||0),0);
  const wins=sells.filter(t=>t.pnl>0).length;
  const wr=sells.length?Math.round(wins/sells.length*100):0;
  const best=sells.length?Math.max(...sells.map(t=>Number(t.pnl||0))):0;
  const worst=sells.length?Math.min(...sells.map(t=>Number(t.pnl||0))):0;

  document.getElementById('hist-stats').innerHTML=`
    <div class="pnl-card"><div class="lbl">Toplam İşlem</div><div class="val">${trades.length}</div><div class="sub">${sells.length} satış</div></div>
    <div class="pnl-card"><div class="lbl">Win Rate</div><div class="val ${wr>=50?'up':'dn'}">${wr}%</div><div class="sub">${wins}/${sells.length}</div></div>
    <div class="pnl-card"><div class="lbl">Gerçekleşen Kar</div><div class="val ${cc(totalPnl)}">${sg(totalPnl)}$${f2(totalPnl)}</div></div>
    <div class="pnl-card"><div class="lbl">En İyi İşlem</div><div class="val up">+$${f2(best)}</div></div>
    <div class="pnl-card"><div class="lbl">En Kötü İşlem</div><div class="val dn">$${f2(worst)}</div></div>`;

  const sl=s=>{
    const m={'bot_signal':'🤖 Sinyal','bot_target':'🎯 Hedef','bot_takeprofit':'💰 TP','bot_stoploss':'🛑 SL','manual':'Manuel'};
    const txt=m[s]||s||'Manuel';
    const isBotSrc=s&&s.startsWith('bot');
    return `<span class="badge ${isBotSrc?'b-bot':''}" style="${!isBotSrc?'background:rgba(78,106,138,.1);color:var(--m);border:1px solid var(--b)':''}">${txt}</span>`;
  };

  document.getElementById('hist-tb').innerHTML=trades.map(t=>{
    const pnlEl=t.trade_type==='SELL'&&t.pnl!=null
      ?`<span class="${cc(t.pnl)}" style="font-weight:700">${sg(t.pnl)}$${f2(t.pnl)}</span>`
      :'<span class="muted">—</span>';
    return `<tr>
      <td class="muted" style="font-size:.73rem;white-space:nowrap">${new Date(t.created_at).toLocaleString('tr-TR')}</td>
      <td><strong>${t.coin_name||t.coin_id}</strong> <span class="muted" style="font-size:.74rem">${t.coin_symbol||''}</span></td>
      <td><span class="badge ${t.trade_type==='BUY'?'b-buy':'b-sell'}">${t.trade_type==='BUY'?'ALIM':'SATIM'}</span></td>
      <td class="muted">${Number(t.quantity||0).toFixed(6)}</td>
      <td>${fp(t.price_at_trade,t.price_at_trade||0)}</td>
      <td>$${f2(t.total_value)}</td>
      <td>${pnlEl}</td>
      <td>${sl(t.source)}</td>
    </tr>`;
  }).join('')||'<tr><td colspan="8" style="text-align:center;color:var(--m);padding:20px">Henüz işlem yok</td></tr>';
}

setInterval(refresh,5000);
setInterval(tickCdown,1000);
refresh();
loadMarket();
</script>
</body>
</html>"""

@app.route("/")
def index(): return render_template_string(HTML)

# ══════════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════════
if __name__ == "__main__":
    print("="*65)
    print("  🤖 ALTCOIN ALPHA TRADER — Auto Bot v4")
    print("="*65)
    init_db()
    print(f"  💰 Başlangıç: ${STARTING_BALANCE} | Min Hedef: %{DAILY_TARGET_PCT}/gün")
    print(f"  🛑 Stop-Loss: %{STOP_LOSS_PCT*100:.0f} | Take-Profit: %{TAKE_PROFIT_PCT*100:.0f}")
    print(f"  📦 Max tek işlem: ${MAX_SINGLE_TRADE} | Max pozisyon: {MAX_POSITIONS}")
    print(f"  ⏱  Tarama: her {BOT_INTERVAL}sn")
    print(f"  📡 Veri: Binance → CoinGecko → Simüle")
    threading.Thread(target=get_coins, daemon=True).start()
    print(f"  🌐 Tarayıcı: http://localhost:5000")
    print("  ⚠️  Hata alırsan: del altcoin_trader.db")
    print("="*65)
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
