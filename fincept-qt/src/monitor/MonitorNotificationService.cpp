#include "monitor/MonitorNotificationService.h"

#include "monitor/MonitorCoordinator.h"
#include "monitor/MonitorQualificationService.h"
#include "services/notifications/NotificationService.h"
#include "storage/repositories/MonitorQualificationRepository.h"

#include <QDateTime>
#include <QJsonObject>
#include <QTimer>
#include <QUuid>

namespace fincept::monitor {

namespace {

MonitorNotificationStore store() {
    return MonitorNotificationStore(Database::instance().connection());
}

QString new_id() {
    return QUuid::createUuid().toString(QUuid::WithoutBraces);
}

qint64 now_ms() {
    return QDateTime::currentMSecsSinceEpoch();
}

} // namespace

MonitorNotificationService& MonitorNotificationService::instance() {
    static MonitorNotificationService service;
    return service;
}

MonitorNotificationService::MonitorNotificationService() {
    retry_timer_ = new QTimer(this);
    retry_timer_->setInterval(30 * 1000);
    connect(retry_timer_, &QTimer::timeout, this, &MonitorNotificationService::dispatch_due);
}

MonitorNotificationService::~MonitorNotificationService() {
    if (retry_timer_)
        retry_timer_->stop();
}

void MonitorNotificationService::start() {
    if (started_)
        return;
    started_ = true;
    policy_ = load_notification_policy();
    auto db = store();
    (void)db.release_sending(); // a crash left rows "sending": back to pending

    auto& coordinator = MonitorCoordinator::instance();
    for (const InstrumentHealth& health : coordinator.health_all())
        health_state_.insert(health.symbol, health);

    const auto qualifications = MonitorQualificationRepository::instance().recent(100);
    if (qualifications.is_ok()) {
        for (const QJsonObject& row : qualifications.value()) {
            qualification_state_.insert(row.value(QStringLiteral("qualification_id")).toString(),
                                        row.value(QStringLiteral("state")).toString());
        }
    }
    const auto jobs = MonitorQualificationRepository::instance().jobs({}, 200);
    if (jobs.is_ok()) {
        for (const ResearchJob& job : jobs.value())
            job_state_.insert(job.id, job.state);
    }

    connect(&coordinator, &MonitorCoordinator::event_detected, this,
            [this](const MonitorEvent& event) { on_event(event); });
    connect(&coordinator, &MonitorCoordinator::event_confirmed, this,
            [this](const MonitorEvent& event) { on_event(event); });
    connect(&coordinator, &MonitorCoordinator::event_provisional, this,
            [this](const MonitorEvent& event) { on_event(event); });
    connect(&coordinator, &MonitorCoordinator::event_invalidated, this,
            [this](const MonitorEvent& event) { on_event(event); });
    connect(&coordinator, &MonitorCoordinator::instrument_health_changed, this,
            [this](const QString& symbol, const InstrumentHealth& health) {
                on_health(symbol, health);
            });
    connect(&coordinator, &MonitorCoordinator::error_occurred, this,
            [this](const QString& message) { on_operational(message); });

    auto& qualification = MonitorQualificationService::instance();
    connect(&qualification, &MonitorQualificationService::qualification_updated, this,
            [this](const QString& id, const QString& state) { on_qualification(id, state); });
    connect(&qualification, &MonitorQualificationService::research_job_changed, this,
            [this](const QString& jobId, const QString& state) { on_job(jobId, state); });
    connect(&qualification, &MonitorQualificationService::error_occurred, this,
            [this](const QString& message) { on_operational(message); });

    retry_timer_->start();
    dispatch_due();
}

void MonitorNotificationService::stop() {
    started_ = false;
    if (retry_timer_)
        retry_timer_->stop();
    disconnect(&MonitorCoordinator::instance(), nullptr, this, nullptr);
    disconnect(&MonitorQualificationService::instance(), nullptr, this, nullptr);
}

void MonitorNotificationService::reload_policy() { policy_ = load_notification_policy(); }

void MonitorNotificationService::submit(const NotificationDecision& decision) {
    if (!started_ || !decision.notify)
        return;
    const auto db = store();
    const auto last = db.last_notification_ms(decision.symbol);
    const qint64 seconds = (last.is_ok() && last.value() >= 0)
                               ? (now_ms() - last.value()) / 1000
                               : -1;
    if (!cooldown_allows(decision, policy_.cooldownSeconds, seconds))
        return;

    NotificationRecord record;
    record.id = new_id();
    record.dedupKey = decision.dedupKey;
    record.symbol = decision.symbol;
    record.category = decision.category;
    record.eventType = decision.eventType;
    record.priority = decision.priority;
    record.title = decision.title;
    record.message = decision.message;
    record.referenceType = decision.referenceType;
    record.referenceId = decision.referenceId;
    record.status = QStringLiteral("recorded");
    record.createdAt = QDateTime::currentDateTimeUtc().toString(Qt::ISODate);

    auto inserted = store().insert(record);
    if (inserted.is_err() || !inserted.value())
        return; // duplicate semantic notification
    emit notification_recorded(record);

    if (!decision.external) {
        emit history_changed();
        return;
    }
    int channels = 0;
    auto& notifications = notifications::NotificationService::instance();
    for (notifications::INotificationProvider* provider : notifications.providers()) {
        if (!provider || !provider->is_configured() || !provider->is_enabled())
            continue;
        (void)store().ensure_delivery(record.id, provider->provider_id());
        ++channels;
    }
    if (channels == 0) {
        // No external channel configured: the local history is kept and the
        // Dashboard shows that nothing was delivered anywhere.
        emit history_changed();
        return;
    }
    (void)store().set_notification_status(record.id, QStringLiteral("pending"));
    emit history_changed();
    dispatch_due();
}

void MonitorNotificationService::deliver(const NotificationRecord& record,
                                         const DeliveryRecord& delivery) {
    auto claimed = store().claim_delivery(delivery.id);
    if (claimed.is_err() || !claimed.value())
        return; // another retry owns it

    notifications::NotificationRequest request;
    request.title = record.title;
    request.message = record.message;
    request.level = record.priority >= 85 ? notifications::NotifLevel::Critical
                    : record.priority >= 60 ? notifications::NotifLevel::Alert
                                            : notifications::NotifLevel::Info;
    request.trigger = notifications::NotifTrigger::PriceAlert;

    notifications::NotificationService::instance().send_to(
        delivery.channel, request,
        [this, record, delivery](bool ok, QString error) {
            if (ok) {
                (void)store().finish_delivery(delivery.id, QStringLiteral("delivered"), {}, {});
                emit delivery_changed(record.id, delivery.channel, QStringLiteral("delivered"));
            } else {
                const int attempts = delivery.attempts + 1;
                if (attempts >= policy_.maxAttempts) {
                    (void)store().finish_delivery(delivery.id, QStringLiteral("failed"),
                                                 error, {});
                    emit delivery_changed(record.id, delivery.channel,
                                          QStringLiteral("failed"));
                } else {
                    const QString next =
                        QDateTime::currentDateTimeUtc()
                            .addSecs(policy_.retryBackoffSeconds * attempts)
                            .toString(Qt::ISODate);
                    (void)store().finish_delivery(delivery.id, QStringLiteral("pending"),
                                                 error, next);
                    emit delivery_changed(record.id, delivery.channel,
                                          QStringLiteral("pending"));
                }
            }
            update_aggregate_status(record.id);
        });
}

void MonitorNotificationService::dispatch_due() {
    if (!started_)
        return;
    const auto due = store().due_deliveries(3); // bounded burst, async each
    if (due.is_err())
        return;
    for (const DeliveryRecord& delivery : due.value()) {
        const auto record = store().get(delivery.notificationId);
        if (record.is_err())
            continue;
        deliver(record.value(), delivery);
    }
}

void MonitorNotificationService::update_aggregate_status(const QString& notificationId) {
    const auto rows = store().deliveries(notificationId);
    if (rows.is_err())
        return;
    bool pending = false;
    bool failed = false;
    bool delivered = false;
    for (const DeliveryRecord& row : rows.value()) {
        if (row.status == QStringLiteral("pending") || row.status == QStringLiteral("sending"))
            pending = true;
        else if (row.status == QStringLiteral("failed"))
            failed = true;
        else if (row.status == QStringLiteral("delivered"))
            delivered = true;
    }
    const QString status = pending ? QStringLiteral("pending")
                           : failed ? QStringLiteral("failed")
                           : delivered ? QStringLiteral("delivered")
                                       : QStringLiteral("recorded");
    (void)store().set_notification_status(notificationId, status);
    emit history_changed();
}

void MonitorNotificationService::on_event(const MonitorEvent& event) {
    submit(decide_for_event(event, policy_));
}

void MonitorNotificationService::on_health(const QString& symbol,
                                           const InstrumentHealth& health) {
    const InstrumentHealth previous = health_state_.value(symbol);
    const NotificationDecision decision = decide_for_health(symbol, previous, health, policy_);
    health_state_.insert(symbol, health);
    submit(decision);
}

void MonitorNotificationService::on_qualification(const QString& id, const QString& state) {
    const QString previous = qualification_state_.value(id);
    if (previous == state)
        return;
    qualification_state_.insert(id, state);
    const auto row = MonitorQualificationRepository::instance().get(id);
    if (row.is_err())
        return;
    submit(decide_for_qualification(row.value(), previous, state, policy_));
}

void MonitorNotificationService::on_job(const QString& jobId, const QString& state) {
    const QString previous = job_state_.value(jobId);
    job_state_.insert(jobId, state);
    const auto jobs = MonitorQualificationRepository::instance().jobs({}, 200);
    if (jobs.is_err())
        return;
    for (const ResearchJob& job : jobs.value()) {
        if (job.id != jobId)
            continue;
        QString symbol;
        const auto qualification = MonitorQualificationRepository::instance().get(
            job.qualificationId);
        if (qualification.is_ok())
            symbol = qualification.value().value(QStringLiteral("instrument")).toString();
        submit(decide_for_research(job, symbol, previous, policy_));
        return;
    }
}

void MonitorNotificationService::on_operational(const QString& message) {
    submit(decide_for_operational(message, policy_));
}

Result<QVector<NotificationRecord>> MonitorNotificationService::recent(int limit) const {
    return store().recent(limit);
}

Result<QVector<NotificationRecord>> MonitorNotificationService::recent(
    int limit, const QString& symbol, const QString& category, const QString& status) const {
    return store().recent(limit, symbol, category, status);
}

Result<QVector<DeliveryRecord>> MonitorNotificationService::deliveries(
    const QString& notificationId) const {
    return store().deliveries(notificationId);
}

Result<int> MonitorNotificationService::count(const QString& status) const {
    return store().count(status);
}

} // namespace fincept::monitor
