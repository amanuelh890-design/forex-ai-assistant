from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.core.config import Settings
from backend.main import app
from backend.services.email_alert_service import EmailAlertService


def test_email_alert_skipped_when_disabled_or_unconfigured():
    cfg = Settings(email_alerts_enabled=False)
    svc = EmailAlertService(cfg)
    assert svc.is_configured() is False
    res = svc.send_test_alert()
    assert res["status"] == "skipped"


def test_email_alert_blocks_below_70_pct_and_sends_qualified_setup(monkeypatch):
    sent_messages = []

    class DummySMTP:
        def __init__(self, host, port, timeout=15.0):
            self.host = host
            self.port = port

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def starttls(self):
            pass

        def login(self, user, password):
            self.user = user

        def send_message(self, msg):
            sent_messages.append(msg)

    monkeypatch.setattr("smtplib.SMTP", DummySMTP)

    cfg = Settings(
        email_alerts_enabled=True,
        smtp_host="smtp.gmail.com",
        smtp_port=587,
        smtp_username="alerts@example.com",
        smtp_password=SecretStr("test-app-password"),
        alert_email_to="trader@example.com",
        min_trade_confidence=70.0,
    )
    svc = EmailAlertService(cfg)
    assert svc.is_configured() is True

    # Below 70% must be skipped
    low_packet = {
        "decision": "NO TRADE",
        "confidence_assessment": {"score": 68.5},
        "trade_plan": {},
    }
    low_res = svc.send_signal_alert("EURUSD", "H1", low_packet)
    assert low_res["status"] == "skipped"
    assert len(sent_messages) == 0

    # Above 70% must send
    qual_packet = {
        "decision": "BUY BIAS",
        "composite_score": 52.0,
        "confidence_assessment": {"score": 78.4},
        "pillar_scores": {
            "technical_score": 65.0,
            "fundamental_score": 45.0,
            "sentiment_score": 30.0,
        },
        "trade_plan": {
            "entry_zone_low": 1.0840,
            "entry_zone_high": 1.0850,
            "stop_loss": 1.0810,
            "take_profit_1": 1.0910,
            "take_profit_2": 1.0960,
            "risk_reward_ratio": 2.0,
            "invalidation_criteria": "Close below 1.0810",
        },
    }
    ok_res = svc.send_signal_alert("EURUSD", "H1", qual_packet)
    assert ok_res["status"] == "sent"
    assert len(sent_messages) == 1
    assert "EURUSD (H1) - BUY BIAS (78.4%)" in sent_messages[0]["Subject"]
    assert "1.084" in sent_messages[0].get_content()


def test_email_alert_status_and_test_api_endpoints():
    with TestClient(app) as client:
        st = client.get("/api/v1/analysis/alerts/status")
        assert st.status_code == 200
        assert st.json()["analysis_only"] is True

        tst = client.post("/api/v1/analysis/alerts/test")
        assert tst.status_code == 200
        assert tst.json()["status"] in ("skipped", "sent")
