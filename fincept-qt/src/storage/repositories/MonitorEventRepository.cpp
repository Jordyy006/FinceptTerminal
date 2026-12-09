#include "storage/repositories/MonitorEventRepository.h"

namespace fincept {

MonitorEventRepository& MonitorEventRepository::instance() {
    static MonitorEventRepository repository;
    return repository;
}

Result<monitor::MonitorEventStore::RecordResult> MonitorEventRepository::record(
    const monitor::MonitorEvent& event) const {
    return monitor::MonitorEventStore(db().connection()).record(event);
}

Result<QVector<monitor::MonitorEvent>> MonitorEventRepository::recent(
    int limit, const QString& symbol) const {
    return monitor::MonitorEventStore(db().connection()).recent(limit, symbol);
}

Result<monitor::MonitorEvent> MonitorEventRepository::get(const QString& id) const {
    return monitor::MonitorEventStore(db().connection()).get(id);
}

Result<int> MonitorEventRepository::history_count(const QString& eventId) const {
    return monitor::MonitorEventStore(db().connection()).history_count(eventId);
}

} // namespace fincept
