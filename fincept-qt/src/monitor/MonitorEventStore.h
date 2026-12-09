#pragma once
// MonitorEventStore - SQL for monitor_event / monitor_event_history over an
// injected QSqlDatabase, so --selftest-monitor exercises the real statements.

#include "core/result/Result.h"
#include "monitor/MonitorEvent.h"

#include <QHash>
#include <QSqlDatabase>
#include <QSqlQuery>
#include <QVector>

namespace fincept::monitor {

class MonitorEventStore {
  public:
    explicit MonitorEventStore(QSqlDatabase db);

    static Result<void> ensure_schema(QSqlDatabase& db);

    struct RecordResult {
        EventRecordOutcome outcome = EventRecordOutcome::Duplicate;
        MonitorEvent event;
    };

    /// Insert, ignore an equal-or-lower status, or promote the existing row.
    /// The original provenance is never overwritten by a status update.
    Result<RecordResult> record(const MonitorEvent& event);

    Result<QVector<MonitorEvent>> recent(int limit = 100, const QString& symbol = {}) const;
    Result<MonitorEvent> get(const QString& id) const;
    Result<int> history_count(const QString& eventId) const;

    /// Persistent boolean state (e.g. an active liquidity sweep per
    /// instrument|TF|side), so a restart cannot replay it as a new event.
    Result<QHash<QString, bool>> flags() const;
    Result<void> set_flag(const QString& key, bool active);
    Result<void> clear_flags(const QString& prefix);

  private:
    QSqlDatabase db_;
    static MonitorEvent map_row(QSqlQuery& query);
    Result<MonitorEvent> get_by_dedup(const QString& key) const;
};

} // namespace fincept::monitor
