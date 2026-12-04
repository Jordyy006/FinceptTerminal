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
constexpr const char* kMtfTimeframes = "H1,M15,M5";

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
    return {"smc:candle:*", "smc:analysis:*", "smc:mtf:*", "smc:account:*"};
}

void Mt5Producer::refresh(const QStringList& topics) {
    QSet<QString> snapshots;
    QSet<QString> mtf_symbols;

    for (const QString& topic : topics) {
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

    python::PythonRunner::instance().run(
        kMt5Script,
        {"--symbol", symbol, "--timeframe", timeframe, "--count", "300", "--analyze"},
        [this, candle_topic, analysis_topic](python::PythonResult r) {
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
            hub.publish(candle_topic, candles);
            hub.publish(analysis_topic, obj.value("analysis").toObject().toVariantMap());
        });
}

void Mt5Producer::fetch_mtf(const QString& symbol) {
    const QString topic = QStringLiteral("smc:mtf:%1").arg(symbol);
    python::PythonRunner::instance().run(
        kMt5Script,
        {"--symbol", symbol, "--mtf", kMtfTimeframes, "--count", "300"},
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

} // namespace fincept::datahub
