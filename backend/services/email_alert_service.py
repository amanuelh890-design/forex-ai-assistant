from __future__ import annotations

import logging
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any

from backend.core.config import Settings, get_settings

logger = logging.getLogger("forex_assistant")


class EmailAlertService:
    """Fail-safe SMTP email notification service for >70.0% institutional setups."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _parse_recipients(self) -> list[str]:
        raw = (self.settings.alert_email_to or "").strip()
        if not raw:
            return []
        return [addr.strip() for addr in raw.split(",") if addr.strip()]

    def is_configured(self) -> bool:
        return bool(
            self.settings.email_alerts_enabled
            and self.settings.smtp_host.strip()
            and self.settings.smtp_username.strip()
            and self.settings.smtp_password.get_secret_value().strip()
            and self._parse_recipients()
        )

    def get_status(self) -> dict[str, Any]:
        recipients = self._parse_recipients()
        return {
            "enabled": bool(self.settings.email_alerts_enabled),
            "configured": self.is_configured(),
            "smtp_host": self.settings.smtp_host,
            "smtp_port": self.settings.smtp_port,
            "recipient_count": len(recipients),
            "analysis_only": True,
        }

    def send_email(self, subject: str, body: str) -> dict[str, Any]:
        if not self.settings.email_alerts_enabled:
            return {"status": "skipped", "detail": "EMAIL_ALERTS_ENABLED is false."}
        if not self.is_configured():
            return {
                "status": "skipped",
                "detail": "SMTP credentials or ALERT_EMAIL_TO are incomplete.",
            }

        recipients = self._parse_recipients()
        sender = (self.settings.alert_email_from or self.settings.smtp_username).strip()

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = ", ".join(recipients)
        msg.set_content(body)

        try:
            if self.settings.smtp_port == 465:
                with smtplib.SMTP_SSL(
                    self.settings.smtp_host,
                    self.settings.smtp_port,
                    timeout=15.0,
                ) as server:
                    server.login(
                        self.settings.smtp_username,
                        self.settings.smtp_password.get_secret_value(),
                    )
                    server.send_message(msg)
            else:
                with smtplib.SMTP(
                    self.settings.smtp_host,
                    self.settings.smtp_port,
                    timeout=15.0,
                ) as server:
                    if self.settings.smtp_use_tls:
                        server.starttls()
                    server.login(
                        self.settings.smtp_username,
                        self.settings.smtp_password.get_secret_value(),
                    )
                    server.send_message(msg)

            logger.info("Email alert sent to %d recipient(s): %s", len(recipients), subject)
            return {
                "status": "sent",
                "recipients": len(recipients),
                "subject": subject,
            }
        except Exception as exc:
            logger.warning("Email alert delivery failed: %s", exc)
            return {"status": "error", "detail": str(exc)}

    def send_signal_alert(
        self,
        symbol: str,
        timeframe: str,
        decision_packet: dict[str, Any],
    ) -> dict[str, Any]:
        decision = str(decision_packet.get("decision", "NO TRADE"))
        conf_score = float(decision_packet.get("confidence_assessment", {}).get("score", 0.0))
        min_conf = float(self.settings.min_trade_confidence)

        if decision == "NO TRADE" or conf_score <= min_conf:
            return {
                "status": "skipped",
                "detail": f"Setup not qualified (decision={decision}, confidence={conf_score:.2f}% <= {min_conf:.1f}%).",
            }

        plan = decision_packet.get("trade_plan", {}) or {}
        pillars = decision_packet.get("pillar_scores", {}) or {}
        ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

        subject = f"[Forex AI Alert] {symbol} ({timeframe}) - {decision} ({conf_score:.1f}%)"
        lines = [
            "FOREX AI ASSISTANT - INSTITUTIONAL SIGNAL ALERT",
            "Mode: ANALYSIS ONLY (No Automatic Execution)",
            f"Timestamp: {ts_utc}",
            "",
            f"Pair / Timeframe:  {symbol} ({timeframe})",
            f"Decision:          {decision}",
            f"Confidence Score:  {conf_score:.2f}% (Gate: > {min_conf:.1f}%)",
            f"Composite Score:   {decision_packet.get('composite_score', 'N/A')}",
            "",
            "Pillar Breakdown:",
            f"  Technical:       {pillars.get('technical_score', 'N/A')}",
            f"  Fundamental:     {pillars.get('fundamental_score', 'N/A')}",
            f"  Sentiment:       {pillars.get('sentiment_score', 'N/A')}",
            "",
            "Deterministic Trade Plan:",
            f"  Entry Zone:      {plan.get('entry_zone_low')} - {plan.get('entry_zone_high')}",
            f"  Stop Loss:       {plan.get('stop_loss')}",
            f"  Take Profit 1:   {plan.get('take_profit_1')}",
            f"  Take Profit 2:   {plan.get('take_profit_2')}",
            f"  Risk / Reward:   {plan.get('risk_reward_ratio')}",
            f"  Invalidation:    {plan.get('invalidation_criteria', 'N/A')}",
            "",
            "Verify live spread, session liquidity, and risk sizing before manual execution.",
        ]
        return self.send_email(subject, "\n".join(lines))

    def send_watchlist_alert(
        self,
        timeframe: str,
        qualified_results: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if not qualified_results:
            return {"status": "skipped", "detail": "No qualified setups in watchlist scan."}

        ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        symbols_str = ", ".join(str(r.get("symbol", "")) for r in qualified_results)
        subject = f"[Forex AI Watchlist] {len(qualified_results)} Qualified Setup(s) ({timeframe}): {symbols_str}"

        lines = [
            "FOREX AI ASSISTANT - WATCHLIST SCANNER DIGEST",
            "Mode: ANALYSIS ONLY (No Automatic Execution)",
            f"Timestamp: {ts_utc} | Timeframe: {timeframe}",
            "",
            f"Qualified Institutional Setups (> {self.settings.min_trade_confidence:.1f}%):",
            "",
        ]
        for item in qualified_results:
            lines.append(
                f"- {item['symbol']}: {item['decision']} | Conf: {item['confidence_score']:.2f}% | "
                f"Entry: {item.get('entry_zone_low')} - {item.get('entry_zone_high')} | "
                f"SL: {item.get('stop_loss')} | TP1: {item.get('take_profit_1')} | "
                f"R:R: {item.get('risk_reward_ratio')}"
            )
        lines.append("")
        lines.append("Open the Forex AI Assistant workstation for full SMC, Fundamental & Sentiment breakdown.")
        return self.send_email(subject, "\n".join(lines))

    def send_test_alert(self) -> dict[str, Any]:
        ts_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        subject = "[Forex AI Assistant] Test Email Alert Connected"
        body = "\n".join([
            "FOREX AI ASSISTANT - EMAIL ALERT VERIFICATION",
            f"Timestamp: {ts_utc}",
            "",
            "Your SMTP email alert integration is configured and working.",
            f"You will automatically receive alerts whenever an analysis or watchlist scan qualifies above {self.settings.min_trade_confidence:.1f}% confidence.",
            "",
            "Mode: ANALYSIS ONLY (No Automatic Execution)",
        ])
        return self.send_email(subject, body)
