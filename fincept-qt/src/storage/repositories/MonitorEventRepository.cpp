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

Result<QHash<QString, bool>> MonitorEventRepository::flags() const {
    return monitor::MonitorEventStore(db().connection()).flags();
}

Result<void> MonitorEventRepository::set_flag(const QString& key, bool active) const {
    return monitor::MonitorEventStore(db().connection()).set_flag(key, active);
}

Result<void> MonitorEventRepository::clear_flags(const QString& prefix) const {
    return monitor::MonitorEventStore(db().connection()).clear_flags(prefix);
}

} // namespace fincept
