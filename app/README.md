# Crypto practice bot (fake money)

Dashboard: http://127.0.0.1:8050 (desktop shortcut "Crypto practice bot")

- Starts automatically when you log in to Windows (Startup folder: `Crypto practice bot.vbs`).
- Checks CoinDCX prices every 15 minutes; makes at most one decision per coin per day, after 5:30 AM IST.
- Practice-trades BTC and ETH with ₹1000 of fake money each. Watches SOL, XRP, BNB, DOGE, ADA, TRX.
- No API key, no real orders.

Files: `state.json` (portfolio), `trades.csv` (practice trades), `bot.log` (activity).

Settings are at the top of `bot.py` (coins, starting cash, fees).

- Start manually: double-click `start_bot.vbs`
- Stop: Task Manager → end `pythonw.exe` (the one running bot.py)
- Remove autostart: delete `Crypto practice bot.vbs` from `shell:startup`
- Reset the practice account: stop the bot, delete `state.json`, `trades.csv`, `bot.log`, start again.
