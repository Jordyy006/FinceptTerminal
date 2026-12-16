#include "monitor/MonitorCoordinator.h"

#include "datahub/DataHub.h"
#include "python/PythonRunner.h"
#include "storage/repositories/MonitorEventRepository.h"
#include "storage/repositories/SettingsRepository.h"

#include <QCryptographicHash>
#include <QDateTime>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QTimer>

#include <utility>

namespace fincept::monitor {

namespace {
constexpr const char* kServiceStateKey = "monitor.service_state";
constexpr const char* kSettingsCategory = "monitor";
constexpr int kRefreshIntervalMs = 30 * 1000;
constexpr int kHealthIntervalMs = 5 * 1000;
constexpr int kCatalogIntervalMs = 5 * 60 * 1000;
constexpr int kRefreshWatchdogMs = 120 * 1000;
constexpr int kEventFlushMs = 1500;
constexpr int kProvisionalTtlMs = 90 * 1000;
constexpr int kMaxWatchedInstruments = 50;
constexpr const char* kAnalystScript = "custom/analyst.py";
} // namespace

MonitorCoordinator& MonitorCoordinator::instance() {
    static MonitorCoordinator coordinator;
    return coordinator;
}

MonitorCoordinator::MonitorCoordinator() {
    qRegisterMetaType<ServiceState>("fincept::monitor::ServiceState");
    qRegisterMetaType<InstrumentHealth>("fincept::monitor::InstrumentHealth");
    qRegisterMetaType<MonitorEvent>("fincept::monitor::MonitorEvent");

    refresh_timer_ = new QTimer(this);
    refresh_timer_->setInterval(kRefreshIntervalMs);
    connect(refresh_timer_, &QTimer::timeout, this, &MonitorCoordinator::request_refresh);

    health_timer_ = new QTimer(this);
    health_timer_->setInterval(kHealthIntervalMs);
    connect(health_timer_, &QTimer::timeout, this, &MonitorCoordinator::evaluate_health);

    catalog_timer_ = new QTimer(this);
    catalog_timer_->setInterval(kCatalogIntervalMs);
    connect(catalog_timer_, &QTimer::timeout, this,
            [] { datahub::DataHub::instance().request(QStringLiteral("mt5:symbols")); });

    // Coalesces a burst of MTF/provisional messages into ONE batched Python
    // call for every dirty instrument.
    events_timer_ = new QTimer(this);
    events_timer_->setSingleShot(true);
    events_timer_->setInterval(kEventFlushMs);
    connect(events_timer_, &QTimer::timeout, this, &MonitorCoordinator::flush_events);
}

MonitorCoordinator::~MonitorCoordinator() {
    // No DataHub / database access here: destruction may run after them.
    for (QTimer* timer : {refresh_timer_, health_timer_, catalog_timer_}) {
        if (timer)
            timer->stop();
    }
}

void MonitorCoordinator::start(RefreshHandler refresh) {
    if (refresh)
        refresh_handler_ = std::move(refresh);
    if (started_)
        return;
    started_ = true;
    shutting_down_ = false;
    active_token_ = run_token_.begin();
    // Fresh reference state: never replay what was accumulated before.
    latest_mtf_.clear();
    pending_provisional_.clear();
    dirty_symbols_.clear();
    last_mtf_seq_.clear();
    last_message_hash_.clear();
    mtf_sequence_ = 0;
    const auto flags = MonitorEventRepository::instance().flags();
    flag_state_ = flags.is_ok() ? flags.value() : QHash<QString, bool>{};
    set_state(ServiceState::Starting);
    load_watchlist();
    subscribe_topics();
    datahub::DataHub::instance().request(QStringLiteral("mt5:symbols"));
    refresh_timer_->start();
    health_timer_->start();
    catalog_timer_->start();

    const auto stored = SettingsRepository::instance().get(QString::fromLatin1(kServiceStateKey),
                                                           QStringLiteral("paused"));
    const QString saved = stored.is_ok() ? stored.value() : QStringLiteral("paused");
    if (saved == QStringLiteral("running")) {
        set_state(ServiceState::Running);
        request_refresh();
    } else if (saved == QStringLiteral("stopped")) {
        set_state(ServiceState::Stopped);
    } else {
        set_state(ServiceState::Paused);
    }
}

void MonitorCoordinator::pause() {
    if (!started_)
        return;
    // Nothing is queued for later: no replay of the paused period.
    if (events_timer_)
        events_timer_->stop();
    dirty_symbols_.clear();
    pending_provisional_.clear();
    set_state(ServiceState::Paused);
    persist_service_state(QStringLiteral("paused"));
}

void MonitorCoordinator::resume() {
    if (!started_)
        start();
    set_state(ServiceState::Running);
    persist_service_state(QStringLiteral("running"));
    request_refresh();
}

void MonitorCoordinator::stop() {
    persist_service_state(QStringLiteral("stopped"));
    shutting_down_ = true;
    if (events_timer_)
        events_timer_->stop();
    dirty_symbols_.clear();
    pending_provisional_.clear();
    release_topics();
    for (QTimer* timer : {refresh_timer_, health_timer_, catalog_timer_}) {
        if (timer)
            timer->stop();
    }
    set_state(ServiceState::Stopped);
    started_ = false;
}

void MonitorCoordinator::shutdown() {
    // Quit must not overwrite the user's last RUNNING/PAUSED choice.
    shutting_down_ = true;
    if (events_timer_)
        events_timer_->stop();
    dirty_symbols_.clear();
    pending_provisional_.clear();
    release_topics();
    for (QTimer* timer : {refresh_timer_, health_timer_, catalog_timer_}) {
        if (timer)
            timer->stop();
    }
    set_state(ServiceState::Stopped);
    started_ = false;
}

void MonitorCoordinator::set_state(ServiceState state) {
    if (state_ == state)
        return;
    state_ = state;
    emit state_changed(state_);
}

void MonitorCoordinator::persist_service_state(const QString& state) const {
    SettingsRepository::instance().set(QString::fromLatin1(kServiceStateKey), state,
                                       QString::fromLatin1(kSettingsCategory));
}

void MonitorCoordinator::load_watchlist() {
    const auto rows = MonitorWatchRepository::instance().list_all();
    watches_.clear();
    health_.clear();
    if (rows.is_err()) {
        emit error_occurred(QString::fromStdString(rows.error()));
        return;
    }
    for (const MonitorInstrument& instrument : rows.value()) {
        watches_.insert(instrument.symbol, instrument);
        health_.insert(instrument.symbol, InstrumentHealth{});
    }
}

void MonitorCoordinator::subscribe_topics() {
    auto& hub = datahub::DataHub::instance();
    hub.subscribe_pattern(this, QStringLiteral("smc:mtf:*"),
                          [this](const QString& topic, const QVariant& value) {
                              on_mtf(topic, value);
                          });
    hub.subscribe_pattern(this, QStringLiteral("smc:provisional:*"),
                          [this](const QString& topic, const QVariant& value) {
                              on_provisional(topic, value);
                          });
    hub.subscribe_pattern(this, QStringLiteral("mt5:symbols*"),
                          [this](const QString&, const QVariant& value) { on_symbols(value); });
    hub.subscribe_pattern_errors(this, QStringLiteral("smc:*"),
                                 [this](const QString& topic, const QString& error) {
                                     on_topic_error(topic, error);
                                 });
    hub.subscribe_errors(this, QStringLiteral("mt5:symbols"),
                         [this](const QString& error) {
                             on_topic_error(QStringLiteral("mt5:symbols"), error);
                         });
}

void MonitorCoordinator::release_topics() {
    datahub::DataHub::instance().unsubscribe(this);
}

void MonitorCoordinator::on_symbols(const QVariant& value) {
    catalog_.update(value.toMap());
    emit catalog_changed(catalog_.count());
    evaluate_health();
}

void MonitorCoordinator::on_mtf(const QString& topic, const QVariant& value) {
    const QString prefix = QStringLiteral("smc:mtf:");
    if (!topic.startsWith(prefix))
        return;
    const QString symbol = topic.mid(prefix.size());
    const auto watch = watches_.constFind(symbol);
    if (watch == watches_.constEnd())
        return;

    // Message-level dedup: an identical republish is not a new observation.
    const QByteArray raw = QJsonDocument::fromVariant(value).toJson(QJsonDocument::Compact);
    const QByteArray digest = QCryptographicHash::hash(raw, QCryptographicHash::Sha1);
    const QString cache_key = QStringLiteral("mtf:") + symbol;
    if (last_message_hash_.value(cache_key) == digest)
        return;
    last_message_hash_.insert(cache_key, digest);
    latest_mtf_.insert(symbol, value.toMap());
    last_mtf_seq_.insert(symbol, ++mtf_sequence_);
    // While PAUSED the payload is cached for health only: no event work.
    if (detection_allowed(state_)) {
        dirty_symbols_.insert(symbol);
        schedule_event_flush();
    }

    InstrumentHealth& health = health_[symbol];
    health.lastDataMs = QDateTime::currentMSecsSinceEpoch();
    health.lastError.clear();
    health.freshTimeframes.clear();
    health.staleTimeframes.clear();
    health.missingTimeframes.clear();

    const QVariantMap timeframes =
        value.toMap().value(QStringLiteral("timeframes")).toMap();
    for (const QString& timeframe : watch->timeframes) {
        const QVariantMap row = timeframes.value(timeframe).toMap();
        if (row.isEmpty())
            health.missingTimeframes << timeframe;
        else if (row.value(QStringLiteral("stale")).toBool())
            health.staleTimeframes << timeframe;
        else
            health.freshTimeframes << timeframe;
    }
    evaluate_health();
    if (state_ == ServiceState::Degraded)
        set_state(ServiceState::Running);
    const InstrumentHealth current = health_.value(symbol);
    if (!current.missingTimeframes.isEmpty() || !current.staleTimeframes.isEmpty())
        emit event_data_insufficient(
            symbol, tr("missing: %1; stale: %2")
                        .arg(current.missingTimeframes.join(QLatin1Char(',')),
                             current.staleTimeframes.join(QLatin1Char(','))));
}

void MonitorCoordinator::on_provisional(const QString& topic, const QVariant& value) {
    const QString prefix = QStringLiteral("smc:provisional:");
    if (!topic.startsWith(prefix))
        return;
    const QString rest = topic.mid(prefix.size());
    const int split = rest.lastIndexOf(QLatin1Char(':'));
    if (split <= 0)
        return;
    const QString symbol = rest.left(split);
    const QString timeframe = rest.mid(split + 1);
    if (!watches_.contains(symbol) || !detection_allowed(state_))
        return;
    const QByteArray raw = QJsonDocument::fromVariant(value).toJson(QJsonDocument::Compact);
    const QByteArray digest = QCryptographicHash::hash(raw, QCryptographicHash::Sha1);
    if (last_message_hash_.value(topic) == digest)
        return;
    last_message_hash_.insert(topic, digest);
    // Kept until a NEWER MTF snapshot gives the anchor needed to date the
    // forming-bar detections. An older snapshot is never used.
    pending_provisional_.insert(
        symbol + QLatin1Char('|') + timeframe,
        PendingProvisional{value.toList(), QDateTime::currentMSecsSinceEpoch(),
                           last_mtf_seq_.value(symbol, 0)});
    dirty_symbols_.insert(symbol);
    schedule_event_flush();
}

void MonitorCoordinator::schedule_event_flush() {
    const FlushDecision decision = decide_flush(
        shutting_down_, detection_allowed(state_), events_in_flight_,
        events_timer_->isActive(), !dirty_symbols_.isEmpty());
    if (decision.launch)
        events_timer_->start();
}

void MonitorCoordinator::flush_events() {
    if (events_in_flight_ || shutting_down_ || !detection_allowed(state_) ||
        dirty_symbols_.isEmpty())
        return;

    QJsonArray instruments;
    for (const QString& symbol : std::as_const(dirty_symbols_)) {
        const auto mtf = latest_mtf_.constFind(symbol);
        const auto watch = watches_.constFind(symbol);
        if (mtf == latest_mtf_.constEnd() || watch == watches_.constEnd())
            continue;
        QJsonObject row;
        row.insert(QStringLiteral("symbol"), symbol);
        row.insert(QStringLiteral("category"), watch->category);
        row.insert(QStringLiteral("mtf"), QJsonObject::fromVariantMap(mtf.value()));
        QJsonObject provisional;
        const QString prefix = symbol + QLatin1Char('|');
        const qint64 latest_seq = last_mtf_seq_.value(symbol);
        const qint64 now_ms = QDateTime::currentMSecsSinceEpoch();
        for (auto it = pending_provisional_.begin(); it != pending_provisional_.end();) {
            if (!it.key().startsWith(prefix)) {
                ++it;
                continue;
            }
            const PendingProvisional pending = it.value();
            if (provisional_anchor_ready(pending.mtfSeqAtArrival, latest_seq)) {
                provisional.insert(it.key().mid(prefix.size()),
                                   QJsonArray::fromVariantList(pending.items));
                it = pending_provisional_.erase(it);
            } else if (now_ms - pending.arrivedMs > kProvisionalTtlMs) {
                emit event_data_insufficient(
                    symbol, tr("provisional item expired without a matching MTF snapshot"));
                it = pending_provisional_.erase(it);
            } else {
                ++it; // keep waiting for its own MTF, never an older one
            }
        }
        if (!provisional.isEmpty())
            row.insert(QStringLiteral("provisional"), provisional);
        QJsonObject sweep_state;
        for (const QString& timeframe : watches_.value(symbol).timeframes) {
            const QString base = symbol + QLatin1Char('|') + timeframe + QLatin1Char('|');
            sweep_state.insert(
                timeframe,
                QJsonObject{
                    {QStringLiteral("swept_high"),
                     flag_state_.value(base + QStringLiteral("swept_high"), false)},
                    {QStringLiteral("swept_low"),
                     flag_state_.value(base + QStringLiteral("swept_low"), false)}});
        }
        row.insert(QStringLiteral("sweep_state"), sweep_state);
        instruments.append(row);
    }
    dirty_symbols_.clear();
    if (instruments.isEmpty())
        return;

    QJsonObject batch;
    batch.insert(QStringLiteral("as_of"), QDateTime::currentDateTimeUtc().toString(Qt::ISODate));
    batch.insert(QStringLiteral("instruments"), instruments);
    const QByteArray data = QJsonDocument(batch).toJson(QJsonDocument::Compact);

    const quint64 token = active_token_;
    events_in_flight_ = true;
    python::PythonRunner::instance().run(
        kAnalystScript, {"monitor-events", "--data", "-"},
        [this, token](python::PythonResult result) {
            if (!run_token_.current(token))
                return; // answer from a previous run: touch nothing
            events_in_flight_ = false;
            if (shutting_down_)
                return;
            if (!result.success) {
                emit event_error(QString(), result.error.isEmpty() ? result.output.left(200)
                                                                   : result.error);
                if (!dirty_symbols_.isEmpty())
                    schedule_event_flush();
                return;
            }
            const QJsonDocument document =
                QJsonDocument::fromJson(python::extract_json(result.output).toUtf8());
            if (!document.isObject()) {
                emit event_error(QString(), QStringLiteral("invalid monitor-events JSON"));
                if (!dirty_symbols_.isEmpty())
                    schedule_event_flush();
                return;
            }
            const QJsonObject object = document.object();
            for (const QJsonValue& value : object.value(QStringLiteral("events")).toArray())
                apply_event(MonitorEvent::fromJson(value.toObject()));
            for (const QJsonValue& value : object.value(QStringLiteral("errors")).toArray()) {
                const QJsonObject error = value.toObject();
                emit event_error(error.value(QStringLiteral("symbol")).toString(),
                                 error.value(QStringLiteral("error")).toString());
            }
            // Persist the sweep edge state: a restart must not replay an
            // active sweep as a new event.
            const QJsonObject next_flags = object.value(QStringLiteral("sweep_state")).toObject();
            for (auto symbol_it = next_flags.begin(); symbol_it != next_flags.end(); ++symbol_it) {
                const QJsonObject sides_by_tf = symbol_it.value().toObject();
                for (auto tf_it = sides_by_tf.begin(); tf_it != sides_by_tf.end(); ++tf_it) {
                    const QJsonObject sides = tf_it.value().toObject();
                    for (auto side_it = sides.begin(); side_it != sides.end(); ++side_it) {
                        const QString key = symbol_it.key() + QLatin1Char('|') + tf_it.key() +
                                            QLatin1Char('|') + side_it.key();
                        const bool active = side_it.value().toBool();
                        flag_state_.insert(key, active);
                        (void)MonitorEventRepository::instance().set_flag(key, active);
                    }
                }
            }
            const QJsonObject stats = object.value(QStringLiteral("stats")).toObject();
            const int merged = stats.value(QStringLiteral("duplicates_merged_in_batch")).toInt();
            if (merged > 0)
                emit event_duplicate_ignored(
                    QStringLiteral("%1 merged in batch").arg(merged));
            // F1: work that arrived during the call is not lost.
            if (!dirty_symbols_.isEmpty())
                schedule_event_flush();
        },
        {}, data);
}

void MonitorCoordinator::apply_event(const MonitorEvent& event) {
    const auto saved = MonitorEventRepository::instance().record(event);
    if (saved.is_err()) {
        emit event_error(event.instrument, QString::fromStdString(saved.error()));
        return;
    }
    const MonitorEventStore::RecordResult& record = saved.value();
    if (record.outcome == EventRecordOutcome::Duplicate) {
        emit event_duplicate_ignored(event.dedupKey);
        return;
    }
    emit event_detected(record.event);
    if (record.event.confirmationStatus == QStringLiteral("confirmed"))
        emit event_confirmed(record.event);
    else if (record.event.confirmationStatus == QStringLiteral("provisional"))
        emit event_provisional(record.event);
    else if (record.event.confirmationStatus == QStringLiteral("invalidated"))
        emit event_invalidated(record.event);
}

void MonitorCoordinator::on_topic_error(const QString& topic, const QString& error) {
    emit error_occurred(error);
    if (topic.startsWith(QStringLiteral("smc:mtf:"))) {
        const QString symbol = topic.mid(QStringLiteral("smc:mtf:").size());
        if (watches_.contains(symbol))
            health_[symbol].lastError = error;
    } else if (topic.startsWith(QStringLiteral("smc:candle:")) ||
               topic.startsWith(QStringLiteral("smc:analysis:"))) {
        const QString symbol = topic.split(QLatin1Char(':')).value(2);
        if (watches_.contains(symbol))
            health_[symbol].lastError = error;
    } else {
        // MT5 link / catalog failure: every instrument loses its source.
        for (auto& health : health_)
            health.lastError = error;
    }
    evaluate_health();
}

int MonitorCoordinator::stale_after_for(const MonitorInstrument& instrument) const {
    int shortest = 0;
    for (const QString& timeframe : instrument.timeframes) {
        const int seconds = stale_after_seconds(timeframe);
        if (seconds > 0 && (shortest == 0 || seconds < shortest))
            shortest = seconds;
    }
    return shortest;
}

QVariantMap MonitorCoordinator::marketSnapshot(const QString& symbol) const {
    return latest_mtf_.value(symbol);
}

void MonitorCoordinator::evaluate_health() {
    const qint64 now = QDateTime::currentMSecsSinceEpoch();
    for (auto it = watches_.begin(); it != watches_.end(); ++it) {
        const MonitorInstrument& instrument = it.value();
        InstrumentHealth& health = health_[instrument.symbol];
        health.symbol = instrument.symbol;
        const InstrumentHealth next = evaluate_instrument_health(
            instrument, !catalog_.empty(), catalog_.contains(instrument.symbol),
            health.lastDataMs, now, stale_after_for(instrument),
            health.staleTimeframes, health.missingTimeframes, health.lastError);
        const bool changed = next.state != health.state || next.detail != health.detail ||
                             next.catalogKnown != health.catalogKnown;
        health.state = next.state;
        health.detail = next.detail;
        health.catalogKnown = next.catalogKnown;
        if (changed)
            emit instrument_health_changed(instrument.symbol, health);
    }
}

void MonitorCoordinator::request_refresh() {
    if (state_ != ServiceState::Running && state_ != ServiceState::Degraded)
        return;
    if (!refresh_handler_ || !refresh_gate_.try_begin(QStringLiteral("mt5-batch")))
        return;

    QVector<MonitorInstrument> rows;
    rows.reserve(watches_.size());
    for (const MonitorInstrument& instrument : watches_)
        rows.append(instrument);
    const QStringList batch = refresh_batch(rows);
    if (batch.isEmpty()) {
        refresh_gate_.finish(QStringLiteral("mt5-batch"));
        return;
    }
    const qint64 now = QDateTime::currentMSecsSinceEpoch();
    for (const QString& symbol : batch)
        health_[symbol].lastRefreshRequestMs = now;

    refresh_handler_(batch, [this](bool ok) {
        refresh_gate_.finish(QStringLiteral("mt5-batch"));
        if (!ok)
            set_state(ServiceState::Degraded);
        evaluate_health();
    });
    // A handler that never reports back must not wedge the gate forever.
    QTimer::singleShot(kRefreshWatchdogMs, this,
                       [this] { refresh_gate_.finish(QStringLiteral("mt5-batch")); });
}

Result<QVector<MonitorInstrument>> MonitorCoordinator::watchlist() const {
    return MonitorWatchRepository::instance().list_all();
}

Result<MonitorInstrument> MonitorCoordinator::add_instrument(const QString& symbol,
                                                             const QStringList& timeframes) {
    const QString trimmed = symbol.trimmed();
    if (trimmed.isEmpty())
        return Result<MonitorInstrument>::err("symbol is required");
    if (!watches_.contains(trimmed) && watches_.size() >= kMaxWatchedInstruments)
        return Result<MonitorInstrument>::err(
            QStringLiteral("watchlist limit (%1) reached").arg(kMaxWatchedInstruments).toStdString());
    for (const QString& timeframe : timeframes) {
        if (timeframe_seconds(timeframe) <= 0)
            return Result<MonitorInstrument>::err(
                QStringLiteral("unknown timeframe %1").arg(timeframe).toStdString());
    }
    MonitorInstrument instrument;
    instrument.symbol = trimmed;
    instrument.category = catalog_.category(trimmed);
    if (!timeframes.isEmpty())
        instrument.timeframes = timeframes;
    auto saved = MonitorWatchRepository::instance().upsert(instrument);
    if (saved.is_err())
        return saved;
    watches_.insert(saved.value().symbol, saved.value());
    health_.insert(saved.value().symbol, InstrumentHealth{});
    emit watchlist_changed();
    request_refresh();
    return saved;
}

Result<void> MonitorCoordinator::remove_instrument(const QString& id) {
    QString symbol;
    for (auto it = watches_.constBegin(); it != watches_.constEnd(); ++it) {
        if (it.value().id == id) {
            symbol = it.key();
            break;
        }
    }
    auto removed = MonitorWatchRepository::instance().remove(id);
    if (removed.is_err())
        return removed;
    if (!symbol.isEmpty()) {
        watches_.remove(symbol);
        health_.remove(symbol);
        // Purge every cached fingerprint of this instrument.
        latest_mtf_.remove(symbol);
        last_mtf_seq_.remove(symbol);
        last_message_hash_.remove(QStringLiteral("mtf:") + symbol);
        const QString provisional_prefix =
            QStringLiteral("smc:provisional:") + symbol + QLatin1Char(':');
        for (auto it = last_message_hash_.begin(); it != last_message_hash_.end();) {
            if (it.key().startsWith(provisional_prefix))
                it = last_message_hash_.erase(it);
            else
                ++it;
        }
        for (auto it = pending_provisional_.begin(); it != pending_provisional_.end();) {
            if (it.key().startsWith(symbol + QLatin1Char('|')))
                it = pending_provisional_.erase(it);
            else
                ++it;
        }
        for (auto it = flag_state_.begin(); it != flag_state_.end();) {
            if (it.key().startsWith(symbol + QLatin1Char('|')))
                it = flag_state_.erase(it);
            else
                ++it;
        }
        (void)MonitorEventRepository::instance().clear_flags(symbol + QLatin1Char('|'));
    }
    emit watchlist_changed();
    return Result<void>::ok();
}

Result<void> MonitorCoordinator::set_instrument_enabled(const QString& id, bool enabled) {
    auto updated = MonitorWatchRepository::instance().set_enabled(id, enabled);
    if (updated.is_err())
        return updated;
    for (auto it = watches_.begin(); it != watches_.end(); ++it) {
        if (it.value().id == id) {
            it.value().enabled = enabled;
            break;
        }
    }
    emit watchlist_changed();
    if (enabled)
        request_refresh();
    evaluate_health();
    return Result<void>::ok();
}

Result<void> MonitorCoordinator::set_timeframes(const QString& id, const QStringList& timeframes) {
    if (timeframes.isEmpty())
        return Result<void>::err("at least one timeframe is required");
    for (const QString& timeframe : timeframes) {
        if (timeframe_seconds(timeframe) <= 0)
            return Result<void>::err(
                QStringLiteral("unknown timeframe %1").arg(timeframe).toStdString());
    }
    auto updated = MonitorWatchRepository::instance().set_timeframes(id, timeframes);
    if (updated.is_err())
        return updated;
    for (auto it = watches_.begin(); it != watches_.end(); ++it) {
        if (it.value().id == id) {
            it.value().timeframes = timeframes;
            break;
        }
    }
    emit watchlist_changed();
    request_refresh();
    return Result<void>::ok();
}

InstrumentHealth MonitorCoordinator::health(const QString& symbol) const {
    if (health_.contains(symbol))
        return health_.value(symbol);
    MonitorInstrument instrument;
    instrument.symbol = symbol;
    return evaluate_instrument_health(instrument, !catalog_.empty(),
                                      catalog_.contains(symbol), 0,
                                      QDateTime::currentMSecsSinceEpoch(), 0, {}, {}, {});
}

QVector<InstrumentHealth> MonitorCoordinator::health_all() const {
    QVector<InstrumentHealth> rows;
    rows.reserve(health_.size());
    for (const InstrumentHealth& health : health_)
        rows.append(health);
    return rows;
}

} // namespace fincept::monitor
