# Crypto practice bot (fake money)

Dashboard: https://meniya-vishwash.github.io/crypto-practice-bot/

- Runs on GitHub Actions every 3 hours (`.github/workflows/practice-bot.yml`), even when the laptop is off.
  The 00:15 UTC run (~5:45 AM IST) makes the daily decision.
- Practice-trades BTC and ETH with ₹1000 of fake money each. Watches SOL, XRP, BNB, DOGE, ADA, TRX.
- No API key, no real orders.
- The practice account is saved back to this repo after each run: `app/state.json`, `app/trades.csv`, `app/bot.log`.

Settings are at the top of `app/bot.py` (coins, starting cash, fees).

- Run it now: repo → Actions → practice-bot → Run workflow
- Pause it: Actions → practice-bot → "..." → Disable workflow
- Run on the laptop instead (dashboard at http://127.0.0.1:8050): `python app/bot.py`
  (pause the GitHub workflow first, or the two will both change the practice account)
