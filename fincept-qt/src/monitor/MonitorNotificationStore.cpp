#include "monitor/MonitorNotificationStore.h"

#include "monitor/MonitorSchema.h"
#include "monitor/MonitorTypes.h"

#include <QDateTime>
#include <QSqlError>
#include <QSqlQuery>
#include <QVariantList>

#include <utility>

namespace fincept::monitor {

namespace {

QString now_iso() {
    return QDateTime::currentDateTimeUtc().toString(Qt::ISODate);
}

std::string query_error(const char* what, const QSqlQuery& query) {
    return QStringLiteral("%1: %2").arg(QLatin1String(what), query.lastError().text()).toStdString();
}

constexpr const char* kNotificationColumns =
    "id, dedup_key, symbol, category, event_type, priority, title, message, "
    "reference_type, reference_id, status, created_at";

NotificationRecord map_notification(QSqlQuery& query) {
    NotificationRecord row;
    row.id = query.value(0).toString();
    row.dedupKey = query.value(1).toString();
    row.symbol = query.value(2).toString();
    row.category = query.value(3).toString();
    row.eventType = query.value(4).toString();
    row.priority = query.value(5).toInt();
    row.title = query.value(6).toString();
    row.message = query.value(7).toString();
    row.referenceType = query.value(8).toString();
    row.referenceId = query.value(9).toString();
    row.status = query.value(10).toString();
    row.createdAt = query.value(11).toString();
    return row;
}

DeliveryRecord map_delivery(QSqlQuery& query) {
    DeliveryRecord row;
    row.id = query.value(0).toLongLong();
    row.notificationId = query.value(1).toString();
    row.channel = query.value(2).toString();
    row.status = query.value(3).toString();
    row.attempts = query.value(4).toInt();
    row.lastAttemptAt = query.value(5).toString();
    row.nextAttemptAt = query.value(6).toString();
    row.deliveredAt = query.value(7).toString();
    row.lastError = query.value(8).toString();
    return row;
}

constexpr const char* kDeliveryColumns =
    "id, notification_id, channel, status, attempts, last_attempt_at, next_attempt_at, "
    "delivered_at, last_error";

} // namespace

MonitorNotificationStore::MonitorNotificationStore(QSqlDatabase db) : db_(std::move(db)) {}

Result<void> MonitorNotificationStore::ensure_schema(QSqlDatabase& db) {
    for (int i = 0; i < kMonitorNotificationSchemaCount; ++i) {
        QSqlQuery query(db);
        if (!query.exec(QString::fromLatin1(kMonitorNotificationSchema[i])))
            return Result<void>::err(query_error("monitor notification schema", query));
    }
    return Result<void>::ok();
}

Result<bool> MonitorNotificationStore::insert(const NotificationRecord& record) {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "INSERT INTO monitor_notification (id, dedup_key, symbol, category, event_type, "
        "priority, title, message, reference_type, reference_id, status, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(dedup_key) DO NOTHING"));
    for (const QVariant& value :
         QVariantList{record.id, sql_text(record.dedupKey), record.symbol,
                      sql_text(record.category),
                      record.eventType, record.priority, record.title, record.message,
                      record.referenceType, record.referenceId, sql_text(record.status),
                      record.createdAt.isEmpty() ? now_iso() : record.createdAt})
        query.addBindValue(value);
    if (!query.exec())
        return Result<bool>::err(query_error("insert monitor_notification", query));
    return Result<bool>::ok(query.numRowsAffected() > 0);
}

Result<void> MonitorNotificationStore::ensure_delivery(const QString& notificationId,
                                                       const QString& channel) {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "INSERT INTO monitor_notification_delivery (notification_id, channel, status) "
        "VALUES (?,?, 'pending') ON CONFLICT(notification_id, channel) DO NOTHING"));
    query.addBindValue(notificationId);
    query.addBindValue(channel);
    if (!query.exec())
        return Result<void>::err(query_error("insert notification delivery", query));
    return Result<void>::ok();
}

Result<QVector<DeliveryRecord>> MonitorNotificationStore::deliveries(
    const QString& notificationId) const {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral("SELECT ") + QString::fromLatin1(kDeliveryColumns) +
                  QStringLiteral(" FROM monitor_notification_delivery "
                                 "WHERE notification_id = ? ORDER BY id"));
    query.addBindValue(notificationId);
    if (!query.exec())
        return Result<QVector<DeliveryRecord>>::err(query_error("list deliveries", query));
    QVector<DeliveryRecord> rows;
    while (query.next())
        rows.append(map_delivery(query));
    return Result<QVector<DeliveryRecord>>::ok(std::move(rows));
}

Result<QVector<DeliveryRecord>> MonitorNotificationStore::due_deliveries(int limit) const {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral("SELECT ") + QString::fromLatin1(kDeliveryColumns) +
                  QStringLiteral(" FROM monitor_notification_delivery "
                                 "WHERE status = 'pending' "
                                 "AND (next_attempt_at IS NULL OR next_attempt_at <= ?) "
                                 "ORDER BY id LIMIT ?"));
    query.addBindValue(now_iso());
    query.addBindValue(qMax(1, limit));
    if (!query.exec())
        return Result<QVector<DeliveryRecord>>::err(query_error("due deliveries", query));
    QVector<DeliveryRecord> rows;
    while (query.next())
        rows.append(map_delivery(query));
    return Result<QVector<DeliveryRecord>>::ok(std::move(rows));
}

Result<bool> MonitorNotificationStore::claim_delivery(qint64 id) {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "UPDATE monitor_notification_delivery SET status = 'sending', last_attempt_at = ? "
        "WHERE id = ? AND status = 'pending'"));
    query.addBindValue(now_iso());
    query.addBindValue(id);
    if (!query.exec())
        return Result<bool>::err(query_error("claim delivery", query));
    return Result<bool>::ok(query.numRowsAffected() == 1);
}

Result<void> MonitorNotificationStore::finish_delivery(qint64 id, const QString& status,
                                                       const QString& error,
                                                       const QString& nextAttemptAt) {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "UPDATE monitor_notification_delivery SET status = ?, attempts = attempts + 1, "
        "last_error = ?, next_attempt_at = ?, delivered_at = ? WHERE id = ?"));
    query.addBindValue(status);
    query.addBindValue(error);
    query.addBindValue(nextAttemptAt);
    query.addBindValue(status == QStringLiteral("delivered") ? now_iso() : QString());
    query.addBindValue(id);
    if (!query.exec())
        return Result<void>::err(query_error("finish delivery", query));
    return Result<void>::ok();
}

Result<void> MonitorNotificationStore::release_sending() {
    QSqlQuery query(db_);
    if (!query.exec(QStringLiteral(
            "UPDATE monitor_notification_delivery SET status = 'pending' "
            "WHERE status = 'sending'")))
        return Result<void>::err(query_error("release sending deliveries", query));
    return Result<void>::ok();
}

Result<void> MonitorNotificationStore::set_notification_status(const QString& id,
                                                               const QString& status) {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral("UPDATE monitor_notification SET status = ? WHERE id = ?"));
    query.addBindValue(status);
    query.addBindValue(id);
    if (!query.exec())
        return Result<void>::err(query_error("update notification status", query));
    return Result<void>::ok();
}

Result<NotificationRecord> MonitorNotificationStore::get(const QString& id) const {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral("SELECT ") + QString::fromLatin1(kNotificationColumns) +
                  QStringLiteral(" FROM monitor_notification WHERE id = ?"));
    query.addBindValue(id);
    if (!query.exec())
        return Result<NotificationRecord>::err(query_error("get notification", query));
    if (!query.next())
        return Result<NotificationRecord>::err("Not found");
    return Result<NotificationRecord>::ok(map_notification(query));
}

Result<QVector<NotificationRecord>> MonitorNotificationStore::recent(int limit) const {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral("SELECT ") + QString::fromLatin1(kNotificationColumns) +
                  QStringLiteral(" FROM monitor_notification ORDER BY created_at DESC LIMIT ?"));
    query.addBindValue(qMax(1, limit));
    if (!query.exec())
        return Result<QVector<NotificationRecord>>::err(query_error("list notifications", query));
    QVector<NotificationRecord> rows;
    while (query.next())
        rows.append(map_notification(query));
    return Result<QVector<NotificationRecord>>::ok(std::move(rows));
}

Result<QVector<NotificationRecord>> MonitorNotificationStore::recent(
    int limit, const QString& symbol, const QString& category, const QString& status) const {
    QString sql = QStringLiteral("SELECT ") + QString::fromLatin1(kNotificationColumns) +
                  QStringLiteral(" FROM monitor_notification WHERE 1=1");
    QVariantList params;
    if (!symbol.isEmpty()) {
        sql += QStringLiteral(" AND symbol = ?");
        params << symbol;
    }
    if (!category.isEmpty()) {
        sql += QStringLiteral(" AND category = ?");
        params << category;
    }
    if (!status.isEmpty()) {
        sql += QStringLiteral(" AND status = ?");
        params << status;
    }
    sql += QStringLiteral(" ORDER BY created_at DESC LIMIT ?");
    params << qMax(1, limit);
    QSqlQuery query(db_);
    query.prepare(sql);
    for (const QVariant& value : params)
        query.addBindValue(value);
    if (!query.exec())
        return Result<QVector<NotificationRecord>>::err(query_error("filter notifications", query));
    QVector<NotificationRecord> rows;
    while (query.next())
        rows.append(map_notification(query));
    return Result<QVector<NotificationRecord>>::ok(std::move(rows));
}

Result<qint64> MonitorNotificationStore::last_notification_ms(const QString& symbol) const {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "SELECT MAX(created_at) FROM monitor_notification WHERE symbol = ?"));
    query.addBindValue(symbol);
    if (!query.exec() || !query.next())
        return Result<qint64>::err(query_error("last notification", query));
    const QString text = query.value(0).toString();
    if (text.isEmpty())
        return Result<qint64>::ok(-1);
    const QDateTime at = QDateTime::fromString(text, Qt::ISODate);
    return Result<qint64>::ok(at.isValid() ? at.toMSecsSinceEpoch() : -1);
}

Result<int> MonitorNotificationStore::count(const QString& status) const {
    QSqlQuery query(db_);
    if (status.isEmpty()) {
        query.prepare(QStringLiteral("SELECT COUNT(*) FROM monitor_notification"));
    } else {
        query.prepare(QStringLiteral("SELECT COUNT(*) FROM monitor_notification WHERE status = ?"));
        query.addBindValue(status);
    }
    if (!query.exec() || !query.next())
        return Result<int>::err(query_error("count notifications", query));
    return Result<int>::ok(query.value(0).toInt());
}

} // namespace fincept::monitor
