"""CoinDCX practice-trading bot (FAKE MONEY ONLY) + local dashboard.

Runs forever. Every CHECK_MINUTES it reads public CoinDCX prices (no API key, no real orders).
Once per day, after the daily candle closes (00:00 UTC = 5:30 AM IST), it applies the daily
trend rule that did best in our 6-year backtest:

  BUY  when 21-day EMA > 55-day EMA  AND  price > 200-day EMA
  SELL when 21-day EMA < 55-day EMA  OR   price falls 3 x ATR(14) below its highest point since buying

Dashboard: http://127.0.0.1:8050
"""
import csv, json, os, sys, threading, time, traceback
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pandas as pd
import requests

# pythonw (no console) has no stdout/stderr
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

# ---------------- settings ----------------
TRADE_COINS = ["BTC", "ETH"]                 # practice-traded with fake money
WATCH_COINS = ["SOL", "XRP", "BNB", "DOGE", "ADA", "TRX"]  # signal shown only
START_CASH_PER_COIN = 1000.0                 # ₹1000 each -> ₹2000 total
FEE = 0.005                                  # CoinDCX fee per side (conservative)
TDS = 0.01                                   # 1% TDS on every sell
TAX = 0.30                                   # 30% on gains, no loss set-off
CHECK_MINUTES = 15
PORT = 8050
# ------------------------------------------

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")
TRADES = os.path.join(HERE, "trades.csv")
LOG = os.path.join(HERE, "bot.log")
IST = timezone(timedelta(hours=5, minutes=30))
lock = threading.Lock()
live = {}   # latest snapshot served to the dashboard


def now_ist():
    return datetime.now(IST)


def log(msg):
    line = f"{now_ist():%Y-%m-%d %H:%M:%S} IST  {msg}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def get(url, **params):
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, timeout=20)
            r.raise_for_status()
            return r.json()
        except Exception:
            if attempt == 2:
                raise
            time.sleep(5)


def daily_candles(coin):
    """Completed daily candles only (the newest, still-forming candle is dropped)."""
    raw = get("https://public.coindcx.com/market_data/candles", pair=f"I-{coin}_INR", interval="1d", limit=1000)
    df = pd.DataFrame(raw).sort_values("time")
    df["time"] = pd.to_datetime(df["time"], unit="ms", utc=True)
    today = pd.Timestamp.now(tz="UTC").normalize()
    df = df[df.time < today].set_index("time")
    c = df.close
    for n in (21, 55, 200):
        df[f"ema{n}"] = c.ewm(span=n, adjust=False).mean()
    tr = pd.concat([df.high - df.low, (df.high - c.shift()).abs(), (df.low - c.shift()).abs()], axis=1).max(axis=1)
    df["atr"] = tr.rolling(14).mean()
    return df


def past_signals(df, days=365):
    """Where the rule would have bought/sold over the last year (for the chart; not real trades)."""
    marks, pos, pk = [], None, 0
    rows = list(df.itertuples())
    for i in range(200, len(rows) - 1):
        r, nxt = rows[i], rows[i + 1]
        if pos is None and r.ema21 > r.ema55 and r.close > r.ema200:
            pos, pk = nxt.open, nxt.open
            marks.append(("buy", nxt.Index, nxt.open))
        elif pos is not None:
            pk = max(pk, r.high)
            if r.ema21 < r.ema55 or r.close < pk - 3 * r.atr:
                marks.append(("sell", nxt.Index, nxt.open))
                pos = None
    cutoff = df.index[-1] - pd.Timedelta(days=days)
    return [dict(type=t, t=ts.strftime("%Y-%m-%d"), price=p) for t, ts, p in marks if ts >= cutoff]


def load_state():
    if os.path.exists(STATE):
        return json.load(open(STATE, encoding="utf-8"))
    return dict(started=None, coins={}, history=[], tax_owed=0.0, tds_paid=0.0, realized=0.0)


def save_state(s):
    tmp = STATE + ".tmp"
    json.dump(s, open(tmp, "w", encoding="utf-8"), indent=1)
    os.replace(tmp, STATE)


def record_trade(row):
    new = not os.path.exists(TRADES)
    with open(TRADES, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(row))
        if new:
            w.writeheader()
        w.writerow(row)


def read_trades():
    if not os.path.exists(TRADES):
        return []
    return list(csv.DictReader(open(TRADES, encoding="utf-8")))


def conditions(r, peak=None):
    c = dict(ema_cross=bool(r.ema21 > r.ema55), above_200=bool(r.close > r.ema200))
    c["buy"] = c["ema_cross"] and c["above_200"]
    c["stop"] = float(peak - 3 * r.atr) if peak else None
    c["sell"] = (not c["ema_cross"]) or (peak is not None and r.close < peak - 3 * r.atr)
    return c


def check():
    s = load_state()
    tick = {t["market"]: t for t in get("https://api.coindcx.com/exchange/ticker")}
    fng = get("https://api.alternative.me/fng/", limit=30)["data"]
    first_run = s["started"] is None
    if first_run:
        s["started"] = now_ist().isoformat()
        log("Practice bot started with ₹%.0f of fake money" % (START_CASH_PER_COIN * len(TRADE_COINS)))

    coins_out, watch_out = [], []
    for coin in TRADE_COINS + WATCH_COINS:
        t = tick[f"{coin}INR"]
        bid, ask, last = float(t["bid"]), float(t["ask"]), float(t["last_price"])
        df = daily_candles(coin)
        r = df.iloc[-1]
        r_t = next(df.tail(1).itertuples())
        day = df.index[-1].strftime("%Y-%m-%d")
        info = dict(coin=coin, price=last, bid=bid, ask=ask, spread=(ask - bid) / ask * 100,
                    change24=float(t.get("change_24_hour") or 0), candle_day=day,
                    ema21=r.ema21, ema55=r.ema55, ema200=r.ema200, atr=r.atr, close=r.close,
                    dist_200=(r.ema200 / r.close - 1) * 100)

        if coin in WATCH_COINS:
            info.update(conditions(r_t))
            watch_out.append(info)
            continue

        st = s["coins"].setdefault(coin, dict(cash=START_CASH_PER_COIN, qty=0.0, entry=None, peak=None,
                                              cost_basis=0.0, last_day=None, start_price=ask))
        cond = conditions(r_t, st["peak"])

        # one decision per completed daily candle
        if st["last_day"] != day:
            if st["qty"] == 0 and cond["buy"]:
                px = ask * (1 + FEE)
                st["qty"], st["cost_basis"], st["entry"], st["peak"] = st["cash"] / px, st["cash"], ask, ask
                record_trade(dict(time=now_ist().strftime("%Y-%m-%d %H:%M"), coin=coin, side="BUY", price=round(ask, 4),
                                  amount_inr=round(st["cash"], 2), pnl_inr="", reason="21d EMA above 55d and price above 200d EMA"))
                log(f"PRACTICE BUY {coin} at ₹{ask:,.2f} with ₹{st['cash']:.2f}")
                st["cash"] = 0.0
            elif st["qty"] > 0:
                st["peak"] = max(st["peak"], float(r.high))
                cond = conditions(r_t, st["peak"])
                if cond["sell"]:
                    gross = st["qty"] * bid * (1 - FEE)
                    tds = gross * TDS
                    gain = gross - st["cost_basis"]
                    if gain > 0:
                        s["tax_owed"] += gain * TAX
                    s["tds_paid"] += tds
                    s["realized"] += gain
                    reason = "21d EMA fell below 55d" if not cond["ema_cross"] else "trailing stop hit"
                    record_trade(dict(time=now_ist().strftime("%Y-%m-%d %H:%M"), coin=coin, side="SELL", price=round(bid, 4),
                                      amount_inr=round(gross, 2), pnl_inr=round(gain, 2), reason=reason))
                    log(f"PRACTICE SELL {coin} at ₹{bid:,.2f}: {reason}, P&L ₹{gain:+.2f}")
                    st.update(cash=gross - tds, qty=0.0, entry=None, peak=None, cost_basis=0.0)
            st["last_day"] = day

        value = st["cash"] + st["qty"] * bid * (1 - FEE)
        hold = START_CASH_PER_COIN * (bid * (1 - FEE)) / (st["start_price"] * (1 + FEE))
        info.update(cond, holding=st["qty"] > 0, qty=st["qty"], cash=st["cash"], entry=st["entry"], peak=st["peak"],
                    value=value, hold_value=hold,
                    chart=[dict(t=i.strftime("%Y-%m-%d"), close=round(float(x.close), 4), ema200=round(float(x.ema200), 4))
                           for i, x in df.tail(365).iterrows()],
                    past=past_signals(df))
        coins_out.append(info)

    gross_value = sum(c["value"] for c in coins_out)
    net = gross_value - s["tax_owed"] + s["tds_paid"]   # TDS is claimable against tax
    hold = sum(c["hold_value"] for c in coins_out)
    stamp = now_ist().strftime("%Y-%m-%d")
    point = dict(t=stamp, value=round(net, 2), hold=round(hold, 2))
    if s["history"] and s["history"][-1]["t"] == stamp:
        s["history"][-1] = point
    else:
        s["history"].append(point)
    save_state(s)

    with lock:
        live.clear()
        live.update(ok=True, checked=now_ist().strftime("%d %b %Y, %I:%M %p"), checked_iso=now_ist().isoformat(), started=s["started"],
                    start_total=START_CASH_PER_COIN * len(TRADE_COINS), net=net, hold=hold,
                    tax_owed=s["tax_owed"], tds_paid=s["tds_paid"], realized=s["realized"],
                    coins=coins_out, watch=watch_out, history=s["history"], trades=read_trades()[::-1],
                    fng=[dict(t=datetime.fromtimestamp(int(x["timestamp"]), IST).strftime("%Y-%m-%d"),
                              v=int(x["value"]), label=x["value_classification"]) for x in fng],
                    log=open(LOG, encoding="utf-8").read().splitlines()[-40:][::-1],
                    check_minutes=CHECK_MINUTES)


def loop():
    while True:
        try:
            check()
        except Exception as e:
            log(f"Check failed, will retry: {e}")
            traceback.print_exc()
            with lock:
                live["ok"] = False
                live["error"] = str(e)
        time.sleep(CHECK_MINUTES * 60)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/state"):
            with lock:
                body = json.dumps(live, default=float).encode()
            ctype = "application/json"
        elif self.path in ("/", "/index.html"):
            body = open(os.path.join(HERE, "dashboard.html"), "rb").read()
            ctype = "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def build_site(out_dir):
    """Cloud mode (GitHub Actions): one check, then write a static copy of the dashboard."""
    os.makedirs(os.path.join(out_dir, "api"), exist_ok=True)
    check()
    with lock:
        live["every"] = "every 3 hours (GitHub cloud)"
        json.dump(live, open(os.path.join(out_dir, "api", "state.json"), "w", encoding="utf-8"), default=float)
    with open(os.path.join(HERE, "dashboard.html"), "rb") as src, open(os.path.join(out_dir, "index.html"), "wb") as dst:
        dst.write(src.read())


if __name__ == "__main__":
    if "--once" in sys.argv:
        build_site(sys.argv[sys.argv.index("--once") + 1] if len(sys.argv) > sys.argv.index("--once") + 1 else "site")
        sys.exit(0)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"Already running (port {PORT} in use). Open http://127.0.0.1:{PORT}")
        sys.exit(0)
    threading.Thread(target=loop, daemon=True).start()
    log(f"Dashboard at http://127.0.0.1:{PORT}")
    server.serve_forever()
