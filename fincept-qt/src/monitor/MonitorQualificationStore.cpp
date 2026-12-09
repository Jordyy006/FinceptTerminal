#include "monitor/MonitorQualificationStore.h"

#include "monitor/MonitorSchema.h"

#include <QDateTime>
#include <QJsonArray>
#include <QJsonDocument>
#include <QSqlError>
#include <QSqlQuery>
#include <QUuid>
#include <QVariantList>

#include <optional>
#include <utility>

namespace fincept::monitor {

namespace {

QString now_iso() {
    return QDateTime::currentDateTimeUtc().toString(Qt::ISODate);
}

std::string query_error(const char* what, const QSqlQuery& query) {
    return QStringLiteral("%1: %2").arg(QLatin1String(what), query.lastError().text()).toStdString();
}

QString list_json(const QStringList& values) {
    return QString::fromUtf8(QJsonDocument(QJsonArray::fromStringList(values))
                                .toJson(QJsonDocument::Compact));
}

QJsonArray parse_array(const QString& text) {
    return QJsonDocument::fromJson(text.toUtf8()).array();
}

constexpr const char* kColumns =
    "id, symbol, scenario, direction, state, anchor, event_ids, timeframes, context_hash, "
    "validator_verdict, mtf_verdict, checks, blockers, awaiting, next_expected, trigger_key, "
    "profile, agents, created_at, updated_at";

QJsonObject map_qualification(QSqlQuery& query) {
    QJsonObject row;
    row.insert(QStringLiteral("qualification_id"), query.value(0).toString());
    row.insert(QStringLiteral("instrument"), query.value(1).toString());
    row.insert(QStringLiteral("scenario"), query.value(2).toString());
    row.insert(QStringLiteral("direction"), query.value(3).toString());
    row.insert(QStringLiteral("state"), query.value(4).toString());
    row.insert(QStringLiteral("anchor"), query.value(5).toString());
    row.insert(QStringLiteral("event_ids"), parse_array(query.value(6).toString()));
    row.insert(QStringLiteral("timeframes"), parse_array(query.value(7).toString()));
    row.insert(QStringLiteral("context_hash"), query.value(8).toString());
    row.insert(QStringLiteral("validator_verdict"), query.value(9).toString());
    row.insert(QStringLiteral("mtf_verdict"), query.value(10).toString());
    row.insert(QStringLiteral("checks"), QJsonDocument::fromJson(query.value(11).toString().toUtf8()).object());
    row.insert(QStringLiteral("blockers"), QJsonDocument::fromJson(query.value(12).toString().toUtf8()).array());
    row.insert(QStringLiteral("awaiting"), QJsonDocument::fromJson(query.value(13).toString().toUtf8()).array());
    row.insert(QStringLiteral("next_expected"),
               QJsonDocument::fromJson(query.value(14).toString().toUtf8()).array());
    row.insert(QStringLiteral("trigger_key"), query.value(15).toString());
    row.insert(QStringLiteral("profile"), query.value(16).toString());
    row.insert(QStringLiteral("agents"), parse_array(query.value(17).toString()));
    row.insert(QStringLiteral("created_at"), query.value(18).toString());
    row.insert(QStringLiteral("updated_at"), query.value(19).toString());
    return row;
}

QString job_agents_column(const QStringList& agents) {
    return list_json(agents);
}

ResearchJob map_job(QSqlQuery& query, bool created) {
    ResearchJob job;
    job.id = query.value(0).toString();
    job.qualificationId = query.value(1).toString();
    job.triggerKey = query.value(2).toString();
    job.profile = query.value(3).toString();
    for (const QJsonValue& value : parse_array(query.value(4).toString()))
        job.agents << value.toString();
    job.state = query.value(5).toString();
    job.sessionId = query.value(6).toString();
    job.provider = query.value(7).toString();
    job.model = query.value(8).toString();
    job.promptTokens = query.value(9).toInt();
    job.completionTokens = query.value(10).toInt();
    job.error = query.value(11).toString();
    job.createdAt = query.value(12).toString();
    job.startedAt = query.value(13).toString();
    job.completedAt = query.value(14).toString();
    job.created = created;
    return job;
}

constexpr const char* kJobColumns =
    "id, qualification_id, trigger_key, profile, agents, state, session_id, provider, "
    "model, prompt_tokens, completion_tokens, error, created_at, started_at, completed_at";

} // namespace

MonitorQualificationStore::MonitorQualificationStore(QSqlDatabase db) : db_(std::move(db)) {}

Result<void> MonitorQualificationStore::ensure_schema(QSqlDatabase& db) {
    for (int i = 0; i < kMonitorQualificationSchemaCount; ++i) {
        QSqlQuery query(db);
        if (!query.exec(QString::fromLatin1(kMonitorQualificationSchema[i])))
            return Result<void>::err(query_error("monitor qualification schema", query));
    }
    return Result<void>::ok();
}

Result<void> MonitorQualificationStore::upsert(const QJsonObject& qualification,
                                               const QString& state, const QString& reason,
                                               const QString& triggerKey,
                                               const QString& profile,
                                               const QStringList& agents) {
    const QString id = qualification.value(QStringLiteral("qualification_id")).toString();
    if (id.isEmpty())
        return Result<void>::err("qualification_id is required");
    const QString symbol = qualification.value(QStringLiteral("instrument")).toString();
    if (symbol.isEmpty())
        return Result<void>::err("instrument is required");
    const QString now = now_iso();

    QSqlQuery existing(db_);
    existing.prepare(QStringLiteral("SELECT state FROM monitor_qualification WHERE id = ?"));
    existing.addBindValue(id);
    if (!existing.exec())
        return Result<void>::err(query_error("read monitor_qualification", existing));
    const QString previous = existing.next() ? existing.value(0).toString() : QString();

    if (!db_.transaction())
        return Result<void>::err(
            QStringLiteral("cannot begin qualification transaction: %1")
                .arg(db_.lastError().text()).toStdString());

    QSqlQuery write(db_);
    if (previous.isEmpty()) {
        write.prepare(QStringLiteral(
            "INSERT INTO monitor_qualification (id, symbol, scenario, direction, state, anchor, "
            "event_ids, timeframes, context_hash, validator_verdict, mtf_verdict, checks, blockers, "
            "awaiting, next_expected, trigger_key, profile, agents, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"));
    } else {
        write.prepare(QStringLiteral(
            "UPDATE monitor_qualification SET state=?, anchor=?, event_ids=?, timeframes=?, "
            "context_hash=?, validator_verdict=?, mtf_verdict=?, checks=?, blockers=?, awaiting=?, "
            "next_expected=?, trigger_key=?, profile=?, agents=?, updated_at=? WHERE id=?"));
    }
    const QStringList eventIds = [&] {
        QStringList out;
        for (const QJsonValue& value : qualification.value(QStringLiteral("event_ids")).toArray())
            out << value.toString();
        return out;
    }();
    const QStringList timeframes = [&] {
        QStringList out;
        for (const QJsonValue& value : qualification.value(QStringLiteral("timeframes")).toArray())
            out << value.toString();
        return out;
    }();
    const QString checks = QString::fromUtf8(QJsonDocument(
        qualification.value(QStringLiteral("checks")).toArray()).toJson(QJsonDocument::Compact));
    const QString blockers = QString::fromUtf8(QJsonDocument(
        qualification.value(QStringLiteral("blockers")).toArray()).toJson(QJsonDocument::Compact));
    const QString awaiting = QString::fromUtf8(QJsonDocument(
        qualification.value(QStringLiteral("awaiting")).toArray()).toJson(QJsonDocument::Compact));
    const QString nextExpected = QString::fromUtf8(QJsonDocument(
        qualification.value(QStringLiteral("next_expected")).toArray()).toJson(QJsonDocument::Compact));

    if (previous.isEmpty()) {
        for (const QVariant& value :
             QVariantList{id, sql_text(symbol),
                          sql_text(qualification.value(QStringLiteral("scenario")).toString()),
                          sql_text(qualification.value(QStringLiteral("direction")).toString()),
                          sql_text(state),
                          qualification.value(QStringLiteral("anchor")).toString(),
                          list_json(eventIds), list_json(timeframes),
                          qualification.value(QStringLiteral("context_hash")).toString(),
                          qualification.value(QStringLiteral("validator_verdict")).toString(),
                          qualification.value(QStringLiteral("mtf_verdict")).toString(),
                          checks, blockers, awaiting, nextExpected, triggerKey, profile,
                          job_agents_column(agents), now, now})
            write.addBindValue(value);
    } else {
        for (const QVariant& value :
             QVariantList{sql_text(state), qualification.value(QStringLiteral("anchor")).toString(),
                          list_json(eventIds), list_json(timeframes),
                          qualification.value(QStringLiteral("context_hash")).toString(),
                          qualification.value(QStringLiteral("validator_verdict")).toString(),
                          qualification.value(QStringLiteral("mtf_verdict")).toString(),
                          checks, blockers, awaiting, nextExpected, triggerKey, profile,
                          job_agents_column(agents), now, id})
            write.addBindValue(value);
    }
    if (!write.exec()) {
        const std::string error = query_error("write monitor_qualification", write);
        db_.rollback();
        return Result<void>::err(error);
    }

    if (previous != state) {
        QSqlQuery history(db_);
        history.prepare(QStringLiteral(
            "INSERT INTO monitor_qualification_history "
            "(qualification_id, from_state, to_state, reason, at) VALUES (?,?,?,?,?)"));
        history.addBindValue(id);
        history.addBindValue(previous.isEmpty() ? QVariant() : QVariant(previous));
        history.addBindValue(state);
        history.addBindValue(reason);
        history.addBindValue(now);
        if (!history.exec()) {
            const std::string error = query_error("write qualification history", history);
            db_.rollback();
            return Result<void>::err(error);
        }
    }
    if (!db_.commit()) {
        const std::string error =
            QStringLiteral("commit qualification: %1").arg(db_.lastError().text()).toStdString();
        db_.rollback();
        return Result<void>::err(error);
    }
    return Result<void>::ok();
}

Result<QVector<QJsonObject>> MonitorQualificationStore::recent(int limit) const {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral("SELECT ") + QString::fromLatin1(kColumns) +
                  QStringLiteral(" FROM monitor_qualification ORDER BY updated_at DESC LIMIT ?"));
    query.addBindValue(qMax(1, limit));
    if (!query.exec())
        return Result<QVector<QJsonObject>>::err(query_error("list monitor_qualification", query));
    QVector<QJsonObject> rows;
    while (query.next())
        rows.append(map_qualification(query));
    return Result<QVector<QJsonObject>>::ok(std::move(rows));
}

Result<QJsonObject> MonitorQualificationStore::get(const QString& id) const {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral("SELECT ") + QString::fromLatin1(kColumns) +
                  QStringLiteral(" FROM monitor_qualification WHERE id = ?"));
    query.addBindValue(id);
    if (!query.exec())
        return Result<QJsonObject>::err(query_error("get monitor_qualification", query));
    if (!query.next())
        return Result<QJsonObject>::err("Not found");
    return Result<QJsonObject>::ok(map_qualification(query));
}

Result<int> MonitorQualificationStore::history_count(const QString& id) const {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "SELECT COUNT(*) FROM monitor_qualification_history WHERE qualification_id = ?"));
    query.addBindValue(id);
    if (!query.exec() || !query.next())
        return Result<int>::err(query_error("count qualification history", query));
    return Result<int>::ok(query.value(0).toInt());
}

Result<ResearchJob> MonitorQualificationStore::reserve_job(
    const QString& qualificationId, const QString& triggerKey, const QString& profile,
    const QStringList& agents) {
    if (triggerKey.isEmpty())
        return Result<ResearchJob>::err("trigger_key is required");

    auto read_existing = [this, &triggerKey]() -> std::optional<ResearchJob> {
        QSqlQuery query(db_);
        query.prepare(QStringLiteral("SELECT ") + QString::fromLatin1(kJobColumns) +
                      QStringLiteral(" FROM monitor_research_job WHERE trigger_key = ?"));
        query.addBindValue(triggerKey);
        if (!query.exec() || !query.next())
            return std::nullopt;
        return map_job(query, false);
    };

    if (const auto existing = read_existing())
        return Result<ResearchJob>::ok(*existing);

    ResearchJob job;
    job.id = QUuid::createUuid().toString(QUuid::WithoutBraces);
    job.qualificationId = qualificationId;
    job.triggerKey = triggerKey;
    job.profile = profile;
    job.agents = agents;
    job.state = QStringLiteral("pending");
    job.created = true;

    QSqlQuery insert(db_);
    insert.prepare(QStringLiteral(
        "INSERT INTO monitor_research_job "
        "(id, qualification_id, trigger_key, profile, agents, state, created_at) "
        "VALUES (?,?,?,?,?,?,?)"));
    insert.addBindValue(job.id);
    insert.addBindValue(sql_text(job.qualificationId));
    insert.addBindValue(job.triggerKey);
    insert.addBindValue(job.profile);
    insert.addBindValue(job_agents_column(job.agents));
    insert.addBindValue(sql_text(job.state));
    insert.addBindValue(now_iso());
    if (!insert.exec()) {
        // A concurrent cycle reserved the same material situation first.
        if (const auto existing = read_existing())
            return Result<ResearchJob>::ok(*existing);
        return Result<ResearchJob>::err(query_error("reserve research job", insert));
    }
    return Result<ResearchJob>::ok(job);
}

Result<void> MonitorQualificationStore::update_job(const ResearchJob& job) {
    const QString now = now_iso();
    const bool terminal = job.state == QStringLiteral("completed") ||
                          job.state == QStringLiteral("failed") ||
                          job.state == QStringLiteral("cancelled") ||
                          job.state == QStringLiteral("interrupted");
    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "UPDATE monitor_research_job SET state=?, session_id=?, provider=?, model=?, "
        "prompt_tokens=?, completion_tokens=?, error=?, "
        "started_at=CASE WHEN started_at IS NULL AND ?='running' THEN ? ELSE started_at END, "
        "completed_at=CASE WHEN ? THEN ? ELSE completed_at END WHERE id=?"));
    query.addBindValue(job.state);
    query.addBindValue(job.sessionId);
    query.addBindValue(job.provider);
    query.addBindValue(job.model);
    query.addBindValue(job.promptTokens >= 0 ? QVariant(job.promptTokens) : QVariant());
    query.addBindValue(job.completionTokens >= 0 ? QVariant(job.completionTokens) : QVariant());
    query.addBindValue(job.error);
    query.addBindValue(job.state);
    query.addBindValue(now);
    query.addBindValue(terminal ? 1 : 0);
    query.addBindValue(now);
    query.addBindValue(job.id);
    if (!query.exec())
        return Result<void>::err(query_error("update research job", query));
    if (query.numRowsAffected() == 0)
        return Result<void>::err("Not found");
    return Result<void>::ok();
}

Result<QVector<ResearchJob>> MonitorQualificationStore::jobs(const QString& state,
                                                             int limit) const {
    QSqlQuery query(db_);
    QString sql = QStringLiteral("SELECT ") + QString::fromLatin1(kJobColumns) +
                  QStringLiteral(" FROM monitor_research_job");
    if (!state.isEmpty())
        sql += QStringLiteral(" WHERE state = ?");
    sql += QStringLiteral(" ORDER BY created_at DESC LIMIT ?");
    query.prepare(sql);
    if (!state.isEmpty())
        query.addBindValue(state);
    query.addBindValue(qMax(1, limit));
    if (!query.exec())
        return Result<QVector<ResearchJob>>::err(query_error("list research jobs", query));
    QVector<ResearchJob> rows;
    while (query.next())
        rows.append(map_job(query, false));
    return Result<QVector<ResearchJob>>::ok(std::move(rows));
}

Result<void> MonitorQualificationStore::record_budget(
    const QString& day, const QString& symbol, const QString& qualificationId,
    const QString& jobId, int promptTokens, int completionTokens) {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "INSERT INTO monitor_budget_ledger "
        "(day, symbol, qualification_id, job_id, prompt_tokens, completion_tokens, at) "
        "VALUES (?,?,?,?,?,?,?)"));
    query.addBindValue(day);
    query.addBindValue(symbol);
    query.addBindValue(qualificationId);
    query.addBindValue(jobId);
    query.addBindValue(qMax(0, promptTokens));
    query.addBindValue(qMax(0, completionTokens));
    query.addBindValue(now_iso());
    if (!query.exec())
        return Result<void>::err(query_error("record budget", query));
    return Result<void>::ok();
}

Result<QJsonObject> MonitorQualificationStore::usage_for(const QString& symbol) const {
    const QDateTime now = QDateTime::currentDateTimeUtc();
    const QString hourAgo = now.addSecs(-3600).toString(Qt::ISODate);
    const QString day = now.date().toString(Qt::ISODate);
    const QString dayStart = day + QStringLiteral("T00:00:00Z");

    // A failed read must NOT look like "zero usage": that would bypass every
    // quota. It fails the whole usage computation instead.
    bool usage_ok = true;
    auto scalar = [this, &usage_ok](const QString& sql, const QVariantList& params) -> QVariant {
        QSqlQuery query(db_);
        query.prepare(sql);
        for (const QVariant& value : params)
            query.addBindValue(value);
        if (!query.exec() || !query.next()) {
            usage_ok = false;
            return {};
        }
        return query.value(0);
    };

    const int hourCount = scalar(
        QStringLiteral("SELECT COUNT(*) FROM monitor_research_job j "
                       "JOIN monitor_qualification q ON q.id = j.qualification_id "
                       "WHERE q.symbol = ? AND j.created_at >= ?"),
        {symbol, hourAgo}).toInt();
    const int dayCount = scalar(
        QStringLiteral("SELECT COUNT(*) FROM monitor_research_job j "
                       "JOIN monitor_qualification q ON q.id = j.qualification_id "
                       "WHERE q.symbol = ? AND j.created_at >= ?"),
        {symbol, dayStart}).toInt();
    const int concurrent = scalar(
        QStringLiteral("SELECT COUNT(*) FROM monitor_research_job WHERE state = 'running'"),
        {}).toInt();
    const int tokens = scalar(
        QStringLiteral("SELECT COALESCE(SUM(prompt_tokens + completion_tokens), 0) "
                       "FROM monitor_budget_ledger WHERE day = ?"),
        {day}).toInt();
    const QString lastInstrument = scalar(
        QStringLiteral("SELECT COALESCE(MAX(j.created_at), '') FROM monitor_research_job j "
                       "JOIN monitor_qualification q ON q.id = j.qualification_id "
                       "WHERE q.symbol = ?"),
        {symbol}).toString();
    QJsonObject lastPolicies;
    QSqlQuery policyQuery(db_);
    policyQuery.prepare(QStringLiteral(
        "SELECT j.profile, MAX(j.created_at) FROM monitor_research_job j "
        "JOIN monitor_qualification q ON q.id = j.qualification_id "
        "WHERE q.symbol = ? AND j.profile <> '' GROUP BY j.profile"));
    policyQuery.addBindValue(symbol);
    if (policyQuery.exec()) {
        while (policyQuery.next())
            lastPolicies.insert(policyQuery.value(0).toString(),
                                policyQuery.value(1).toString());
    }

    if (!usage_ok)
        return Result<QJsonObject>::err("usage query failed");
    QJsonObject usage;
    usage.insert(QStringLiteral("hour_count"), hourCount);
    usage.insert(QStringLiteral("day_count"), dayCount);
    usage.insert(QStringLiteral("concurrent"), concurrent);
    usage.insert(QStringLiteral("tokens_today"), tokens);
    if (!lastInstrument.isEmpty())
        usage.insert(QStringLiteral("last_instrument_at"), lastInstrument);
    if (!lastPolicies.isEmpty())
        usage.insert(QStringLiteral("last_policy_at"), lastPolicies);
    return Result<QJsonObject>::ok(usage);
}

Result<QJsonObject> MonitorQualificationStore::budget_summary(const QString& day) const {
    QSqlQuery total_query(db_);
    total_query.prepare(QStringLiteral(
        "SELECT COALESCE(SUM(prompt_tokens + completion_tokens), 0) "
        "FROM monitor_budget_ledger WHERE day = ?"));
    total_query.addBindValue(day);
    if (!total_query.exec() || !total_query.next())
        return Result<QJsonObject>::err(query_error("budget total", total_query));

    QJsonArray by_instrument;
    QSqlQuery instrument_query(db_);
    instrument_query.prepare(QStringLiteral(
        "SELECT symbol, SUM(prompt_tokens), SUM(completion_tokens) "
        "FROM monitor_budget_ledger WHERE day = ? GROUP BY symbol ORDER BY 3 DESC LIMIT 50"));
    instrument_query.addBindValue(day);
    if (instrument_query.exec()) {
        while (instrument_query.next()) {
            by_instrument.append(QJsonObject{
                {QStringLiteral("symbol"), instrument_query.value(0).toString()},
                {QStringLiteral("prompt_tokens"), instrument_query.value(1).toInt()},
                {QStringLiteral("completion_tokens"), instrument_query.value(2).toInt()}});
        }
    }

    QJsonArray by_job;
    QSqlQuery job_query(db_);
    job_query.prepare(QStringLiteral(
        "SELECT job_id, qualification_id, symbol, SUM(prompt_tokens), SUM(completion_tokens) "
        "FROM monitor_budget_ledger WHERE day = ? GROUP BY job_id ORDER BY 5 DESC LIMIT 50"));
    job_query.addBindValue(day);
    if (job_query.exec()) {
        while (job_query.next()) {
            by_job.append(QJsonObject{
                {QStringLiteral("job_id"), job_query.value(0).toString()},
                {QStringLiteral("qualification_id"), job_query.value(1).toString()},
                {QStringLiteral("symbol"), job_query.value(2).toString()},
                {QStringLiteral("prompt_tokens"), job_query.value(3).toInt()},
                {QStringLiteral("completion_tokens"), job_query.value(4).toInt()}});
        }
    }

    QJsonObject summary;
    summary.insert(QStringLiteral("day"), day);
    summary.insert(QStringLiteral("total_tokens"), total_query.value(0).toInt());
    summary.insert(QStringLiteral("by_instrument"), by_instrument);
    summary.insert(QStringLiteral("by_job"), by_job);
    return Result<QJsonObject>::ok(summary);
}

} // namespace fincept::monitor
