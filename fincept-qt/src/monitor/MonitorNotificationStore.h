#pragma once
// MonitorNotificationStore - SQL for the P4.5 notification history and its
// per-channel deliveries, over an injected QSqlDatabase.

#include "core/result/Result.h"

#include <QSqlDatabase>
#include <QString>
#include <QVector>

namespace fincept::monitor {

struct NotificationRecord {
    QString id;
    QString dedupKey;
    QString symbol;
    QString category;
    QString eventType;
    int priority = 0;
    QString title;
    QString message;
    QString referenceType;
    QString referenceId;
    QString status = QStringLiteral("recorded");
    QString createdAt;
};

struct DeliveryRecord {
    qint64 id = 0;
    QString notificationId;
    QString channel;
    QString status;
    int attempts = 0;
    QString lastAttemptAt;
    QString nextAttemptAt;
    QString deliveredAt;
    QString lastError;
};

class MonitorNotificationStore {
  public:
    explicit MonitorNotificationStore(QSqlDatabase db);
    static Result<void> ensure_schema(QSqlDatabase& db);

    /// False when the semantic key already exists (deduplication).
    Result<bool> insert(const NotificationRecord& record);
    Result<void> ensure_delivery(const QString& notificationId, const QString& channel);
    Result<QVector<DeliveryRecord>> deliveries(const QString& notificationId) const;
    /// Pending deliveries whose next attempt is due, oldest first.
    Result<QVector<DeliveryRecord>> due_deliveries(int limit = 20) const;
    /// Atomic: true for exactly one caller.
    Result<bool> claim_delivery(qint64 id);
    Result<void> finish_delivery(qint64 id, const QString& status, const QString& error,
                                 const QString& nextAttemptAt);
    /// A crash leaves rows "sending": they go back to pending at startup.
    Result<void> release_sending();

    Result<void> set_notification_status(const QString& id, const QString& status);
    Result<NotificationRecord> get(const QString& id) const;
    Result<QVector<NotificationRecord>> recent(int limit = 100) const;
    Result<QVector<NotificationRecord>> recent(int limit, const QString& symbol,
                                              const QString& category,
                                              const QString& status) const;
    /// Milliseconds since epoch of the last notification for `symbol`, or -1.
    Result<qint64> last_notification_ms(const QString& symbol) const;
    Result<int> count(const QString& status = {}) const;

  private:
    QSqlDatabase db_;
};

} // namespace fincept::monitor
