#pragma once
// MonitorWatchStore - SQL for the monitor_watch table over an injected
// QSqlDatabase. Pure persistence so --selftest-monitor can exercise the real
// statements on an in-memory / temporary SQLite file without the app database.

#include "core/result/Result.h"
#include "monitor/MonitorTypes.h"

#include <QSqlDatabase>
#include <QSqlQuery>

namespace fincept::monitor {

class MonitorWatchStore {
  public:
    explicit MonitorWatchStore(QSqlDatabase db);

    /// Apply the shared monitor schema (idempotent).
    static Result<void> ensure_schema(QSqlDatabase& db);

    Result<QVector<MonitorInstrument>> list() const;
    Result<MonitorInstrument> get(const QString& id) const;
    Result<MonitorInstrument> get_by_symbol(const QString& symbol) const;
    /// Insert a new row, or update the row with the same id / symbol.
    Result<MonitorInstrument> upsert(const MonitorInstrument& instrument);
    Result<void> remove(const QString& id);
    Result<void> set_enabled(const QString& id, bool enabled);
    Result<void> set_timeframes(const QString& id, const QStringList& timeframes);

  private:
    QSqlDatabase db_;
    static MonitorInstrument map_row(QSqlQuery& query);
};

} // namespace fincept::monitor
