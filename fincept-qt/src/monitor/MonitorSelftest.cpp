#include "monitor/MonitorSelftest.h"

#include "core/config/AppPaths.h"
#include "monitor/MonitorCatalog.h"
#include "monitor/MonitorTypes.h"
#include "monitor/MonitorWatchStore.h"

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
            check("same symbol updates in place",
                  store.upsert(again).value().id == eurusd_id);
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

} // namespace

int run_monitor_selftest() {
    failures = 0;
    std::printf("== monitor self-test (P4.1) ==\n");
    test_pure_helpers();
    test_watch_store();
    std::printf("%d monitor check(s) failed\n", failures);
    return failures == 0 ? 0 : 1;
}

} // namespace fincept::monitor
