# Forex AI Assistant (Windows Desktop Workstation + FastAPI + Neon PostgreSQL + Gemini AI)

An institutional-grade, **strictly analysis-only** Forex market intelligence desktop application for Windows 10/11.

## Core Safety & Architectural Principles
- **Analysis-Only Guardrail (ENABLE_AUTO_TRADING=False):** Automatic trade placement, order execution, and position modification are permanently disabled at both the configuration layer and the MetaTrader 5 integration layer. The human trader remains the sole decision-maker.
- **Deterministic Math vs. AI Reasoning:** All technical indicators (EMA, SMA, RSI, MACD, ATR), Smart Money Concepts (HH/HL/LH/LL, BOS, CHoCH, Order Blocks, Fair Value Gaps, Liquidity Sweeps), Fibonacci levels, Entry Zones, Stop-Loss, Take-Profit targets, and Risk/Reward ratios are calculated deterministically in Python (pandas / NumPy). Google Gemini synthesizes verified Python outputs into structured explanations and powers tool-grounded natural-language Q&A.
- **Zero-Fabrication Policy:** Missing or offline external feeds (MT5, Myfxbook, Economic Calendar) are explicitly surfaced with timestamps and status codes rather than fabricated.

## Architecture Overview
- backend/core/: Pydantic v2 settings validation, secret masking, and structured logging.
- backend/db/: SQLAlchemy 2.0 normalized 15-table schema + Alembic migrations targeting Neon PostgreSQL.
- backend/services/:
  - mt5_service.py: Read-only MetaTrader 5 bridge (live ticks, M1-MN1 OHLC candles, account & position telemetry).
  - myfxbook_service.py: Official Myfxbook REST API connector (Community Outlook & account statistics).
  - calendar_service.py: Authorized economic calendar ingestion and pair event-risk windows.
  - gemini_client.py & ai_intelligence.py: Official google-genai SDK client with exponential-backoff retries, Pydantic structured output, and read-only tool calling.
  - calibration_service.py: Historical setup outcome tracking and empirical confidence calibration.
- backend/engines/:
  - technical_engine.py: Price action, SMC, Fibonacci, and indicator analysis.
  - mtf_and_strength_engine.py: Multi-timeframe confluence weighting and G8 currency strength rankings.
  - fundamental_engine.py: Central bank and macroeconomic surprise evaluation.
  - sentiment_engine.py: Retail contrarian positioning vs. institutional positioning and news sentiment.
  - trading_intelligence.py: Multi-pillar decision engine with automatic NO TRADE risk gates.
- desktop/: PySide6 dark institutional desktop workstation with pyqtgraph interactive candlestick + SMC charts, 8 workspace views, and AI Analyst Chat.

## Quick Start (Windows PowerShell)
1. Activate virtual environment: .\.venv\Scripts\Activate.ps1
2. Configure .env from .env.example (DATABASE_URL, GEMINI_API_KEY, WEBHOOK_SECRET).
3. Apply database migrations: alembic upgrade head
4. Run automated verification suite: pytest -v
5. Launch Desktop Workstation: python -m desktop.main
