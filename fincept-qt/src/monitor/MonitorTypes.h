#pragma once
// MonitorTypes - shared value types for Autonomous Market Monitoring (P4).
//
// Pure Qt Core: no DataHub, no database, no LLM. The coordinator owns the
// side effects; these helpers stay testable in --selftest-monitor.

#include <QMetaType>
#include <QSet>
#include <QString>
#include <QStringList>
#include <QVector>

namespace fincept::monitor {

/// Lifecycle of the monitoring service itself.
enum class ServiceState { Stopped, Starting, Running, Paused, Degraded, Error, Stopping };

/// Per-instrument connection / data state.
enum class InstrumentState { Disabled, Connecting, Connected, Disconnected, Stale, Error };

QString service_state_name(ServiceState state);
QString instrument_state_name(InstrumentState state);

/// One watched instrument, persisted in monitor_watch.
struct MonitorInstrument {
    QString id;
    QString symbol;
    QString category;
    QStringList timeframes{QStringLiteral("H4"), QStringLiteral("H1"), QStringLiteral("M15"),
                           QStringLiteral("M5"), QStringLiteral("M1")};
    bool enabled = true;
    int sortOrder = 0;
    QString createdAt;
    QString updatedAt;
};

/// Last measured state of one instrument. Never contains a guess: unknown
/// metadata stays empty / zero.
struct InstrumentHealth {
    InstrumentState state = InstrumentState::Disabled;
    QString detail;
    bool catalogKnown = false;
    qint64 lastDataMs = 0;
    qint64 lastRefreshRequestMs = 0;
    QString lastError;
    QStringList freshTimeframes;
    QStringList staleTimeframes;
    QStringList missingTimeframes;
};

/// Seconds in one candle of `timeframe` (0 when unknown).
int timeframe_seconds(const QString& timeframe);
/// A timeframe is stale after `factor` candle durations (same rule as mtf.py).
int stale_after_seconds(const QString& timeframe, double factor = 2.0);

/// Exactly one job per key in flight - the MT5 batch refresh must not fan out.
class SingleFlightGate {
  public:
    bool try_begin(const QString& key);
    void finish(const QString& key);
    bool busy() const { return !in_flight_.isEmpty(); }
    bool busy(const QString& key) const { return in_flight_.contains(key); }
    int in_flightCount() const { return static_cast<int>(in_flight_.size()); }

  private:
    QSet<QString> in_flight_;
};

/// Enabled symbols of a watchlist, in ONE batch (never one call per symbol).
QStringList refresh_batch(const QVector<MonitorInstrument>& instruments);

/// Deterministic instrument state from measured inputs. Pure.
InstrumentHealth evaluate_instrument_health(const MonitorInstrument& instrument,
                                            bool catalogKnown, bool catalogHas,
                                            qint64 lastDataMs, qint64 nowMs,
                                            int staleAfterSeconds,
                                            const QStringList& staleTimeframes,
                                            const QStringList& missingTimeframes,
                                            const QString& lastError);

} // namespace fincept::monitor

Q_DECLARE_METATYPE(fincept::monitor::ServiceState)
Q_DECLARE_METATYPE(fincept::monitor::InstrumentHealth)
