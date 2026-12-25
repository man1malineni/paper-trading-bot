@echo off
cd /d "%~dp0"
pip install yfinance pandas -q
python paper_bot.py
pause
