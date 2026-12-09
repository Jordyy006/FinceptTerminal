#include "monitor/MonitorEventStore.h"

#include "monitor/MonitorSchema.h"
#include "monitor/MonitorTypes.h"

#include <QDateTime>
#include <QJsonDocument>
#include <QSqlError>

#include <utility>

namespace fincept::monitor {

namespace {

QString now_iso() {
    return QDateTime::currentDateTimeUtc().toString(Qt::ISODate);
}

std::string query_error(const char* what, const QSqlQuery& query) {
    return QStringLiteral("%1: %2").arg(QLatin1String(what), query.lastError().text()).toStdString();
}

constexpr const char* kSelectColumns =
    "SELECT id, dedup_key, symbol, category, timeframe, event_type, direction, level, "
    "zone_low, zone_high, event_time, detected_at, as_of, source_topic, source_component, "
    "source_reference, confirmation_status, candle_closed, data_quality, priority, "
    "payload_version, payload FROM monitor_event";

QVariant optional_number(const std::optional<double>& value) {
    return value ? QVariant(*value) : QVariant(); // invalid QVariant binds SQL NULL
}

QString json_text(const QJsonObject& object) {
    return QString::fromUtf8(QJsonDocument(object).toJson(QJsonDocument::Compact));
}

QJsonObject json_object(const QString& text) {
    return QJsonDocument::fromJson(text.toUtf8()).object();
}

} // namespace

MonitorEventStore::MonitorEventStore(QSqlDatabase db) : db_(std::move(db)) {}

Result<void> MonitorEventStore::ensure_schema(QSqlDatabase& db) {
    for (int i = 0; i < kMonitorEventSchemaCount; ++i) {
        QSqlQuery query(db);
        if (!query.exec(QString::fromLatin1(kMonitorEventSchema[i])))
            return Result<void>::err(query_error("monitor event schema", query));
    }
    return Result<void>::ok();
}

MonitorEvent MonitorEventStore::map_row(QSqlQuery& query) {
    MonitorEvent event;
    event.eventId = query.value(0).toString();
    event.dedupKey = query.value(1).toString();
    event.instrument = query.value(2).toString();
    event.category = query.value(3).toString();
    event.timeframe = query.value(4).toString();
    event.eventType = query.value(5).toString();
    event.direction = query.value(6).toString();
    if (!query.value(7).isNull())
        event.level = query.value(7).toDouble();
    if (!query.value(8).isNull())
        event.zoneLow = query.value(8).toDouble();
    if (!query.value(9).isNull())
        event.zoneHigh = query.value(9).toDouble();
    event.eventTimeUtc = query.value(10).toString();
    event.detectedAtUtc = query.value(11).toString();
    event.asOfUtc = query.value(12).toString();
    event.sourceTopic = query.value(13).toString();
    event.sourceComponent = query.value(14).toString();
    event.sourceReference = query.value(15).toString();
    event.confirmationStatus = query.value(16).toString();
    event.candleClosed = query.value(17).toInt() != 0;
    event.dataQuality = json_object(query.value(18).toString());
    event.priority = query.value(19).toInt();
    event.payloadVersion = query.value(20).toInt();
    event.payload = json_object(query.value(21).toString());
    return event;
}

Result<MonitorEvent> MonitorEventStore::get_by_dedup(const QString& key) const {
    QSqlQuery query(db_);
    query.prepare(QString::fromLatin1(kSelectColumns) + QStringLiteral(" WHERE dedup_key = ?"));
    query.addBindValue(key);
    if (!query.exec())
        return Result<MonitorEvent>::err(query_error("get monitor_event", query));
    if (!query.next())
        return Result<MonitorEvent>::err("Not found");
    return Result<MonitorEvent>::ok(map_row(query));
}

Result<MonitorEvent> MonitorEventStore::get(const QString& id) const {
    QSqlQuery query(db_);
    query.prepare(QString::fromLatin1(kSelectColumns) + QStringLiteral(" WHERE id = ?"));
    query.addBindValue(id);
    if (!query.exec())
        return Result<MonitorEvent>::err(query_error("get monitor_event by id", query));
    if (!query.next())
        return Result<MonitorEvent>::err("Not found");
    return Result<MonitorEvent>::ok(map_row(query));
}

Result<MonitorEventStore::RecordResult> MonitorEventStore::record(const MonitorEvent& event) {
    if (event.dedupKey.isEmpty() || event.eventId.isEmpty())
        return Result<RecordResult>::err("event needs an id and a dedup key");
    const QString now = now_iso();
    auto existing = get_by_dedup(event.dedupKey);

    if (existing.is_err()) {
        if (!db_.transaction())
            return Result<RecordResult>::err(
                QStringLiteral("cannot begin transaction: %1").arg(db_.lastError().text()).toStdString());
        QSqlQuery query(db_);
        query.prepare(QStringLiteral(
            "INSERT INTO monitor_event (id, dedup_key, symbol, category, timeframe, event_type, "
            "direction, level, zone_low, zone_high, event_time, detected_at, as_of, source_topic, "
            "source_component, source_reference, confirmation_status, candle_closed, data_quality, "
            "priority, payload_version, payload, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"));
        query.addBindValue(event.eventId);
        query.addBindValue(event.dedupKey);
        query.addBindValue(sql_text(event.instrument));
        query.addBindValue(sql_text(event.category));
        query.addBindValue(sql_text(event.timeframe));
        query.addBindValue(sql_text(event.eventType));
        query.addBindValue(sql_text(event.direction));
        query.addBindValue(optional_number(event.level));
        query.addBindValue(optional_number(event.zoneLow));
        query.addBindValue(optional_number(event.zoneHigh));
        query.addBindValue(event.eventTimeUtc.isEmpty() ? QVariant() : QVariant(event.eventTimeUtc));
        query.addBindValue(event.detectedAtUtc);
        query.addBindValue(event.asOfUtc);
        query.addBindValue(event.sourceTopic);
        query.addBindValue(event.sourceComponent);
        query.addBindValue(event.sourceReference);
        query.addBindValue(sql_text(event.confirmationStatus));
        query.addBindValue(event.candleClosed ? 1 : 0);
        query.addBindValue(json_text(event.dataQuality));
        query.addBindValue(event.priority);
        query.addBindValue(event.payloadVersion);
        query.addBindValue(json_text(event.payload));
        query.addBindValue(now);
        query.addBindValue(now);
        if (!query.exec()) {
            const std::string error = query_error("insert monitor_event", query);
            db_.rollback();
            // A concurrent delivery may have inserted the same key first:
            // that is a Duplicate, not a database error.
            auto raced = get_by_dedup(event.dedupKey);
            if (raced.is_ok())
                return Result<RecordResult>::ok({EventRecordOutcome::Duplicate, raced.value()});
            return Result<RecordResult>::err(error);
        }

        QSqlQuery history(db_);
        history.prepare(QStringLiteral(
            "INSERT INTO monitor_event_history (event_id, from_status, to_status, at, detail) "
            "VALUES (?, NULL, ?, ?, ?)"));
        history.addBindValue(event.eventId);
        history.addBindValue(event.confirmationStatus);
        history.addBindValue(now);
        history.addBindValue(QStringLiteral("detected"));
        if (!history.exec()) {
            const std::string error = query_error("insert monitor_event_history", history);
            db_.rollback();
            return Result<RecordResult>::err(error);
        }
        if (!db_.commit()) {
            const std::string error =
                QStringLiteral("commit monitor_event: %1").arg(db_.lastError().text()).toStdString();
            db_.rollback();
            return Result<RecordResult>::err(error);
        }
        return Result<RecordResult>::ok({EventRecordOutcome::Inserted, event});
    }

    const MonitorEvent current = existing.value();
    if (event_rank(event.confirmationStatus) <= event_rank(current.confirmationStatus))
        return Result<RecordResult>::ok({EventRecordOutcome::Duplicate, current});

    // Status only: provenance, timestamps and payload of the first detection
    // stay untouched.
    if (!db_.transaction())
        return Result<RecordResult>::err(
            QStringLiteral("cannot begin transaction: %1").arg(db_.lastError().text()).toStdString());
    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "UPDATE monitor_event SET confirmation_status = ?, updated_at = ? WHERE dedup_key = ?"));
    query.addBindValue(event.confirmationStatus);
    query.addBindValue(now);
    query.addBindValue(event.dedupKey);
    if (!query.exec()) {
        const std::string error = query_error("update monitor_event status", query);
        db_.rollback();
        return Result<RecordResult>::err(error);
    }

    QSqlQuery history(db_);
    history.prepare(QStringLiteral(
        "INSERT INTO monitor_event_history (event_id, from_status, to_status, at, detail) "
        "VALUES (?, ?, ?, ?, ?)"));
    history.addBindValue(current.eventId);
    history.addBindValue(current.confirmationStatus);
    history.addBindValue(event.confirmationStatus);
    history.addBindValue(now);
    history.addBindValue(QStringLiteral("status upgrade"));
    if (!history.exec()) {
        const std::string error = query_error("insert monitor_event_history", history);
        db_.rollback();
        return Result<RecordResult>::err(error);
    }
    if (!db_.commit()) {
        const std::string error =
            QStringLiteral("commit monitor_event status: %1").arg(db_.lastError().text()).toStdString();
        db_.rollback();
        return Result<RecordResult>::err(error);
    }

    auto updated = get_by_dedup(event.dedupKey);
    if (updated.is_err())
        return Result<RecordResult>::err(updated.error());
    return Result<RecordResult>::ok({EventRecordOutcome::StatusUpdated, updated.value()});
}

Result<QVector<MonitorEvent>> MonitorEventStore::recent(int limit,
                                                        const QString& symbol) const {
    QSqlQuery query(db_);
    QString sql = QString::fromLatin1(kSelectColumns);
    if (!symbol.isEmpty())
        sql += QStringLiteral(" WHERE symbol = ?");
    sql += QStringLiteral(" ORDER BY created_at DESC, rowid DESC LIMIT ?");
    query.prepare(sql);
    if (!symbol.isEmpty())
        query.addBindValue(symbol);
    query.addBindValue(qMax(1, limit));
    if (!query.exec())
        return Result<QVector<MonitorEvent>>::err(query_error("list monitor_event", query));
    QVector<MonitorEvent> rows;
    while (query.next())
        rows.append(map_row(query));
    return Result<QVector<MonitorEvent>>::ok(std::move(rows));
}

Result<int> MonitorEventStore::history_count(const QString& eventId) const {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "SELECT COUNT(*) FROM monitor_event_history WHERE event_id = ?"));
    query.addBindValue(eventId);
    if (!query.exec() || !query.next())
        return Result<int>::err(query_error("count monitor_event_history", query));
    return Result<int>::ok(query.value(0).toInt());
}

Result<QHash<QString, bool>> MonitorEventStore::flags() const {
    QSqlQuery query(db_);
    if (!query.exec(QStringLiteral("SELECT scope_key, active FROM monitor_flag_state")))
        return Result<QHash<QString, bool>>::err(query_error("list monitor_flag_state", query));
    QHash<QString, bool> rows;
    while (query.next())
        rows.insert(query.value(0).toString(), query.value(1).toInt() != 0);
    return Result<QHash<QString, bool>>::ok(std::move(rows));
}

Result<void> MonitorEventStore::set_flag(const QString& key, bool active) {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "INSERT INTO monitor_flag_state (scope_key, active, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(scope_key) DO UPDATE SET active=excluded.active, "
        "updated_at=excluded.updated_at"));
    query.addBindValue(key);
    query.addBindValue(active ? 1 : 0);
    query.addBindValue(now_iso());
    if (!query.exec())
        return Result<void>::err(query_error("set monitor flag", query));
    return Result<void>::ok();
}

Result<void> MonitorEventStore::clear_flags(const QString& prefix) {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral("DELETE FROM monitor_flag_state WHERE scope_key LIKE ?"));
    query.addBindValue(prefix + QLatin1Char('%'));
    if (!query.exec())
        return Result<void>::err(query_error("clear monitor flags", query));
    return Result<void>::ok();
}

} // namespace fincept::monitor
