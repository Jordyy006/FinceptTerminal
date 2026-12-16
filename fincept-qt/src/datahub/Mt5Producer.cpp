#include "datahub/Mt5Producer.h"

#include "datahub/DataHub.h"
#include "python/PythonRunner.h"

#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSet>
#include <QVariantList>
#include <QVariantMap>

namespace fincept::datahub {

namespace {

constexpr const char* kMt5Script = "custom/data_providers/mt5/mt5_provider.py";
// H4 context, H1 intermediate, M15 setup, M5 confirmation, M1 trigger.
constexpr const char* kMtfTimeframes = "H4,H1,M15,M5,M1";

QJsonObject parse_result(const python::PythonResult& r, QString* error) {
    if (!r.success) {
        *error = r.error.isEmpty() ? QStringLiteral("MT5 script failed") : r.error;
        return {};
    }
    const QString json = python::extract_json(r.output).trimmed();
    const QJsonDocument doc = QJsonDocument::fromJson(json.toUtf8());
    if (!doc.isObject()) {
        *error = QStringLiteral("invalid MT5 JSON output");
        return {};
    }
    const QJsonObject obj = doc.object();
    if (obj.contains("error")) {
        *error = obj.value("error").toString();
        return {};
    }
    return obj;
}

} // namespace

Mt5Producer::Mt5Producer(QObject* parent) : QObject(parent) {}

QStringList Mt5Producer::topic_patterns() const {
    return {"smc:candle:*", "smc:analysis:*", "smc:provisional:*", "smc:mtf:*", "smc:account:*",
            "mt5:symbols*"};
}

void Mt5Producer::refresh(const QStringList& topics) {
    QSet<QString> snapshots;
    QSet<QString> mtf_symbols;

    for (const QString& topic : topics) {
        if (topic.startsWith("mt5:symbols")) {
            // The :manual suffix is the UI's Refresh button: bypass the cache.
            fetch_symbols(topic.endsWith(QStringLiteral(":manual")));
            continue;
        }
        if (topic.startsWith("smc:candle:") || topic.startsWith("smc:analysis:")) {
            const QStringList parts = topic.split(QLatin1Char(':'));
            if (parts.size() != 4 || parts.at(2).isEmpty() || parts.at(3).isEmpty())
                continue;
            snapshots.insert(parts.at(2) + QLatin1Char('|') + parts.at(3));
        } else if (topic.startsWith("smc:mtf:")) {
            const QString symbol = topic.mid(QStringLiteral("smc:mtf:").size());
            if (!symbol.isEmpty())
                mtf_symbols.insert(symbol);
        } else if (topic.startsWith("smc:account:")) {
            fetch_account(topic.mid(QStringLiteral("smc:account:").size()));
        }
    }

    for (const QString& key : snapshots) {
        const QStringList parts = key.split(QLatin1Char('|'));
        if (parts.size() == 2)
            fetch_snapshot(parts.at(0), parts.at(1));
    }
    for (const QString& symbol : mtf_symbols)
        fetch_mtf(symbol);
}

void Mt5Producer::fetch_snapshot(const QString& symbol, const QString& timeframe) {
    const QString candle_topic = QStringLiteral("smc:candle:%1:%2").arg(symbol, timeframe);
    const QString analysis_topic = QStringLiteral("smc:analysis:%1:%2").arg(symbol, timeframe);
    const QString provisional_topic = QStringLiteral("smc:provisional:%1:%2").arg(symbol, timeframe);

    python::PythonRunner::instance().run(
        kMt5Script,
        {"--symbol", symbol, "--timeframe", timeframe, "--count", "300", "--analyze"},
        [this, candle_topic, analysis_topic, provisional_topic](python::PythonResult r) {
            QString error;
            const QJsonObject obj = parse_result(r, &error);
            if (!error.isEmpty()) {
                fail(candle_topic, error);
                fail(analysis_topic, error);
                return;
            }

            QVariantList candles;
            const QJsonArray rows = obj.value("candles").toArray();
            candles.reserve(rows.size());
            for (const QJsonValue& row : rows)
                candles.append(row.toObject().toVariantMap());

            if (candles.isEmpty()) {
                fail(candle_topic, QStringLiteral("MT5 returned no candles"));
                fail(analysis_topic, QStringLiteral("MT5 returned no candles"));
                return;
            }

            auto& hub = DataHub::instance();
            // Includes the forming bar (is_closed=false) for the chart; the
            // analysis below only ever sees closed candles.
            hub.publish(candle_topic, candles);
            hub.publish(analysis_topic, obj.value("analysis").toObject().toVariantMap());
            hub.publish(provisional_topic, obj.value("provisional").toArray().toVariantList());
        });
}

void Mt5Producer::publish_mtf_result(const QString& symbol, const QJsonObject& result) {
    auto& hub = DataHub::instance();
    // Republish each timeframe's analysis so the chart tab can switch
    // timeframe without a new MT5 round trip.
    const QJsonObject per_tf = result.value("timeframes").toObject();
    for (auto it = per_tf.begin(); it != per_tf.end(); ++it) {
        const QJsonObject entry = it.value().toObject();
        if (entry.contains("analysis"))
            hub.publish(QStringLiteral("smc:analysis:%1:%2").arg(symbol, it.key()),
                        entry.value("analysis").toVariant());
        if (entry.contains("provisional"))
            hub.publish(QStringLiteral("smc:provisional:%1:%2").arg(symbol, it.key()),
                        entry.value("provisional").toVariant());
        // The batch already fetched these candles: publish them so the
        // monitor can run the Validator without a second MT5 process.
        if (entry.contains("candles"))
            hub.publish(QStringLiteral("smc:candle:%1:%2").arg(symbol, it.key()),
                        entry.value("candles").toArray().toVariantList());
    }
    // Consumers (Monitor health/UI, SMC Lab) read the verdict shape at the
    // top level: bias/alignment/verdict/context/... plus per-timeframe
    // bias/stale. The provider nests that verdict under "mtf" and puts the
    // candle-carrying per-TF entries (used above for the side topics) under
    // "timeframes"; publish the verdict merged over the wrapper so every
    // consumer sees one contract.
    QVariantMap payload = result.toVariantMap();
    const QVariantMap verdict = result.value("mtf").toObject().toVariantMap();
    for (auto it = verdict.begin(); it != verdict.end(); ++it)
        payload.insert(it.key(), it.value());
    if (!payload.contains(QStringLiteral("symbol")))
        payload.insert(QStringLiteral("symbol"), symbol);
    hub.publish(QStringLiteral("smc:mtf:%1").arg(symbol), payload);
}

void Mt5Producer::fetch_mtf(const QString& symbol) {
    const QString topic = QStringLiteral("smc:mtf:%1").arg(symbol);
    python::PythonRunner::instance().run(
        kMt5Script,
        {"--symbol", symbol, "--mtf", kMtfTimeframes, "--count", "300"},
        [this, symbol, topic](python::PythonResult r) {
            QString error;
            const QJsonObject obj = parse_result(r, &error);
            if (!error.isEmpty()) {
                fail(topic, error);
                return;
            }
            publish_mtf_result(symbol, obj);
        });
}

void Mt5Producer::refresh_watchlist(const QStringList& symbols, std::function<void(bool)> done) {
    if (symbols.isEmpty()) {
        if (done)
            done(true);
        return;
    }
    if (batch_in_flight_) { // coalesce to the latest list
        pending_batch_ = symbols;
        pending_batch_done_ = std::move(done);
        return;
    }
    batch_in_flight_ = true;
    QJsonObject request;
    request.insert(QStringLiteral("symbols"), QJsonArray::fromStringList(symbols));
    request.insert(QStringLiteral("timeframes"), QString::fromLatin1(kMtfTimeframes));
    request.insert(QStringLiteral("count"), 300);
    python::PythonRunner::instance().run(
        kMt5Script, {"--mtf-batch"},
        [this, done = std::move(done)](python::PythonResult r) {
            batch_in_flight_ = false;
            QString error;
            const QJsonObject obj = parse_result(r, &error);
            bool ok = error.isEmpty();
            if (ok) {
                const QJsonObject received = obj.value(QStringLiteral("symbols")).toObject();
                for (auto it = received.begin(); it != received.end(); ++it)
                    publish_mtf_result(it.key(), it.value().toObject());
                const QJsonObject errors = obj.value(QStringLiteral("errors")).toObject();
                for (auto it = errors.begin(); it != errors.end(); ++it)
                    fail(QStringLiteral("smc:mtf:%1").arg(it.key()), it.value().toString());
                ok = !received.isEmpty();
            } else {
                fail(QStringLiteral("mt5:watchlist"), error);
            }
            if (done)
                done(ok);
            if (!pending_batch_.isEmpty()) {
                const QStringList next = pending_batch_;
                auto next_done = pending_batch_done_;
                pending_batch_.clear();
                pending_batch_done_ = nullptr;
                refresh_watchlist(next, std::move(next_done));
            }
        },
        {}, QJsonDocument(request).toJson(QJsonDocument::Compact));
}

void Mt5Producer::fetch_account(const QString& account_id) {
    const QString topic = QStringLiteral("smc:account:%1").arg(account_id);
    python::PythonRunner::instance().run(
        kMt5Script, {"--account"},
        [this, topic](python::PythonResult r) {
            QString error;
            const QJsonObject obj = parse_result(r, &error);
            if (!error.isEmpty()) {
                fail(topic, error);
                return;
            }
            DataHub::instance().publish(topic, obj.toVariantMap());
        });
}

void Mt5Producer::fail(const QString& topic, const QString& error) {
    DataHub::instance().publish_error(topic, error);
}

void Mt5Producer::fetch_symbols(bool force) {
    constexpr int kCacheSeconds = 60;
    if (!force && !symbols_cache_.isEmpty() && symbols_fetched_at_.isValid() &&
        symbols_fetched_at_.secsTo(QDateTime::currentDateTimeUtc()) < kCacheSeconds) {
        DataHub::instance().publish(QStringLiteral("mt5:symbols"), symbols_cache_);
        return;
    }
    python::PythonRunner::instance().run(
        kMt5Script, {"--symbols", "--group", "*"},
        [this](python::PythonResult r) {
            QString error;
            const QJsonObject obj = parse_result(r, &error);
            if (!error.isEmpty()) {
                fail(QStringLiteral("mt5:symbols"), error);
                return;
            }
            symbols_cache_ = obj.toVariantMap();
            symbols_fetched_at_ = QDateTime::currentDateTimeUtc();
            DataHub::instance().publish(QStringLiteral("mt5:symbols"), symbols_cache_);
        });
}

} // namespace fincept::datahub
