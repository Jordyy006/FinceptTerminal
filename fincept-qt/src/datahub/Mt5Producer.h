#pragma once
// Mt5Producer — publishes MetaTrader 5 market data and SMC analysis onto the DataHub.
//
// Level 1 (read-only market data) and Level 2 (read-only account snapshot) only.
// Order placement is intentionally not exposed here; execution lives behind
// OrderRiskGate in the trading layer.
//
// Topics:
//   smc:candle:<SYMBOL>:<TIMEFRAME>    -> QVariantList of normalized candle maps
//   smc:analysis:<SYMBOL>:<TIMEFRAME>  -> QVariantMap SMC snapshot (structure, zones, …)
//   smc:provisional:<SYMBOL>:<TIMEFRAME> -> QVariantList of forming-bar detections
//   smc:mtf:<SYMBOL>                   -> QVariantMap multi-timeframe confluence
//   smc:account:<ACCOUNT_ID>           -> QVariantMap account snapshot
//   mt5:symbols                       -> QVariantMap instrument catalog (+ category)
//   mt5:symbols:manual                -> same, but bypasses the producer cache

#include "datahub/Producer.h"

#include <QDateTime>
#include <QJsonObject>
#include <QObject>
#include <QString>
#include <QStringList>
#include <QVariantMap>

#include <functional>

namespace fincept::datahub {

class Mt5Producer : public QObject, public Producer {
    Q_OBJECT
  public:
    explicit Mt5Producer(QObject* parent = nullptr);

    QStringList topic_patterns() const override;
    void refresh(const QStringList& topics) override;
    int max_requests_per_sec() const override { return 5; }

    /// MTF for several symbols in ONE Python process, published on the usual
    /// per-symbol topics (smc:mtf / smc:analysis / smc:provisional).
    /// Single-flight: a call during a running batch replaces the pending list.
    /// `done` receives true when the batch produced at least one symbol.
    void refresh_watchlist(const QStringList& symbols, std::function<void(bool)> done = {});

  private:
    void fetch_snapshot(const QString& symbol, const QString& timeframe);
    void fetch_mtf(const QString& symbol);
    void fetch_account(const QString& account_id);
    void fetch_symbols(bool force);
    void publish_mtf_result(const QString& symbol, const QJsonObject& result);
    void fail(const QString& topic, const QString& error);

    QDateTime symbols_fetched_at_;
    QVariantMap symbols_cache_;
    bool batch_in_flight_ = false;
    QStringList pending_batch_;
    std::function<void(bool)> pending_batch_done_;
};

} // namespace fincept::datahub
