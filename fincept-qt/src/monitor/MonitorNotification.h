#pragma once
// MonitorNotification - deterministic notification policy for P4.5.
//
// Pure Qt: no HTTP, no database. The service persists the decisions and the
// existing NotificationService/NtfyProvider delivers them. A market event is
// never upgraded here, and no decision ever implies a trade.

#include "monitor/MonitorEvent.h"
#include "monitor/MonitorQualificationStore.h"
#include "monitor/MonitorTypes.h"

#include <QString>

namespace fincept::monitor {

struct NotificationPolicy {
    bool enabled = true;          ///< local history + policy
    bool externalEnabled = false; ///< no external channel is activated implicitly
    bool market = true;
    bool health = true;
    bool qualification = true;
    bool research = true;
    bool operational = true;
    bool notifyProvisional = true;
    bool notifyInvalidated = true;
    bool notifyPromotions = true;
    int minPriority = 0;
    int cooldownSeconds = 300;
    int maxAttempts = 3;
    int retryBackoffSeconds = 60;
};

struct NotificationDecision {
    bool notify = false;
    bool external = false;
    bool critical = false; ///< bypasses the cooldown (loss / recovery / invalidation)
    QString reason;
    QString category; ///< market | health | qualification | research | operational
    QString symbol;
    QString eventType;
    int priority = 0;
    QString dedupKey;
    QString title;
    QString message;
    QString referenceType; ///< event | qualification | job | instrument
    QString referenceId;
};

/// Settings keys monitor.notify.*, same SettingsRepository as the rest of P4.
NotificationPolicy load_notification_policy();

NotificationDecision decide_for_event(const MonitorEvent& event,
                                      const NotificationPolicy& policy);
NotificationDecision decide_for_health(const QString& symbol,
                                       const InstrumentHealth& previous,
                                       const InstrumentHealth& current,
                                       const NotificationPolicy& policy);
NotificationDecision decide_for_qualification(const QJsonObject& qualification,
                                              const QString& previousState,
                                              const QString& newState,
                                              const NotificationPolicy& policy);
NotificationDecision decide_for_research(const ResearchJob& job, const QString& symbol,
                                         const QString& previousState,
                                         const NotificationPolicy& policy);
NotificationDecision decide_for_operational(const QString& message,
                                            const NotificationPolicy& policy);

/// cooldown_seconds <= 0, critical, or no previous notification -> allowed.
bool cooldown_allows(const NotificationDecision& decision, int cooldownSeconds,
                     qint64 seconds_since_last);

} // namespace fincept::monitor
