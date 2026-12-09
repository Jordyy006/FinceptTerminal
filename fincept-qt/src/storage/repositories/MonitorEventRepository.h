#pragma once
// MonitorEventRepository - app-database singleton over MonitorEventStore.

#include "monitor/MonitorEvent.h"
#include "monitor/MonitorEventStore.h"
#include "storage/repositories/BaseRepository.h"

namespace fincept {

class MonitorEventRepository : public BaseRepository<monitor::MonitorEvent> {
  public:
    static MonitorEventRepository& instance();

    Result<monitor::MonitorEventStore::RecordResult> record(
        const monitor::MonitorEvent& event) const;
    Result<QVector<monitor::MonitorEvent>> recent(int limit = 100,
                                                  const QString& symbol = {}) const;
    Result<monitor::MonitorEvent> get(const QString& id) const;
    Result<int> history_count(const QString& eventId) const;

  private:
    MonitorEventRepository() = default;
};

} // namespace fincept
