@echo off
title Forex AI Assistant (Analysis-Only)
cd /d "C:\Projects\forex-ai-assistant"
call .\.venv\Scripts\activate.bat
python -m desktop.main
if errorlevel 1 pause
