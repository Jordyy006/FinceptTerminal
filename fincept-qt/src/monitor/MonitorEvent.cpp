#include "monitor/MonitorEvent.h"

#include <QJsonValue>

namespace fincept::monitor {

namespace {

std::optional<double> optional_double(const QJsonObject& object, const QString& key) {
    const QJsonValue value = object.value(key);
    return value.isDouble() ? std::optional<double>(value.toDouble()) : std::nullopt;
}

void insert_optional(QJsonObject& object, const QString& key, const std::optional<double>& value) {
    if (value)
        object.insert(key, *value);
    else
        object.insert(key, QJsonValue::Null);
}

} // namespace

MonitorEvent MonitorEvent::fromJson(const QJsonObject& object) {
    MonitorEvent event;
    event.eventId = object.value(QStringLiteral("event_id")).toString();
    event.dedupKey = object.value(QStringLiteral("dedup_key")).toString();
    event.instrument = object.value(QStringLiteral("instrument")).toString();
    event.category = object.value(QStringLiteral("category")).toString();
    event.timeframe = object.value(QStringLiteral("timeframe")).toString();
    event.eventType = object.value(QStringLiteral("event_type")).toString();
    event.direction = object.value(QStringLiteral("direction")).toString();
    event.level = optional_double(object, QStringLiteral("level"));
    const QJsonObject zone = object.value(QStringLiteral("zone")).toObject();
    event.zoneLow = optional_double(zone, QStringLiteral("low"));
    event.zoneHigh = optional_double(zone, QStringLiteral("high"));
    event.eventTimeUtc = object.value(QStringLiteral("event_time_utc")).toString();
    event.detectedAtUtc = object.value(QStringLiteral("detected_at_utc")).toString();
    event.asOfUtc = object.value(QStringLiteral("as_of_utc")).toString();
    event.sourceTopic = object.value(QStringLiteral("source_topic")).toString();
    event.sourceComponent = object.value(QStringLiteral("source_component")).toString();
    event.sourceReference = object.value(QStringLiteral("source_reference")).toString();
    event.confirmationStatus = object.value(QStringLiteral("confirmation_status")).toString();
    event.candleClosed = object.value(QStringLiteral("candle_closed")).toBool();
    event.dataQuality = object.value(QStringLiteral("data_quality")).toObject();
    event.priority = object.value(QStringLiteral("priority")).toInt();
    event.payloadVersion = object.value(QStringLiteral("payload_version")).toInt(1);
    event.payload = object;
    return event;
}

QJsonObject MonitorEvent::toJson() const {
    QJsonObject object;
    object.insert(QStringLiteral("event_id"), eventId);
    object.insert(QStringLiteral("dedup_key"), dedupKey);
    object.insert(QStringLiteral("instrument"), instrument);
    object.insert(QStringLiteral("category"), category);
    object.insert(QStringLiteral("timeframe"), timeframe);
    object.insert(QStringLiteral("event_type"), eventType);
    object.insert(QStringLiteral("direction"), direction);
    insert_optional(object, QStringLiteral("level"), level);
    if (zoneLow || zoneHigh) {
        QJsonObject zone;
        insert_optional(zone, QStringLiteral("low"), zoneLow);
        insert_optional(zone, QStringLiteral("high"), zoneHigh);
        object.insert(QStringLiteral("zone"), zone);
    } else {
        object.insert(QStringLiteral("zone"), QJsonValue::Null);
    }
    object.insert(QStringLiteral("event_time_utc"),
                  eventTimeUtc.isEmpty() ? QJsonValue::Null : QJsonValue(eventTimeUtc));
    object.insert(QStringLiteral("detected_at_utc"), detectedAtUtc);
    object.insert(QStringLiteral("as_of_utc"), asOfUtc);
    object.insert(QStringLiteral("source_topic"), sourceTopic);
    object.insert(QStringLiteral("source_component"), sourceComponent);
    object.insert(QStringLiteral("source_reference"), sourceReference);
    object.insert(QStringLiteral("confirmation_status"), confirmationStatus);
    object.insert(QStringLiteral("candle_closed"), candleClosed);
    object.insert(QStringLiteral("data_quality"), dataQuality);
    object.insert(QStringLiteral("priority"), priority);
    object.insert(QStringLiteral("payload_version"), payloadVersion);
    return object;
}

QString record_outcome_name(EventRecordOutcome outcome) {
    switch (outcome) {
    case EventRecordOutcome::Inserted:
        return QStringLiteral("inserted");
    case EventRecordOutcome::Duplicate:
        return QStringLiteral("duplicate");
    case EventRecordOutcome::StatusUpdated:
        return QStringLiteral("status_updated");
    }
    return QStringLiteral("duplicate");
}

int event_rank(const QString& status) {
    if (status == QStringLiteral("invalidated"))
        return 3;
    if (status == QStringLiteral("confirmed"))
        return 2;
    if (status == QStringLiteral("provisional"))
        return 1;
    return 0; // unconfirmed / unknown
}

} // namespace fincept::monitor
