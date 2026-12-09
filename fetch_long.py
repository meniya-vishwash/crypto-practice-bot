"""Download multi-year 4h candles from Binance (USDT pairs, public data API) + Crypto Fear & Greed index.
Live CoinDCX INR spreads are saved too, so the backtest charges realistic CoinDCX costs."""
import json, os, time, requests
import pandas as pd

COINS = ["BTC", "ETH", "SOL", "XRP", "ADA", "DOGE", "BNB", "TRX", "LINK", "AVAX", "LTC", "DOT", "SHIB"]
START = int(pd.Timestamp("2020-01-01").timestamp() * 1000)
os.makedirs("data_long", exist_ok=True)

# live CoinDCX INR spread per coin
tick = {t["market"]: t for t in requests.get("https://api.coindcx.com/exchange/ticker", timeout=20).json()}
spreads = {}
for c in COINS:
    t = tick.get(c + "INR")
    bid, ask = (float(t.get("bid") or 0), float(t.get("ask") or 0)) if t else (0, 0)
    spreads[c] = round((ask - bid) / ask * 100, 3) if bid and ask else 1.0
json.dump(spreads, open("data_long/spreads.json", "w"), indent=1)

for c in COINS:
    rows, start = [], START
    while True:
        r = requests.get("https://data-api.binance.vision/api/v3/klines",
                         params=dict(symbol=c + "USDT", interval="4h", limit=1000, startTime=start), timeout=20).json()
        if not r:
            break
        rows += r
        start = r[-1][0] + 1
        if len(r) < 1000:
            break
        time.sleep(0.2)
    df = pd.DataFrame([x[:6] for x in rows], columns=["time", "open", "high", "low", "close", "volume"])
    df["time"] = pd.to_datetime(df["time"], unit="ms")
    df.to_csv(f"data_long/{c}.csv", index=False)
    print(f"{c:<5} {len(df):>6} candles from {df.time.iloc[0]:%Y-%m-%d}  CoinDCX spread {spreads[c]}%")

f = requests.get("https://api.alternative.me/fng/?limit=0", timeout=30).json()["data"]
fng = pd.DataFrame(f)[["timestamp", "value"]]
fng["date"] = pd.to_datetime(fng.timestamp.astype(int), unit="s").dt.normalize()
fng[["date", "value"]].rename(columns={"value": "fng"}).sort_values("date").to_csv("data_long/fng.csv", index=False)
print("Fear & Greed:", len(fng), "days")
