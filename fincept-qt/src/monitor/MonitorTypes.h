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

/// SQLite binds a NULL QString as SQL NULL. A NOT NULL text column (often with
/// DEFAULT '') must receive a real empty string instead.
inline QString sql_text(const QString& value) {
    return value.isNull() ? QString::fromLatin1("") : value;
}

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
    QString symbol;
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

/// Event detection is allowed in RUNNING and DEGRADED only: the data may be
/// processed there under the freshness rules. PAUSED, STOPPED, STOPPING,
/// STARTING and ERROR never launch a detection batch.
bool detection_allowed(ServiceState state);

/// Decision for the coalesced event batch.
struct FlushDecision {
    bool launch = false; ///< start the debounce timer now
    bool rearm = false;  ///< a call is in flight and work is waiting: rearm when it ends
};

/// Pure decision used by MonitorCoordinator (and tested by the self-test):
///   * shutdown / not allowed / nothing dirty -> nothing;
///   * call in flight -> rearm once it finishes (never double-launch);
///   * timer already armed -> nothing;
///   * otherwise -> launch.
FlushDecision decide_flush(bool shuttingDown, bool allowed, bool inFlight,
                           bool timerActive, bool hasDirty);

/// One id per service run: a Python answer from an older run is rejected.
class RunToken {
  public:
    quint64 begin() { return ++generation_; }
    bool current(quint64 token) const { return token == generation_; }
    quint64 value() const { return generation_; }

  private:
    quint64 generation_ = 0;
};

/// A provisional item can only be dated with an MTF snapshot that arrived
/// AFTER it (the MTF of the same refresh is published after the provisional).
bool provisional_anchor_ready(qint64 provisionalSeq, qint64 latestMtfSeq);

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
