#include "monitor/MonitorWatchStore.h"

#include "monitor/MonitorSchema.h"

#include <QDateTime>
#include <QSqlError>
#include <QUuid>

#include <utility>

namespace fincept::monitor {

namespace {

QString now_iso() {
    return QDateTime::currentDateTimeUtc().toString(Qt::ISODate);
}

std::string query_error(const char* what, const QSqlQuery& query) {
    return QStringLiteral("%1: %2").arg(QLatin1String(what), query.lastError().text()).toStdString();
}

constexpr const char* kSelectColumns =
    "SELECT id, symbol, category, timeframes, enabled, sort_order, created_at, updated_at "
    "FROM monitor_watch";

} // namespace

MonitorWatchStore::MonitorWatchStore(QSqlDatabase db) : db_(std::move(db)) {}

Result<void> MonitorWatchStore::ensure_schema(QSqlDatabase& db) {
    for (int i = 0; i < kMonitorWatchSchemaCount; ++i) {
        QSqlQuery query(db);
        if (!query.exec(QString::fromLatin1(kMonitorWatchSchema[i])))
            return Result<void>::err(query_error("monitor schema", query));
    }
    return Result<void>::ok();
}

MonitorInstrument MonitorWatchStore::map_row(QSqlQuery& query) {
    MonitorInstrument row;
    row.id = query.value(0).toString();
    row.symbol = query.value(1).toString();
    row.category = query.value(2).toString();
    const QString timeframes = query.value(3).toString();
    row.timeframes = timeframes.isEmpty()
                         ? QStringList{}
                         : timeframes.split(QLatin1Char(','), Qt::SkipEmptyParts);
    row.enabled = query.value(4).toInt() != 0;
    row.sortOrder = query.value(5).toInt();
    row.createdAt = query.value(6).toString();
    row.updatedAt = query.value(7).toString();
    return row;
}

Result<QVector<MonitorInstrument>> MonitorWatchStore::list() const {
    QSqlQuery query(db_);
    if (!query.exec(QString::fromLatin1(kSelectColumns) +
                    QStringLiteral(" ORDER BY sort_order, symbol")))
        return Result<QVector<MonitorInstrument>>::err(query_error("list monitor_watch", query));
    QVector<MonitorInstrument> rows;
    while (query.next())
        rows.append(map_row(query));
    return Result<QVector<MonitorInstrument>>::ok(std::move(rows));
}

Result<MonitorInstrument> MonitorWatchStore::get(const QString& id) const {
    QSqlQuery query(db_);
    query.prepare(QString::fromLatin1(kSelectColumns) + QStringLiteral(" WHERE id = ?"));
    query.addBindValue(id);
    if (!query.exec())
        return Result<MonitorInstrument>::err(query_error("get monitor_watch", query));
    if (!query.next())
        return Result<MonitorInstrument>::err("Not found");
    return Result<MonitorInstrument>::ok(map_row(query));
}

Result<MonitorInstrument> MonitorWatchStore::get_by_symbol(const QString& symbol) const {
    QSqlQuery query(db_);
    query.prepare(QString::fromLatin1(kSelectColumns) + QStringLiteral(" WHERE symbol = ?"));
    query.addBindValue(symbol);
    if (!query.exec())
        return Result<MonitorInstrument>::err(query_error("get monitor_watch by symbol", query));
    if (!query.next())
        return Result<MonitorInstrument>::err("Not found");
    return Result<MonitorInstrument>::ok(map_row(query));
}

Result<MonitorInstrument> MonitorWatchStore::upsert(const MonitorInstrument& instrument) {
    if (instrument.symbol.trimmed().isEmpty())
        return Result<MonitorInstrument>::err("symbol is required");

    MonitorInstrument row = instrument;
    row.symbol = row.symbol.trimmed();
    // One row per symbol: a caller that passes a stale id still updates the
    // existing instrument instead of failing on the UNIQUE(symbol) constraint.
    auto existing = get_by_symbol(row.symbol);
    if (existing.is_ok())
        row.id = existing.value().id;
    else if (row.id.isEmpty())
        row.id = QUuid::createUuid().toString(QUuid::WithoutBraces);

    const QString now = now_iso();
    if (row.createdAt.isEmpty())
        row.createdAt = now;
    row.updatedAt = now;
    const QString timeframes = row.timeframes.join(QLatin1Char(','));

    QSqlQuery query(db_);
    query.prepare(QStringLiteral(
        "INSERT INTO monitor_watch "
        "(id, symbol, category, timeframes, enabled, sort_order, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
        // symbol is the natural key: targeting id would still violate
        // UNIQUE(symbol) on the same insert. The id is never rewritten.
        "ON CONFLICT(symbol) DO UPDATE SET category=excluded.category, "
        "timeframes=excluded.timeframes, enabled=excluded.enabled, sort_order=excluded.sort_order, "
        "updated_at=excluded.updated_at"));
    query.addBindValue(row.id);
    query.addBindValue(row.symbol);
    query.addBindValue(sql_text(row.category));
    query.addBindValue(sql_text(timeframes));
    query.addBindValue(row.enabled ? 1 : 0);
    query.addBindValue(row.sortOrder);
    query.addBindValue(row.createdAt);
    query.addBindValue(row.updatedAt);
    if (!query.exec())
        return Result<MonitorInstrument>::err(query_error("upsert monitor_watch", query));
    return get(row.id);
}

Result<void> MonitorWatchStore::remove(const QString& id) {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral("DELETE FROM monitor_watch WHERE id = ?"));
    query.addBindValue(id);
    if (!query.exec())
        return Result<void>::err(query_error("remove monitor_watch", query));
    if (query.numRowsAffected() == 0)
        return Result<void>::err("Not found");
    return Result<void>::ok();
}

Result<void> MonitorWatchStore::set_enabled(const QString& id, bool enabled) {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral("UPDATE monitor_watch SET enabled = ?, updated_at = ? WHERE id = ?"));
    query.addBindValue(enabled ? 1 : 0);
    query.addBindValue(now_iso());
    query.addBindValue(id);
    if (!query.exec())
        return Result<void>::err(query_error("set monitor enabled", query));
    if (query.numRowsAffected() == 0)
        return Result<void>::err("Not found");
    return Result<void>::ok();
}

Result<void> MonitorWatchStore::set_timeframes(const QString& id, const QStringList& timeframes) {
    QSqlQuery query(db_);
    query.prepare(QStringLiteral("UPDATE monitor_watch SET timeframes = ?, updated_at = ? WHERE id = ?"));
    query.addBindValue(timeframes.join(QLatin1Char(',')));
    query.addBindValue(now_iso());
    query.addBindValue(id);
    if (!query.exec())
        return Result<void>::err(query_error("set monitor timeframes", query));
    if (query.numRowsAffected() == 0)
        return Result<void>::err("Not found");
    return Result<void>::ok();
}

} // namespace fincept::monitor
