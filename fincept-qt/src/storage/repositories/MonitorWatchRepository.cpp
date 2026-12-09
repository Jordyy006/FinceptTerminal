#include "storage/repositories/MonitorWatchRepository.h"

#include "monitor/MonitorWatchStore.h"

namespace fincept {

MonitorWatchRepository& MonitorWatchRepository::instance() {
    static MonitorWatchRepository repository;
    return repository;
}

Result<QVector<monitor::MonitorInstrument>> MonitorWatchRepository::list_all() const {
    return monitor::MonitorWatchStore(db().connection()).list();
}

Result<monitor::MonitorInstrument> MonitorWatchRepository::upsert(
    const monitor::MonitorInstrument& instrument) const {
    return monitor::MonitorWatchStore(db().connection()).upsert(instrument);
}

Result<void> MonitorWatchRepository::remove(const QString& id) const {
    return monitor::MonitorWatchStore(db().connection()).remove(id);
}

Result<void> MonitorWatchRepository::set_enabled(const QString& id, bool enabled) const {
    return monitor::MonitorWatchStore(db().connection()).set_enabled(id, enabled);
}

Result<void> MonitorWatchRepository::set_timeframes(const QString& id,
                                                    const QStringList& timeframes) const {
    return monitor::MonitorWatchStore(db().connection()).set_timeframes(id, timeframes);
}

} // namespace fincept
