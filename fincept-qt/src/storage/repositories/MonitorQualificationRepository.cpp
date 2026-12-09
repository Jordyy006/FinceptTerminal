#include "storage/repositories/MonitorQualificationRepository.h"

namespace fincept {

MonitorQualificationRepository& MonitorQualificationRepository::instance() {
    static MonitorQualificationRepository repository;
    return repository;
}

Result<void> MonitorQualificationRepository::upsert(
    const QJsonObject& qualification, const QString& state, const QString& reason,
    const QString& triggerKey, const QString& profile, const QStringList& agents) const {
    return monitor::MonitorQualificationStore(db().connection())
        .upsert(qualification, state, reason, triggerKey, profile, agents);
}

Result<QVector<QJsonObject>> MonitorQualificationRepository::recent(int limit) const {
    return monitor::MonitorQualificationStore(db().connection()).recent(limit);
}

Result<QJsonObject> MonitorQualificationRepository::get(const QString& id) const {
    return monitor::MonitorQualificationStore(db().connection()).get(id);
}

Result<int> MonitorQualificationRepository::history_count(const QString& id) const {
    return monitor::MonitorQualificationStore(db().connection()).history_count(id);
}

Result<monitor::ResearchJob> MonitorQualificationRepository::reserve_job(
    const QString& qualificationId, const QString& triggerKey, const QString& profile,
    const QStringList& agents) const {
    return monitor::MonitorQualificationStore(db().connection())
        .reserve_job(qualificationId, triggerKey, profile, agents);
}

Result<void> MonitorQualificationRepository::update_job(
    const monitor::ResearchJob& job) const {
    return monitor::MonitorQualificationStore(db().connection()).update_job(job);
}

Result<QVector<monitor::ResearchJob>> MonitorQualificationRepository::jobs(
    const QString& state, int limit) const {
    return monitor::MonitorQualificationStore(db().connection()).jobs(state, limit);
}

Result<void> MonitorQualificationRepository::record_budget(
    const QString& day, const QString& symbol, const QString& qualificationId,
    const QString& jobId, int promptTokens, int completionTokens) const {
    return monitor::MonitorQualificationStore(db().connection())
        .record_budget(day, symbol, qualificationId, jobId, promptTokens, completionTokens);
}

Result<QJsonObject> MonitorQualificationRepository::usage_for(const QString& symbol) const {
    return monitor::MonitorQualificationStore(db().connection()).usage_for(symbol);
}

Result<QJsonObject> MonitorQualificationRepository::budget_summary(const QString& day) const {
    return monitor::MonitorQualificationStore(db().connection()).budget_summary(day);
}

} // namespace fincept
