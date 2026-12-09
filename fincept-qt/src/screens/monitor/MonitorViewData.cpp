#include "screens/monitor/MonitorViewData.h"

#include <QDateTime>
#include <QHash>

#include <cstdio>

namespace fincept::screens {

namespace {

int failures = 0;

void check(const char* name, bool ok, const QString& detail = {}) {
    std::printf("%s %s%s\n", ok ? "PASS" : "FAIL", name,
                detail.isEmpty() ? "" : qPrintable(QStringLiteral(" - ") + detail));
    if (!ok)
        ++failures;
}

} // namespace

MonitorSummary summarize(const QVector<fincept::monitor::MonitorInstrument>& instruments,
                         const QVector<fincept::monitor::InstrumentHealth>& health) {
    MonitorSummary summary;
    summary.instruments = static_cast<int>(instruments.size());
    QHash<QString, fincept::monitor::InstrumentHealth> by_symbol;
    for (const auto& row : health)
        by_symbol.insert(row.symbol, row);
    for (const auto& instrument : instruments) {
        if (instrument.enabled)
            ++summary.enabled;
        const auto row = by_symbol.value(instrument.symbol);
        switch (row.state) {
        case fincept::monitor::InstrumentState::Connected:
            ++summary.connected;
            break;
        case fincept::monitor::InstrumentState::Disconnected:
            ++summary.disconnected;
            break;
        case fincept::monitor::InstrumentState::Stale:
            ++summary.stale;
            break;
        case fincept::monitor::InstrumentState::Error:
            ++summary.errors;
            break;
        default:
            break;
        }
    }
    return summary;
}

QString verdict_label(const QString& verdict) {
    const QString value = verdict.trimmed().toUpper();
    return value.isEmpty() ? QStringLiteral("MISSING") : value;
}

QString confirmation_label(const QString& status) {
    const QString value = status.trimmed().toLower();
    if (value == QStringLiteral("confirmed"))
        return QStringLiteral("CONFIRMED");
    if (value == QStringLiteral("provisional"))
        return QStringLiteral("PROVISIONAL");
    if (value == QStringLiteral("unconfirmed"))
        return QStringLiteral("UNCONFIRMED");
    if (value == QStringLiteral("invalidated"))
        return QStringLiteral("INVALIDATED");
    return QStringLiteral("UNKNOWN");
}

QString state_label(const QString& state) {
    const QString value = state.trimmed().toUpper();
    return value.isEmpty() ? QStringLiteral("UNKNOWN") : value;
}

QString optional_number(int value) {
    return value < 0 ? QStringLiteral("NOT REPORTED") : QString::number(value);
}

QString duration_text(const QString& start_iso, const QString& end_iso) {
    const QDateTime start = QDateTime::fromString(start_iso, Qt::ISODate);
    const QDateTime end = QDateTime::fromString(end_iso, Qt::ISODate);
    if (!start.isValid() || !end.isValid() || end < start)
        return {};
    const qint64 seconds = start.secsTo(end);
    return QStringLiteral("%1m %2s").arg(seconds / 60).arg(seconds % 60);
}

int run_monitor_view_selftest() {
    failures = 0;
    std::printf("== monitor view self-test (P4.4) ==\n");

    QVector<fincept::monitor::MonitorInstrument> instruments(3);
    instruments[0].symbol = QStringLiteral("EURUSD");
    instruments[1].symbol = QStringLiteral("XAUUSD");
    instruments[2].symbol = QStringLiteral("V75");
    instruments[2].enabled = false;
    QVector<fincept::monitor::InstrumentHealth> health(3);
    health[0].symbol = QStringLiteral("EURUSD");
    health[0].state = fincept::monitor::InstrumentState::Connected;
    health[1].symbol = QStringLiteral("XAUUSD");
    health[1].state = fincept::monitor::InstrumentState::Stale;
    health[2].symbol = QStringLiteral("V75");
    health[2].state = fincept::monitor::InstrumentState::Disabled;
    const MonitorSummary summary = summarize(instruments, health);
    check("summary instruments", summary.instruments == 3);
    check("summary enabled", summary.enabled == 2);
    check("summary connected", summary.connected == 1);
    check("summary stale", summary.stale == 1);

    check("empty verdict stays MISSING", verdict_label({}) == QStringLiteral("MISSING"));
    check("NOT_RUN is explicit", verdict_label(QStringLiteral("not_run")) ==
                                     QStringLiteral("NOT_RUN"));
    check("CAUTION is preserved", verdict_label(QStringLiteral("caution")) ==
                                      QStringLiteral("CAUTION"));
    check("unknown confirmation", confirmation_label({}) == QStringLiteral("UNKNOWN"));
    check("confirmed label",
          confirmation_label(QStringLiteral("confirmed")) == QStringLiteral("CONFIRMED"));
    check("empty state", state_label({}) == QStringLiteral("UNKNOWN"));
    check("negative number is NOT REPORTED",
          optional_number(-1) == QStringLiteral("NOT REPORTED"));
    check("reported number", optional_number(42) == QStringLiteral("42"));
    check("duration from real dates",
          duration_text(QStringLiteral("2026-01-10T00:00:00Z"),
                        QStringLiteral("2026-01-10T00:02:05Z")) == QStringLiteral("2m 5s"));
    check("duration unknown when incomplete",
          duration_text(QStringLiteral("2026-01-10T00:00:00Z"), {}).isEmpty());

    std::printf("%d monitor view check(s) failed\n", failures);
    return failures == 0 ? 0 : 1;
}

} // namespace fincept::screens
