#pragma once
// MonitorWatchRepository - app-database singleton over MonitorWatchStore.
// The store holds the SQL; this only binds it to Database::instance().

#include "monitor/MonitorTypes.h"
#include "storage/repositories/BaseRepository.h"

namespace fincept {

class MonitorWatchRepository : public BaseRepository<monitor::MonitorInstrument> {
  public:
    static MonitorWatchRepository& instance();

    Result<QVector<monitor::MonitorInstrument>> list_all() const;
    Result<monitor::MonitorInstrument> upsert(const monitor::MonitorInstrument& instrument) const;
    Result<void> remove(const QString& id) const;
    Result<void> set_enabled(const QString& id, bool enabled) const;
    Result<void> set_timeframes(const QString& id, const QStringList& timeframes) const;

  private:
    MonitorWatchRepository() = default;
};

} // namespace fincept
