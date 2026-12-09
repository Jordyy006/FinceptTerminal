#pragma once
// MonitorNotificationService - P4.5 persistence and delivery of monitoring
// notifications.
//
// Creates a local notification (SQLite) from real service transitions, then
// delivers it asynchronously through the EXISTING NotificationService
// providers (ntfy included). No second notification engine, no network call
// from the UI thread, no LLM, no order.
//
// A local row is not a delivered notification: deliveries are tracked per
// channel, claimed atomically, retried with a bounded backoff and recovered
// after a restart.

#include "monitor/MonitorNotification.h"
#include "monitor/MonitorNotificationStore.h"

#include <QHash>
#include <QObject>

class QTimer;

namespace fincept::monitor {

class MonitorNotificationService : public QObject {
    Q_OBJECT
  public:
    static MonitorNotificationService& instance();
    ~MonitorNotificationService() override;

    void start();
    void stop();
    bool started() const { return started_; }

    NotificationPolicy policy() const { return policy_; }
    void reload_policy();

    Result<QVector<NotificationRecord>> recent(int limit = 100) const;
    Result<QVector<NotificationRecord>> recent(int limit, const QString& symbol,
                                               const QString& category,
                                               const QString& status) const;
    Result<QVector<DeliveryRecord>> deliveries(const QString& notificationId) const;
    Result<int> count(const QString& status = {}) const;

  signals:
    void notification_recorded(const fincept::monitor::NotificationRecord& record);
    void delivery_changed(const QString& notificationId, const QString& channel,
                          const QString& status);
    void history_changed();

  private:
    MonitorNotificationService();

    void submit(const NotificationDecision& decision);
    void deliver(const NotificationRecord& record, const DeliveryRecord& delivery);
    void dispatch_due();
    void update_aggregate_status(const QString& notificationId);
    void on_event(const MonitorEvent& event);
    void on_health(const QString& symbol, const InstrumentHealth& health);
    void on_qualification(const QString& id, const QString& state);
    void on_job(const QString& jobId, const QString& state);
    void on_operational(const QString& message);

    NotificationPolicy policy_;
    QHash<QString, InstrumentHealth> health_state_;
    QHash<QString, QString> qualification_state_;
    QHash<QString, QString> job_state_;
    QTimer* retry_timer_ = nullptr;
    bool started_ = false;
};

} // namespace fincept::monitor
