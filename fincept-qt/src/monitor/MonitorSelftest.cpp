#include "monitor/MonitorSelftest.h"

#include "core/config/AppPaths.h"
#include "monitor/MonitorCatalog.h"
#include "monitor/MonitorEvent.h"
#include "monitor/MonitorEventStore.h"
#include "monitor/MonitorNotification.h"
#include "monitor/MonitorNotificationStore.h"
#include "monitor/MonitorQualificationStore.h"
#include "monitor/MonitorTypes.h"
#include "monitor/MonitorWatchStore.h"

#include <QJsonObject>

#include <QDateTime>
#include <QFile>
#include <QFileInfo>
#include <QSqlDatabase>
#include <QSqlError>
#include <QStringList>
#include <QUuid>
#include <QVariantList>
#include <QVariantMap>

#include <algorithm>
#include <cstdio>

namespace fincept::monitor {

namespace {

int failures = 0;

void check(const char* name, bool ok, const QString& detail = {}) {
    std::printf("%s %s%s\n", ok ? "PASS" : "FAIL", name,
                detail.isEmpty() ? "" : qPrintable(QStringLiteral(" - ") + detail));
    std::fflush(stdout);
    if (!ok)
        ++failures;
}

QString unique_suffix() {
    return QUuid::createUuid().toString(QUuid::WithoutBraces);
}

void test_pure_helpers() {
    check("timeframe seconds H4", timeframe_seconds(QStringLiteral("H4")) == 14400);
    check("timeframe seconds M1", timeframe_seconds(QStringLiteral("M1")) == 60);
    check("stale M1 = two candles", stale_after_seconds(QStringLiteral("M1")) == 120);
    check("unknown timeframe", timeframe_seconds(QStringLiteral("X9")) == 0);
    check("service state names",
          service_state_name(ServiceState::Running) == QStringLiteral("RUNNING") &&
              service_state_name(ServiceState::Degraded) == QStringLiteral("DEGRADED"));
    check("instrument state names",
          instrument_state_name(InstrumentState::Stale) == QStringLiteral("STALE") &&
              instrument_state_name(InstrumentState::Disabled) == QStringLiteral("DISABLED"));

    SingleFlightGate gate;
    check("gate starts empty", !gate.busy() && gate.try_begin(QStringLiteral("mt5-batch")));
    check("gate refuses a second job",
          !gate.try_begin(QStringLiteral("mt5-batch")) && gate.in_flightCount() == 1);
    gate.finish(QStringLiteral("mt5-batch"));
    check("gate releases", !gate.busy() && gate.try_begin(QStringLiteral("mt5-batch")));

    QVector<MonitorInstrument> instruments;
    for (const char* symbol : {"EURUSD", "XAUUSD", "Volatility 75 Index"}) {
        MonitorInstrument instrument;
        instrument.symbol = QString::fromLatin1(symbol);
        instruments.append(instrument);
    }
    instruments[1].enabled = false;
    const QStringList batch = refresh_batch(instruments);
    check("one batch for the whole watchlist",
          batch == QStringList{QStringLiteral("EURUSD"), QStringLiteral("Volatility 75 Index")},
          batch.join(QLatin1Char(',')));

    MonitorInstrument instrument;
    instrument.symbol = QStringLiteral("EURUSD");
    check("health connected",
          evaluate_instrument_health(instrument, true, true, 1000, 2000, 120, {}, {}, {}).state ==
              InstrumentState::Connected);
    check("health stale by age",
          evaluate_instrument_health(instrument, true, true, 1000, 200000, 120, {}, {}, {}).state ==
              InstrumentState::Stale);
    check("health stale by timeframe",
          evaluate_instrument_health(instrument, true, true, 1000, 2000, 120, {QStringLiteral("M1")},
                                     {}, {}).state == InstrumentState::Stale);
    check("health disconnected",
          evaluate_instrument_health(instrument, true, false, 0, 0, 120, {}, {}, {}).state ==
              InstrumentState::Disconnected);
    check("health connecting",
          evaluate_instrument_health(instrument, false, false, 0, 0, 120, {}, {}, {}).state ==
              InstrumentState::Connecting);
    check("health error",
          evaluate_instrument_health(instrument, true, true, 0, 0, 120, {}, {},
                                     QStringLiteral("IPC failed")).state == InstrumentState::Error);
    instrument.enabled = false;
    check("health disabled",
          evaluate_instrument_health(instrument, true, true, 1000, 2000, 120, {}, {}, {}).state ==
              InstrumentState::Disabled);

    MonitorCatalog catalog;
    catalog.update(QVariantMap{
        {QStringLiteral("as_of"), QStringLiteral("2026-12-09T00:00:00Z")},
        {QStringLiteral("symbols"),
         QVariantList{
             QVariantMap{{QStringLiteral("name"), QStringLiteral("EURUSD")},
                         {QStringLiteral("category"), QStringLiteral("fx")}},
             QVariantMap{{QStringLiteral("name"), QStringLiteral("Volatility 75 Index")},
                         {QStringLiteral("category"), QStringLiteral("synthetic")}}}},
    });
    check("catalog count", catalog.count() == 2);
    check("catalog category",
          catalog.category(QStringLiteral("Volatility 75 Index")) == QStringLiteral("synthetic"));
    check("catalog membership",
          catalog.contains(QStringLiteral("EURUSD")) &&
              !catalog.contains(QStringLiteral("GBPUSD")));
}

void test_watch_store() {
    const QString path = AppPaths::temp_file(
        QStringLiteral("monitor-selftest-%1.db").arg(unique_suffix()));
    const QString connection = QStringLiteral("monitor-selftest-%1").arg(unique_suffix());
    QString eurusd_id;

    {
        QSqlDatabase db = QSqlDatabase::addDatabase(QStringLiteral("QSQLITE"), connection);
        db.setDatabaseName(path);
        const bool opened = db.open();
        check("sqlite opens", opened, db.lastError().text());
        if (opened) {
            check("schema applies", MonitorWatchStore::ensure_schema(db).is_ok());
            MonitorWatchStore store(db);

            MonitorInstrument eurusd;
            eurusd.symbol = QStringLiteral("EURUSD");
            eurusd.category = QStringLiteral("fx");
            MonitorInstrument synthetic;
            synthetic.symbol = QStringLiteral("Volatility 75 Index");
            synthetic.category = QStringLiteral("synthetic");
            synthetic.timeframes = {QStringLiteral("M15"), QStringLiteral("M5"),
                                    QStringLiteral("M1")};

            auto saved_eurusd = store.upsert(eurusd);
            auto saved_synthetic = store.upsert(synthetic);
            check("insert returns a row", saved_eurusd.is_ok() && !saved_eurusd.value().id.isEmpty());
            eurusd_id = saved_eurusd.value().id;
            check("two instruments",
                  store.list().is_ok() && store.list().value().size() == 2);
            check("timeframes persisted",
                  store.get(saved_synthetic.value().id).value().timeframes ==
                      QStringList{QStringLiteral("M15"), QStringLiteral("M5"),
                                  QStringLiteral("M1")});
            check("disable instrument",
                  store.set_enabled(eurusd_id, false).is_ok() &&
                      !store.get(eurusd_id).value().enabled);
            check("update timeframes",
                  store.set_timeframes(eurusd_id, {QStringLiteral("H4"), QStringLiteral("M1")})
                          .is_ok() &&
                      store.get(eurusd_id).value().timeframes ==
                          QStringList{QStringLiteral("H4"), QStringLiteral("M1")});

            MonitorInstrument again;
            again.symbol = QStringLiteral("EURUSD");
            again.timeframes = {QStringLiteral("H4"), QStringLiteral("M1")};
            const auto updated = store.upsert(again);
            check("same symbol updates in place",
                  updated.is_ok() && updated.value().id == eurusd_id,
                  updated.is_ok() ? QString() : QString::fromStdString(updated.error()));
            check("still two rows", store.list().value().size() == 2);
            check("unknown id is an error", store.remove(QStringLiteral("nope")).is_err());
        }
        db.close();
        check("persisted file exists", QFileInfo::exists(path));
    }
    QSqlDatabase::removeDatabase(connection);

    {
        QSqlDatabase db = QSqlDatabase::addDatabase(QStringLiteral("QSQLITE"), connection);
        db.setDatabaseName(path);
        if (db.open()) {
            MonitorWatchStore store(db);
            const auto rows = store.list();
            check("watchlist restored after reopen", rows.is_ok() && rows.value().size() == 2);
            const auto found = std::find_if(rows.value().begin(), rows.value().end(),
                                           [](const MonitorInstrument& row) {
                                               return row.symbol == QStringLiteral("EURUSD");
                                           });
            check("restored timeframes",
                  found != rows.value().end() &&
                      found->timeframes ==
                          QStringList{QStringLiteral("H4"), QStringLiteral("M1")});
            check("remove instrument",
                  found != rows.value().end() && store.remove(found->id).is_ok() &&
                      store.list().value().size() == 1);
        }
        db.close();
    }
    QSqlDatabase::removeDatabase(connection);
    QFile::remove(path);
}

void test_reliability_helpers() {
    check("detection allowed when running", detection_allowed(ServiceState::Running));
    check("detection allowed when degraded", detection_allowed(ServiceState::Degraded));
    check("detection blocked when paused", !detection_allowed(ServiceState::Paused));
    check("detection blocked when stopped", !detection_allowed(ServiceState::Stopped));
    check("detection blocked when stopping", !detection_allowed(ServiceState::Stopping));
    check("detection blocked on error", !detection_allowed(ServiceState::Error));

    const FlushDecision launch = decide_flush(false, true, false, false, true);
    check("flush launches once", launch.launch && !launch.rearm);
    const FlushDecision in_flight = decide_flush(false, true, true, false, true);
    check("flush rearms after an in-flight call", !in_flight.launch && in_flight.rearm);
    const FlushDecision armed = decide_flush(false, true, false, true, true);
    check("flush never double-arms", !armed.launch && !armed.rearm);
    const FlushDecision paused = decide_flush(false, false, false, false, true);
    check("flush blocked when paused", !paused.launch && !paused.rearm);
    const FlushDecision idle = decide_flush(false, true, false, false, false);
    check("flush blocked with nothing dirty", !idle.launch && !idle.rearm);

    RunToken token;
    const quint64 first = token.begin();
    check("run token is current", token.current(first));
    const quint64 second = token.begin();
    check("old run token is rejected", !token.current(first) && token.current(second));

    check("provisional needs a newer MTF",
          !provisional_anchor_ready(3, 3) && !provisional_anchor_ready(3, 2) &&
              provisional_anchor_ready(3, 4));
}

MonitorEvent make_event(const QString& status) {
    MonitorEvent event;
    event.eventId = QStringLiteral("evt-1");
    event.dedupKey = QStringLiteral("V75|M15|BOS|bullish|100|2026-01-10T00:00:00Z");
    event.instrument = QStringLiteral("V75");
    event.category = QStringLiteral("synthetic");
    event.timeframe = QStringLiteral("M15");
    event.eventType = QStringLiteral("BOS");
    event.direction = QStringLiteral("bullish");
    event.level = 100.0;
    event.eventTimeUtc = QStringLiteral("2026-01-10T00:00:00Z");
    event.detectedAtUtc = QStringLiteral("2026-01-10T00:00:01Z");
    event.asOfUtc = QStringLiteral("2026-01-10T00:00:00Z");
    event.sourceTopic = QStringLiteral("datahub:smc:mtf:V75");
    event.sourceComponent = QStringLiteral("mtf.py:last_event");
    event.sourceReference = QStringLiteral("topic#/timeframes/M15/last_event");
    event.confirmationStatus = status;
    event.candleClosed = status == QStringLiteral("confirmed");
    event.dataQuality = QJsonObject{{QStringLiteral("stale"), false}};
    event.priority = 50;
    event.payload = event.toJson();
    return event;
}

void test_event_store() {
    const MonitorEvent source = make_event(QStringLiteral("confirmed"));
    const MonitorEvent round_trip = MonitorEvent::fromJson(source.toJson());
    check("event JSON round-trip",
          round_trip.dedupKey == source.dedupKey && round_trip.level == 100.0 &&
              round_trip.confirmationStatus == source.confirmationStatus);

    const QString path = AppPaths::temp_file(
        QStringLiteral("monitor-events-selftest-%1.db").arg(unique_suffix()));
    const QString connection = QStringLiteral("monitor-events-selftest-%1").arg(unique_suffix());
    QString event_id;
    {
        QSqlDatabase db = QSqlDatabase::addDatabase(QStringLiteral("QSQLITE"), connection);
        db.setDatabaseName(path);
        const bool opened = db.open();
        check("event sqlite opens", opened, db.lastError().text());
        if (opened) {
            check("event schema applies", MonitorEventStore::ensure_schema(db).is_ok());
            MonitorEventStore store(db);
            const MonitorEvent provisional = make_event(QStringLiteral("provisional"));
            event_id = provisional.eventId;
            const auto first = store.record(provisional);
            check("event inserted",
                  first.is_ok() && first.value().outcome == EventRecordOutcome::Inserted);
            const auto again = store.record(provisional);
            check("same event is a duplicate",
                  again.is_ok() && again.value().outcome == EventRecordOutcome::Duplicate);
            const auto promoted = store.record(make_event(QStringLiteral("confirmed")));
            check("provisional promoted",
                  promoted.is_ok() &&
                      promoted.value().outcome == EventRecordOutcome::StatusUpdated &&
                      promoted.value().event.confirmationStatus == QStringLiteral("confirmed"));
            check("provenance kept on promotion",
                  promoted.value().event.sourceReference == provisional.sourceReference);
            check("history has two rows", store.history_count(event_id).value() == 2);
            const auto lower = store.record(make_event(QStringLiteral("provisional")));
            check("lower status ignored",
                  lower.is_ok() && lower.value().outcome == EventRecordOutcome::Duplicate);
            const auto invalid = store.record(make_event(QStringLiteral("invalidated")));
            check("invalidation recorded",
                  invalid.is_ok() &&
                      invalid.value().outcome == EventRecordOutcome::StatusUpdated);
            check("one event row", store.recent(10).value().size() == 1);

            check("flag absent by default", store.flags().value().isEmpty());
            check("flag persists", store.set_flag(QStringLiteral("V75|M15|swept_high"), true).is_ok());
            check("flag read back",
                  store.flags().value().value(QStringLiteral("V75|M15|swept_high")));

        }
        db.close();
    }
    QSqlDatabase::removeDatabase(connection);
    {
        QSqlDatabase db = QSqlDatabase::addDatabase(QStringLiteral("QSQLITE"), connection);
        db.setDatabaseName(path);
        if (db.open()) {
            MonitorEventStore store(db);
            // The rollback test now lives in its own database: this one holds
            // the single event promoted through its whole history.
            check("events restored after reopen", store.recent(10).value().size() == 1);
            check("history restored", store.history_count(event_id).value() == 3);
            check("flag restored after reopen",
                  store.flags().value().value(QStringLiteral("V75|M15|swept_high")));
            check("flags cleared by prefix",
                  store.clear_flags(QStringLiteral("V75|")).is_ok() &&
                      store.flags().value().isEmpty());
        }
        db.close();
    }
    QSqlDatabase::removeDatabase(connection);
    QFile::remove(path);

    // F3 rollback on its OWN database: dropping the history table here must not
    // destroy the rows the persistence checks above rely on.
    const QString rollback_path = AppPaths::temp_file(
        QStringLiteral("monitor-event-rollback-%1.db").arg(unique_suffix()));
    const QString rollback_connection =
        QStringLiteral("monitor-event-rollback-%1").arg(unique_suffix());
    {
        QSqlDatabase db = QSqlDatabase::addDatabase(QStringLiteral("QSQLITE"), rollback_connection);
        db.setDatabaseName(rollback_path);
        if (db.open() && MonitorEventStore::ensure_schema(db).is_ok()) {
            MonitorEventStore store(db);
            QSqlQuery drop(db);
            check("history table dropped for the rollback test",
                  drop.exec(QStringLiteral("DROP TABLE monitor_event_history")));
            MonitorEvent orphan = make_event(QStringLiteral("confirmed"));
            orphan.eventId = QStringLiteral("evt-rollback");
            orphan.dedupKey = QStringLiteral("V75|M1|BOS|bullish|200|2026-01-10T01:00:00Z");
            const auto failed = store.record(orphan);
            check("history failure is an error", failed.is_err());
            check("event insert rolled back", store.recent(10).value().isEmpty());
            check("schema recreates the history table",
                  MonitorEventStore::ensure_schema(db).is_ok());
            const auto retried = store.record(orphan);
            check("retry after rollback inserts",
                  retried.is_ok() &&
                      retried.value().outcome == EventRecordOutcome::Inserted);
        }
        db.close();
    }
    QSqlDatabase::removeDatabase(rollback_connection);
    QFile::remove(rollback_path);
}

void test_qualification_store() {
    const QString path = AppPaths::temp_file(
        QStringLiteral("monitor-qual-selftest-%1.db").arg(unique_suffix()));
    const QString connection = QStringLiteral("monitor-qual-selftest-%1").arg(unique_suffix());
    const QString day = QDateTime::currentDateTimeUtc().date().toString(Qt::ISODate);
    const QString qualification_id = QStringLiteral("qual-1");
    QString job_id;
    {
        QSqlDatabase db = QSqlDatabase::addDatabase(QStringLiteral("QSQLITE"), connection);
        db.setDatabaseName(path);
        const bool opened = db.open();
        check("qualification sqlite opens", opened, db.lastError().text());
        if (opened) {
            check("qualification schema applies",
                  MonitorQualificationStore::ensure_schema(db).is_ok());
            MonitorQualificationStore store(db);
            QJsonObject situation{
                {QStringLiteral("qualification_id"), qualification_id},
                {QStringLiteral("instrument"), QStringLiteral("V75")},
                {QStringLiteral("scenario"), QStringLiteral("setup_formation")},
                {QStringLiteral("direction"), QStringLiteral("bullish")},
                {QStringLiteral("anchor"), QStringLiteral("2026-01-10T10:00:00Z")},
                {QStringLiteral("event_ids"), QJsonArray::fromStringList({"a", "b"})},
                {QStringLiteral("timeframes"), QJsonArray::fromStringList({"H4", "M15"})},
                {QStringLiteral("context_hash"), QStringLiteral("hash1")},
                {QStringLiteral("validator_verdict"), QStringLiteral("NOT_RUN")},
                {QStringLiteral("mtf_verdict"), QStringLiteral("VALID")},
                {QStringLiteral("checks"), QJsonArray()},
                {QStringLiteral("blockers"), QJsonArray()},
                {QStringLiteral("awaiting"), QJsonArray()},
                {QStringLiteral("next_expected"), QJsonArray()}};
            check("qualification inserted",
                  store.upsert(situation, QStringLiteral("QUALIFYING"), QStringLiteral("detected"),
                               QStringLiteral("trig-1"), QStringLiteral("setup_analysis"),
                               {QStringLiteral("smc_analyst")})
                      .is_ok());
            check("first history row", store.history_count(qualification_id).value() == 1);
            check("qualification validated",
                  store.upsert(situation, QStringLiteral("VALIDATED"), QStringLiteral("checks pass"),
                               QStringLiteral("trig-1"), QStringLiteral("setup_analysis"),
                               {QStringLiteral("smc_analyst")})
                      .is_ok());
            check("second history row", store.history_count(qualification_id).value() == 2);
            check("same state adds no history",
                  store.upsert(situation, QStringLiteral("VALIDATED"), QStringLiteral("again"),
                               QStringLiteral("trig-1"), QStringLiteral("setup_analysis"), {})
                          .is_ok() &&
                      store.history_count(qualification_id).value() == 2);
            const auto first = store.reserve_job(qualification_id, QStringLiteral("trig-1"),
                                                QStringLiteral("setup_analysis"),
                                                {QStringLiteral("smc_analyst")});
            check("job reserved", first.is_ok() && first.value().created);
            job_id = first.value().id;
            const auto second = store.reserve_job(qualification_id, QStringLiteral("trig-1"),
                                                 QStringLiteral("setup_analysis"),
                                                 {QStringLiteral("smc_analyst")});
            check("same trigger is idempotent",
                  second.is_ok() && !second.value().created && second.value().id == job_id);
            const auto usage = store.usage_for(QStringLiteral("V75"));
            check("usage counts the job",
                  usage.is_ok() && usage.value().value(QStringLiteral("hour_count")).toInt() == 1);
            check("budget recorded",
                  store.record_budget(day, QStringLiteral("V75"), qualification_id, job_id, 100, 50)
                      .is_ok());
            const auto usage_after = store.usage_for(QStringLiteral("V75"));
            check("usage sums tokens",
                  usage_after.value().value(QStringLiteral("tokens_today")).toInt() == 150);
        }
        db.close();
    }
    QSqlDatabase::removeDatabase(connection);
    {
        QSqlDatabase db = QSqlDatabase::addDatabase(QStringLiteral("QSQLITE"), connection);
        db.setDatabaseName(path);
        if (db.open()) {
            MonitorQualificationStore store(db);
            check("qualification restored after reopen", store.recent(10).value().size() == 1);
            check("history restored", store.history_count(qualification_id).value() == 2);
            check("job restored", store.jobs(QStringLiteral("pending")).value().size() == 1);
        }
        db.close();
    }
    QSqlDatabase::removeDatabase(connection);
    QFile::remove(path);
}

void test_notification_policy() {
    NotificationPolicy policy; // external channels OFF by default
    MonitorEvent event;
    event.eventId = QStringLiteral("evt-1");
    event.dedupKey = QStringLiteral("k1");
    event.instrument = QStringLiteral("V75");
    event.timeframe = QStringLiteral("M15");
    event.eventType = QStringLiteral("BOS");
    event.direction = QStringLiteral("bullish");
    event.level = 100.0;
    event.priority = 60;
    event.eventTimeUtc = QStringLiteral("2026-01-10T10:00:00Z");
    event.confirmationStatus = QStringLiteral("provisional");

    const auto provisional = decide_for_event(event, policy);
    check("provisional is labelled",
          provisional.notify && provisional.message.contains(QStringLiteral("PROVISIONAL")) &&
              !provisional.external);
    MonitorEvent confirmed = event;
    confirmed.confirmationStatus = QStringLiteral("confirmed");
    check("promotion has a distinct key",
          decide_for_event(confirmed, policy).dedupKey != provisional.dedupKey);
    policy.notifyProvisional = false;
    check("provisional can be disabled", !decide_for_event(event, policy).notify);
    policy.notifyProvisional = true;

    InstrumentHealth up;
    up.symbol = QStringLiteral("V75");
    up.state = InstrumentState::Connected;
    InstrumentHealth down = up;
    down.state = InstrumentState::Disconnected;
    down.detail = QStringLiteral("pipe closed");
    check("health loss is critical",
          decide_for_health(up.symbol, up, down, policy).critical);
    check("health recovery is critical",
          decide_for_health(down.symbol, down, up, policy).critical);
    check("health without transition is ignored",
          !decide_for_health(up.symbol, up, up, policy).notify);

    QJsonObject qualification{
        {QStringLiteral("qualification_id"), QStringLiteral("q1")},
        {QStringLiteral("instrument"), QStringLiteral("V75")},
        {QStringLiteral("scenario"), QStringLiteral("execution_confirmation")},
        {QStringLiteral("mtf_verdict"), QStringLiteral("CAUTION")},
        {QStringLiteral("validator_verdict"), QStringLiteral("NOT_RUN")}};
    const auto validated =
        decide_for_qualification(qualification, QStringLiteral("AWAITING_CONFIRMATION"),
                                 QStringLiteral("VALIDATED"), policy);
    check("validated message keeps the real verdicts",
          validated.notify && validated.message.contains(QStringLiteral("CAUTION")) &&
              validated.message.contains(QStringLiteral("NOT_RUN")) &&
              validated.message.contains(QStringLiteral("no order")));
    check("repeated qualification state is ignored",
          !decide_for_qualification(qualification, QStringLiteral("VALIDATED"),
                                    QStringLiteral("VALIDATED"), policy).notify);

    ResearchJob job;
    job.id = QStringLiteral("j1");
    job.state = QStringLiteral("completed");
    job.profile = QStringLiteral("setup_analysis");
    job.sessionId = QStringLiteral("s1");
    check("research completion notifies",
          decide_for_research(job, QStringLiteral("V75"), QStringLiteral("running"), policy).notify);
    check("research without transition is ignored",
          !decide_for_research(job, QStringLiteral("V75"), QStringLiteral("completed"),
                               policy).notify);

    NotificationDecision normal;
    normal.notify = true;
    const auto loss = decide_for_health(up.symbol, up, down, policy);
    check("cooldown never hides a critical transition", cooldown_allows(loss, 300, 1));
    check("cooldown blocks a normal repeat", !cooldown_allows(normal, 300, 1));
    check("cooldown expires", cooldown_allows(normal, 300, 301));
}

void test_notification_store() {
    const QString path = AppPaths::temp_file(
        QStringLiteral("monitor-notify-selftest-%1.db").arg(unique_suffix()));
    const QString connection = QStringLiteral("monitor-notify-selftest-%1").arg(unique_suffix());
    {
        QSqlDatabase db = QSqlDatabase::addDatabase(QStringLiteral("QSQLITE"), connection);
        db.setDatabaseName(path);
        const bool opened = db.open();
        check("notification sqlite opens", opened, db.lastError().text());
        if (opened) {
            check("notification schema applies", MonitorNotificationStore::ensure_schema(db).is_ok());
            MonitorNotificationStore store(db);
            NotificationRecord record;
            record.id = QStringLiteral("n1");
            record.dedupKey = QStringLiteral("market|V75|k1|confirmed");
            record.symbol = QStringLiteral("V75");
            record.category = QStringLiteral("market");
            record.eventType = QStringLiteral("BOS");
            record.priority = 60;
            record.title = QStringLiteral("title");
            record.message = QStringLiteral("message");
            record.status = QStringLiteral("recorded");
            record.createdAt = QDateTime::currentDateTimeUtc().toString(Qt::ISODate);
            const auto first = store.insert(record);
            check("notification inserted", first.is_ok() && first.value());
            const auto again = store.insert(record);
            check("notification deduplicated", again.is_ok() && !again.value());
            check("delivery created",
                  store.ensure_delivery(record.id, QStringLiteral("ntfy")).is_ok());
            check("delivery is unique",
                  store.ensure_delivery(record.id, QStringLiteral("ntfy")).is_ok() &&
                      store.deliveries(record.id).value().size() == 1);
            const auto due = store.due_deliveries();
            check("delivery is due", due.is_ok() && due.value().size() == 1);
            const qint64 delivery_id = due.value().first().id;
            check("first claim wins", store.claim_delivery(delivery_id).value());
            check("second claim loses", !store.claim_delivery(delivery_id).value());
            check("delivery released after crash",
                  store.release_sending().is_ok() &&
                      store.deliveries(record.id).value().first().status ==
                          QStringLiteral("pending"));
            check("delivery claimed again", store.claim_delivery(delivery_id).value());
            check("delivery finished",
                  store.finish_delivery(delivery_id, QStringLiteral("delivered"), {}, {})
                      .is_ok());
            check("notification status updated",
                  store.set_notification_status(record.id, QStringLiteral("delivered")).is_ok());
            check("latest filter finds it",
                  store.recent(10, QStringLiteral("V75"), QStringLiteral("market"),
                               QStringLiteral("delivered")).value().size() == 1);
            check("last notification time known",
                  store.last_notification_ms(QStringLiteral("V75")).value() >= 0);
        }
        db.close();
    }
    QSqlDatabase::removeDatabase(connection);
    QFile::remove(path);
}

} // namespace

int run_monitor_selftest() {
    failures = 0;
    std::printf("== monitor self-test (P4.1/P4.2) ==\n");
    test_pure_helpers();
    test_reliability_helpers();
    test_watch_store();
    test_event_store();
    test_qualification_store();
    test_notification_policy();
    test_notification_store();
    std::printf("%d monitor check(s) failed\n", failures);
    return failures == 0 ? 0 : 1;
}

} // namespace fincept::monitor
