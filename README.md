# Paper trading bot

A rules-based bot I'm building to learn how markets react to charts and news. It runs on paper money only.

**Plan:** 30 days collecting data and scoring charts, then 30 days paper trading a $20,000 practice account to measure win rate.

**What it does each weekday after the US market closes**
- Downloads daily prices for about 95 stocks and funds across many sectors
- Scores each chart against fixed rules (trend, breakout, volume, RSI, market direction)
- Saves news headlines, tags them, and measures how stocks moved afterward
- During the paper trading phase: opens and closes practice trades with stops, targets and position limits, and writes a review of every win and loss

**Files**
- `paper_bot.py`: the bot
- `bot_data/`: its saved log (data, news, state)
- `tracker_import.json`: the latest results, loaded into my tracker page
- `trading-bot-log.html`: the tracker interface
- `.github/workflows/daily-bot.yml`: runs the bot automatically every weekday

**Timeline**
- Project started: Dec 20, 2026 (planning and building)
- Bot's first live data log: Dec 24, 2026. The commit history shows every run.

This is a learning project. It is not financial advice, and paper results do not predict real results.
