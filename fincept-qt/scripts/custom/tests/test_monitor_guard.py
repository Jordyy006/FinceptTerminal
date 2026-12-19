"""Source guard for the P4.1 monitor module: no LLM, no order path, one bus."""

from pathlib import Path
import sys

from _harness import ROOT, run

MONITOR = ROOT.parent.parent / "src" / "monitor"
DASHBOARD = ROOT.parent.parent / "src" / "screens" / "monitor"


def _sources():
    return {path.name: path.read_text(encoding="utf-8") for path in MONITOR.glob("*.cpp")}


def test_monitor_sources_exist():
    sources = _sources()
    assert "MonitorCoordinator.cpp" in sources, sorted(sources)
    assert "MonitorSelftest.cpp" in sources, sorted(sources)


def test_no_llm_or_order_path():
    forbidden = ("LlmService", "chat_streaming", "order_send", "order_check",
                 "OrderRiskGate", "TradingEngine")
    for name, text in _sources().items():
        for token in forbidden:
            assert token not in text, f"{name} must not reference {token}"


def test_no_second_datahub_or_mt5_producer():
    for name, text in _sources().items():
        assert "class DataHub" not in text, name
        assert "class Mt5Producer" not in text, name


def test_each_datahub_subscription_is_declared_once():
    text = (MONITOR / "MonitorCoordinator.cpp").read_text(encoding="utf-8")
    for pattern in ("smc:mtf:*", "smc:provisional:*", "mt5:symbols*", "smc:*"):
        assert text.count(f'QStringLiteral("{pattern}")') == 1, pattern
    assert text.count('subscribe_errors(this, QStringLiteral("mt5:symbols")') == 1


def test_reliability_wiring_is_present():
    text = (MONITOR / "MonitorCoordinator.cpp").read_text(encoding="utf-8")
    # F2: the state gates detection in every entry point + the flush guard.
    assert text.count("detection_allowed(state_)") >= 4
    # F8: a stale run's answer is rejected.
    assert "run_token_.current(token)" in text
    # F5: provisional items wait for a NEWER MTF snapshot.
    assert "provisional_anchor_ready(" in text
    # F1: the batch callback re-arms pending work.
    assert text.count("schedule_event_flush()") >= 3


def test_notification_chain_reuses_the_existing_engine():
    text = (MONITOR / "MonitorNotificationService.cpp").read_text(encoding="utf-8")
    # The existing dispatcher/providers are called, never re-implemented.
    assert "NotificationService::instance()" in text
    assert "NtfyProvider" not in text
    assert "new NotificationService" not in text
    assert "research.db" not in text
    assert "order_send" not in text
    assert "LlmService" not in text


def test_events_are_normalized_in_one_batched_call():
    text = (MONITOR / "MonitorCoordinator.cpp").read_text(encoding="utf-8")
    # One CLI call for the whole dirty set - never inside the per-symbol loop.
    assert text.count('"monitor-events", "--data", "-"') == 1
    assert text.count("flush_events") >= 2


def test_dashboard_has_no_llm_order_or_research_db_path():
    sources = list(DASHBOARD.glob("*.cpp"))
    assert sources, "monitor dashboard sources missing"
    for path in sources:
        text = path.read_text(encoding="utf-8")
        for token in ("LlmService", "chat_streaming", "order_send", "order_check",
                      "OrderRiskGate", "research.db"):
            assert token not in text, f"{path.name} must not reference {token}"


def test_dashboard_is_registered_once():
    text = (ROOT.parent.parent / "src" / "app" / "WindowFrame_Setup.cpp").read_text(
        encoding="utf-8")
    assert text.count('register_factory("monitor"') == 1


def test_provider_has_no_execution_delegation():
    # FQI-002-12: the app-facing provider (reachable from the app Python
    # tool / MCP, hence from agents) must not delegate to the demo
    # executor or the order manager. Execution stays manual-terminal only.
    provider = None
    for parent in Path(__file__).resolve().parents:
        cand = parent / "data_providers/mt5/mt5_provider.py"
        if cand.exists():
            provider = cand
            break
    assert provider is not None, "mt5_provider.py not found from tests/"
    text = provider.read_text(encoding="utf-8")
    for token in ("demo_executor", "order_manager", "demo-exec", "order-mgr"):
        assert token not in text, f"mt5_provider must not reference {token}"


if __name__ == "__main__":
    sys.exit(run(globals()))
