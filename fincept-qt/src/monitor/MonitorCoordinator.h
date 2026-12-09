#pragma once
// MonitorCoordinator - headless multi-instrument monitoring service (P4.1).
//
// Owned by the application (main.cpp), independent of any screen:
//   * watchlist/config persisted in monitor_watch (SQLite, app DB)
//   * MT5 catalog from DataHub `mt5:symbols`
//   * SMC snapshots from DataHub `smc:mtf:*`
//   * ONE batched MT5 refresh per cycle through the injected handler
//     (Mt5Producer::refresh_watchlist), never one Python process per symbol
//   * per-instrument health, isolated errors, restore after restart
//
// It never places an order and never calls an LLM: AI research triggering is
// P4.3.

#include "monitor/MonitorCatalog.h"
#include "monitor/MonitorEvent.h"
#include "monitor/MonitorTypes.h"
#include "storage/repositories/MonitorWatchRepository.h"

#include <QByteArray>
#include <QHash>
#include <QObject>
#include <QStringList>
#include <QVariantList>
#include <QVariantMap>

#include <functional>

class QTimer;

namespace fincept::monitor {

class MonitorCoordinator : public QObject {
    Q_OBJECT
  public:
    /// Refresh one batch; `done` reports whether the batch produced data.
    using RefreshHandler = std::function<void(const QStringList&, std::function<void(bool)>)>;

    static MonitorCoordinator& instance();
    ~MonitorCoordinator() override;

    /// Idempotent. `refresh` is the single MT5 entry point (wired to
    /// Mt5Producer::refresh_watchlist in main.cpp); an empty value keeps a
    /// previously set handler.
    void start(RefreshHandler refresh = {});
    void pause();
    void resume();
    /// User action: stops and remembers STOPPED.
    void stop();
    /// Application quit: releases everything WITHOUT overwriting the
    /// user's last choice (so monitoring restores on the next start).
    void shutdown();

    ServiceState state() const { return state_; }

    Result<QVector<MonitorInstrument>> watchlist() const;
    Result<MonitorInstrument> add_instrument(const QString& symbol,
                                             const QStringList& timeframes = {});
    Result<void> remove_instrument(const QString& id);
    Result<void> set_instrument_enabled(const QString& id, bool enabled);
    Result<void> set_timeframes(const QString& id, const QStringList& timeframes);

    InstrumentHealth health(const QString& symbol) const;
    QVector<InstrumentHealth> health_all() const;

    bool catalogAvailable() const { return !catalog_.empty(); }
    int catalogCount() const { return catalog_.count(); }
    QString catalogAsOf() const { return catalog_.asOf(); }
    QStringList catalogSymbols() const { return catalog_.symbols(); }
    QString catalogCategory(const QString& symbol) const { return catalog_.category(symbol); }

    /// Latest `smc:mtf` payload cached for `symbol` (empty when none). The
    /// dashboard reads it; it never recomputes SMC.
    QVariantMap marketSnapshot(const QString& symbol) const;

    /// P4.1 never triggers a model call; the hook exists for P4.3.
    bool research_enabled() const { return false; }

  signals:
    void state_changed(fincept::monitor::ServiceState state);
    void instrument_health_changed(const QString& symbol,
                                   const fincept::monitor::InstrumentHealth& health);
    void watchlist_changed();
    void catalog_changed(int count);
    void error_occurred(const QString& message);
    // P4.2 - events only, no research is triggered here (P4.3).
    void event_detected(const fincept::monitor::MonitorEvent& event);
    void event_confirmed(const fincept::monitor::MonitorEvent& event);
    void event_provisional(const fincept::monitor::MonitorEvent& event);
    void event_invalidated(const fincept::monitor::MonitorEvent& event);
    void event_duplicate_ignored(const QString& dedupKey);
    void event_data_insufficient(const QString& symbol, const QString& detail);
    void event_error(const QString& symbol, const QString& error);

  private:
    MonitorCoordinator();

    void set_state(ServiceState state);
    void persist_service_state(const QString& state) const;
    void load_watchlist();
    void subscribe_topics();
    void release_topics();
    void on_symbols(const QVariant& value);
    void on_mtf(const QString& topic, const QVariant& value);
    void on_provisional(const QString& topic, const QVariant& value);
    void on_topic_error(const QString& topic, const QString& error);
    void schedule_event_flush();
    void flush_events();
    void apply_event(const MonitorEvent& event);
    void request_refresh();
    void evaluate_health();
    int stale_after_for(const MonitorInstrument& instrument) const;

    ServiceState state_ = ServiceState::Stopped;
    MonitorCatalog catalog_;
    QHash<QString, MonitorInstrument> watches_; // by symbol
    QHash<QString, InstrumentHealth> health_;   // by symbol
    SingleFlightGate refresh_gate_;
    RefreshHandler refresh_handler_;
    QTimer* refresh_timer_ = nullptr;
    QTimer* health_timer_ = nullptr;
    QTimer* catalog_timer_ = nullptr;
    QTimer* events_timer_ = nullptr;
    bool started_ = false;

    // P4.2 event extraction: one batched Python call per burst, never per
    // instrument/timeframe/event.
    struct PendingProvisional {
        QVariantList items;
        qint64 arrivedMs = 0;
        qint64 mtfSeqAtArrival = 0; // only a NEWER MTF may date these items
    };
    QHash<QString, QVariantMap> latest_mtf_;            // symbol -> smc:mtf payload
    QHash<QString, PendingProvisional> pending_provisional_; // "symbol|TF"
    QHash<QString, QByteArray> last_message_hash_;      // topic -> payload hash
    QHash<QString, qint64> last_mtf_seq_;               // symbol -> MTF sequence
    QHash<QString, bool> flag_state_;                   // "symbol|TF|side" edge state
    QSet<QString> dirty_symbols_;
    qint64 mtf_sequence_ = 0;
    RunToken run_token_;
    quint64 active_token_ = 0;
    bool events_in_flight_ = false;
    bool shutting_down_ = false;
};

} // namespace fincept::monitor
