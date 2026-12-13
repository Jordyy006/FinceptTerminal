#include "monitor/MonitorNotification.h"

#include "storage/repositories/SettingsRepository.h"

#include <QCryptographicHash>
#include <QDateTime>
#include <QJsonArray>

namespace fincept::monitor {

namespace {

constexpr const char* kMarket = "market";
constexpr const char* kHealth = "health";
constexpr const char* kQualification = "qualification";
constexpr const char* kResearch = "research";
constexpr const char* kOperational = "operational";

QString _event_place(const MonitorEvent& event) {
    if (event.zoneLow && event.zoneHigh)
        return QStringLiteral("%1-%2").arg(*event.zoneLow).arg(*event.zoneHigh);
    if (event.level)
        return QString::number(*event.level);
    return QStringLiteral("level UNKNOWN");
}

QString _when(const QString& iso) {
    return iso.isEmpty() ? QStringLiteral("time UNKNOWN") : iso;
}

NotificationDecision _decline(NotificationDecision decision, const QString& reason) {
    decision.notify = false;
    decision.reason = reason;
    return decision;
}

int _health_priority(InstrumentState state) {
    switch (state) {
    case InstrumentState::Error:
        return 90;
    case InstrumentState::Disconnected:
        return 80;
    case InstrumentState::Stale:
        return 50;
    case InstrumentState::Connected:
        return 40;
    case InstrumentState::Connecting:
        return 20;
    case InstrumentState::Disabled:
        return 10;
    }
    return 10;
}

} // namespace

NotificationPolicy load_notification_policy() {
    NotificationPolicy policy;
    auto read_bool = [](const char* key, bool fallback) {
        const auto value = SettingsRepository::instance().get(QString::fromLatin1(key));
        if (value.is_err() || value.value().isEmpty())
            return fallback;
        const QString text = value.value().trimmed().toLower();
        return text == QStringLiteral("1") || text == QStringLiteral("true");
    };
    auto read_int = [](const char* key, int fallback) {
        const auto value = SettingsRepository::instance().get(QString::fromLatin1(key));
        if (value.is_err() || value.value().isEmpty())
            return fallback;
        bool ok = false;
        const int number = value.value().toInt(&ok);
        return ok ? number : fallback;
    };
    policy.enabled = read_bool("monitor.notify.enabled", policy.enabled);
    policy.externalEnabled = read_bool("monitor.notify.external_enabled", policy.externalEnabled);
    policy.market = read_bool("monitor.notify.market", policy.market);
    policy.health = read_bool("monitor.notify.health", policy.health);
    policy.qualification = read_bool("monitor.notify.qualification", policy.qualification);
    policy.research = read_bool("monitor.notify.research", policy.research);
    policy.operational = read_bool("monitor.notify.operational", policy.operational);
    policy.notifyProvisional = read_bool("monitor.notify.provisional", policy.notifyProvisional);
    policy.notifyInvalidated = read_bool("monitor.notify.invalidated", policy.notifyInvalidated);
    policy.notifyPromotions = read_bool("monitor.notify.promotions", policy.notifyPromotions);
    policy.minPriority = read_int("monitor.notify.min_priority", policy.minPriority);
    policy.cooldownSeconds = read_int("monitor.notify.cooldown_seconds", policy.cooldownSeconds);
    policy.maxAttempts = read_int("monitor.notify.max_attempts", policy.maxAttempts);
    policy.retryBackoffSeconds =
        read_int("monitor.notify.retry_backoff_seconds", policy.retryBackoffSeconds);
    return policy;
}

NotificationDecision decide_for_event(const MonitorEvent& event,
                                      const NotificationPolicy& policy) {
    NotificationDecision decision;
    decision.category = QString::fromLatin1(kMarket);
    decision.symbol = event.instrument;
    decision.eventType = event.eventType;
    decision.priority = event.priority;
    decision.referenceType = QStringLiteral("event");
    decision.referenceId = event.eventId;
    decision.dedupKey = QStringLiteral("market|%1|%2|%3")
                            .arg(event.instrument, event.dedupKey, event.confirmationStatus);

    if (!policy.enabled)
        return _decline(decision, QStringLiteral("notifications disabled"));
    if (!policy.market)
        return _decline(decision, QStringLiteral("market category disabled"));
    const QString status = event.confirmationStatus;
    if ((status == QStringLiteral("provisional") || status == QStringLiteral("unconfirmed")) &&
        !policy.notifyProvisional)
        return _decline(decision, QStringLiteral("provisional notifications disabled"));
    if (status == QStringLiteral("invalidated") && !policy.notifyInvalidated)
        return _decline(decision, QStringLiteral("invalidation notifications disabled"));
    if (event.priority < policy.minPriority)
        return _decline(decision, QStringLiteral("below minimum priority"));

    decision.notify = true;
    decision.external = policy.externalEnabled;
    decision.critical = status == QStringLiteral("invalidated") ||
                        event.eventType == QStringLiteral("HTF_INVALIDATION") ||
                        event.eventType == QStringLiteral("STRUCTURE_CONTRADICTION");
    decision.title = QStringLiteral("%1 %2 %3").arg(event.instrument, event.eventType,
                                                    event.timeframe);
    decision.message = QStringLiteral("%1 %2 at %3 (%4, priority %5). No order is implied.")
                           .arg(event.confirmationStatus.toUpper(), event.eventType,
                                _event_place(event), _when(event.eventTimeUtc))
                           .arg(event.priority);
    return decision;
}

NotificationDecision decide_for_health(const QString& symbol,
                                       const InstrumentHealth& previous,
                                       const InstrumentHealth& current,
                                       const NotificationPolicy& policy) {
    NotificationDecision decision;
    decision.category = QString::fromLatin1(kHealth);
    decision.symbol = symbol;
    decision.eventType = QStringLiteral("HEALTH");
    decision.priority = _health_priority(current.state);
    decision.referenceType = QStringLiteral("instrument");
    decision.referenceId = symbol;
    decision.dedupKey = QStringLiteral("health|%1|%2")
                            .arg(symbol, instrument_state_name(current.state));

    if (!policy.enabled)
        return _decline(decision, QStringLiteral("notifications disabled"));
    if (!policy.health)
        return _decline(decision, QStringLiteral("health category disabled"));
    if (previous.state == current.state)
        return _decline(decision, QStringLiteral("no state change"));
    if (decision.priority < policy.minPriority)
        return _decline(decision, QStringLiteral("below minimum priority"));

    const bool was_bad = previous.state == InstrumentState::Disconnected ||
                         previous.state == InstrumentState::Error;
    const bool is_bad = current.state == InstrumentState::Disconnected ||
                        current.state == InstrumentState::Error;
    decision.notify = true;
    decision.external = policy.externalEnabled;
    // Loss of the data source and its recovery are never hidden by a cooldown.
    decision.critical = is_bad || (was_bad && current.state == InstrumentState::Connected);
    decision.title = QStringLiteral("%1 %2").arg(
        symbol, instrument_state_name(current.state));
    decision.message = QStringLiteral("%1: %2 -> %3. %4")
                           .arg(symbol, instrument_state_name(previous.state),
                                instrument_state_name(current.state),
                                current.detail.isEmpty() ? QStringLiteral("no detail")
                                                         : current.detail);
    return decision;
}

NotificationDecision decide_for_qualification(const QJsonObject& qualification,
                                              const QString& previousState,
                                              const QString& newState,
                                              const NotificationPolicy& policy) {
    NotificationDecision decision;
    decision.category = QString::fromLatin1(kQualification);
    decision.symbol = qualification.value(QStringLiteral("instrument")).toString();
    decision.eventType = QStringLiteral("QUALIFICATION");
    decision.referenceType = QStringLiteral("qualification");
    decision.referenceId = qualification.value(QStringLiteral("qualification_id")).toString();
    decision.dedupKey = QStringLiteral("qualification|%1|%2")
                            .arg(decision.referenceId, newState);

    const QStringList meaningful{
        QStringLiteral("AWAITING_CONFIRMATION"), QStringLiteral("VALIDATED"),
        QStringLiteral("BLOCKED"), QStringLiteral("EXPIRED"),
        QStringLiteral("INVALIDATED"), QStringLiteral("ERROR")};
    if (!policy.enabled)
        return _decline(decision, QStringLiteral("notifications disabled"));
    if (!policy.qualification)
        return _decline(decision, QStringLiteral("qualification category disabled"));
    if (!meaningful.contains(newState))
        return _decline(decision, QStringLiteral("not a meaningful transition"));
    if (previousState == newState)
        return _decline(decision, QStringLiteral("same state"));

    if (newState == QStringLiteral("VALIDATED"))
        decision.priority = 80;
    else if (newState == QStringLiteral("INVALIDATED"))
        decision.priority = 85;
    else if (newState == QStringLiteral("ERROR"))
        decision.priority = 90;
    else if (newState == QStringLiteral("EXPIRED"))
        decision.priority = 40;
    else if (newState == QStringLiteral("BLOCKED"))
        decision.priority = 50;
    else
        decision.priority = 30;
    if (decision.priority < policy.minPriority)
        return _decline(decision, QStringLiteral("below minimum priority"));

    const QString validator =
        qualification.value(QStringLiteral("validator_verdict")).toString();
    const QString mtf = qualification.value(QStringLiteral("mtf_verdict")).toString();
    decision.notify = true;
    decision.external = policy.externalEnabled;
    decision.critical = newState == QStringLiteral("INVALIDATED") ||
                        newState == QStringLiteral("ERROR");
    decision.title = QStringLiteral("%1 qualification %2")
                         .arg(decision.symbol, newState);
    decision.message = QStringLiteral(
                            "%1 %2 -> %3 (scenario %4, MTF %5, validator %6). "
                            "Research context only - no order. aucun avantage statistique démontré (validation PRE-FNCPT-001 : NO_EDGE).")
                            .arg(decision.symbol, previousState.isEmpty() ? "NEW" : previousState,
                                 newState,
                                 qualification.value(QStringLiteral("scenario")).toString(),
                                 mtf.isEmpty() ? QStringLiteral("MISSING") : mtf,
                                 validator.isEmpty() ? QStringLiteral("MISSING") : validator);
    return decision;
}

NotificationDecision decide_for_research(const ResearchJob& job, const QString& symbol,
                                         const QString& previousState,
                                         const NotificationPolicy& policy) {
    NotificationDecision decision;
    decision.category = QString::fromLatin1(kResearch);
    decision.symbol = symbol;
    decision.eventType = QStringLiteral("RESEARCH");
    decision.referenceType = QStringLiteral("job");
    decision.referenceId = job.sessionId.isEmpty() ? job.id : job.sessionId;
    decision.dedupKey = QStringLiteral("research|%1|%2").arg(job.id, job.state);

    if (!policy.enabled)
        return _decline(decision, QStringLiteral("notifications disabled"));
    if (!policy.research)
        return _decline(decision, QStringLiteral("research category disabled"));
    if (previousState.isEmpty() || previousState == job.state)
        return _decline(decision, QStringLiteral("no observed transition"));

    if (job.state == QStringLiteral("failed") || job.state == QStringLiteral("interrupted"))
        decision.priority = 85;
    else if (job.state == QStringLiteral("completed"))
        decision.priority = 60;
    else if (job.state == QStringLiteral("cancelled"))
        decision.priority = 50;
    else if (job.state == QStringLiteral("running"))
        decision.priority = 40;
    else
        decision.priority = 20;
    if (decision.priority < policy.minPriority)
        return _decline(decision, QStringLiteral("below minimum priority"));

    decision.notify = true;
    decision.external = policy.externalEnabled;
    decision.critical = job.state == QStringLiteral("failed") ||
                        job.state == QStringLiteral("interrupted");
    decision.title = QStringLiteral("Research %1 %2").arg(job.state, symbol);
    decision.message = QStringLiteral("%1 research %2 -> %3 (profile %4, session %5).")
                           .arg(symbol.isEmpty() ? QStringLiteral("instrument UNKNOWN") : symbol,
                                previousState, job.state,
                                job.profile.isEmpty() ? QStringLiteral("MISSING") : job.profile,
                                job.sessionId.isEmpty() ? QStringLiteral("MISSING") : job.sessionId);
    return decision;
}

NotificationDecision decide_for_operational(const QString& message,
                                            const NotificationPolicy& policy) {
    NotificationDecision decision;
    decision.category = QString::fromLatin1(kOperational);
    decision.eventType = QStringLiteral("OPERATIONAL");
    decision.priority = 70;
    decision.referenceType = QStringLiteral("none");
    decision.dedupKey = QStringLiteral("operational|%1").arg(
        QString::fromLatin1(QCryptographicHash::hash(message.trimmed().toLower().toUtf8(),
                                                    QCryptographicHash::Sha1).toHex()));
    if (!policy.enabled)
        return _decline(decision, QStringLiteral("notifications disabled"));
    if (!policy.operational)
        return _decline(decision, QStringLiteral("operational category disabled"));
    if (decision.priority < policy.minPriority)
        return _decline(decision, QStringLiteral("below minimum priority"));
    decision.notify = true;
    decision.external = policy.externalEnabled;
    decision.title = QStringLiteral("Monitoring error");
    decision.message = message;
    return decision;
}

bool cooldown_allows(const NotificationDecision& decision, int cooldownSeconds,
                     qint64 secondsSinceLast) {
    if (!decision.notify)
        return false;
    if (decision.critical || cooldownSeconds <= 0 || secondsSinceLast < 0)
        return true;
    return secondsSinceLast >= cooldownSeconds;
}

} // namespace fincept::monitor
