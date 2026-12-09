#pragma once
// MonitorEvent - the normalized SMC event contract (P4.2), payload_version 1.
//
// Produced by ai_agents/monitor_events.py from the payloads the existing SMC/MTF
// engines already publish. Optional fields stay std::nullopt when the source
// cannot determine them: nothing is fabricated.

#include <QJsonObject>
#include <QMetaType>
#include <QString>

#include <optional>

namespace fincept::monitor {

struct MonitorEvent {
    QString eventId;
    QString dedupKey;
    QString instrument;
    QString category;
    QString timeframe;
    QString eventType;
    QString direction;
    std::optional<double> level;
    std::optional<double> zoneLow;
    std::optional<double> zoneHigh;
    QString eventTimeUtc;
    QString detectedAtUtc;
    QString asOfUtc;
    QString sourceTopic;
    QString sourceComponent;
    QString sourceReference;
    QString confirmationStatus;
    bool candleClosed = false;
    QJsonObject dataQuality;
    int priority = 0;
    int payloadVersion = 1;
    QJsonObject payload;

    static MonitorEvent fromJson(const QJsonObject& object);
    QJsonObject toJson() const;
};

/// Persistence outcome of one event: new row, already known, or a status
/// upgrade of the existing row (provisional -> confirmed, -> invalidated).
enum class EventRecordOutcome { Inserted, Duplicate, StatusUpdated };

QString record_outcome_name(EventRecordOutcome outcome);

/// unconfirmed < provisional < confirmed < invalidated.
int event_rank(const QString& status);

} // namespace fincept::monitor

Q_DECLARE_METATYPE(fincept::monitor::MonitorEvent)
