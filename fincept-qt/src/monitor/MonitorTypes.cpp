#include "monitor/MonitorTypes.h"

#include <QHash>

namespace fincept::monitor {

QString service_state_name(ServiceState state) {
    switch (state) {
    case ServiceState::Stopped:
        return QStringLiteral("STOPPED");
    case ServiceState::Starting:
        return QStringLiteral("STARTING");
    case ServiceState::Running:
        return QStringLiteral("RUNNING");
    case ServiceState::Paused:
        return QStringLiteral("PAUSED");
    case ServiceState::Degraded:
        return QStringLiteral("DEGRADED");
    case ServiceState::Error:
        return QStringLiteral("ERROR");
    case ServiceState::Stopping:
        return QStringLiteral("STOPPING");
    }
    return QStringLiteral("ERROR");
}

QString instrument_state_name(InstrumentState state) {
    switch (state) {
    case InstrumentState::Disabled:
        return QStringLiteral("DISABLED");
    case InstrumentState::Connecting:
        return QStringLiteral("CONNECTING");
    case InstrumentState::Connected:
        return QStringLiteral("CONNECTED");
    case InstrumentState::Disconnected:
        return QStringLiteral("DISCONNECTED");
    case InstrumentState::Stale:
        return QStringLiteral("STALE");
    case InstrumentState::Error:
        return QStringLiteral("ERROR");
    }
    return QStringLiteral("ERROR");
}

int timeframe_seconds(const QString& timeframe) {
    static const QHash<QString, int> kSeconds = {
        {QStringLiteral("M1"), 60},     {QStringLiteral("M5"), 300},
        {QStringLiteral("M15"), 900},   {QStringLiteral("H1"), 3600},
        {QStringLiteral("H4"), 14400},  {QStringLiteral("D1"), 86400},
        {QStringLiteral("W1"), 604800},
    };
    return kSeconds.value(timeframe.trimmed().toUpper(), 0);
}

int stale_after_seconds(const QString& timeframe, double factor) {
    const int seconds = timeframe_seconds(timeframe);
    return seconds > 0 ? static_cast<int>(seconds * factor) : 0;
}

bool SingleFlightGate::try_begin(const QString& key) {
    if (key.isEmpty() || in_flight_.contains(key))
        return false;
    in_flight_.insert(key);
    return true;
}

void SingleFlightGate::finish(const QString& key) { in_flight_.remove(key); }

QStringList refresh_batch(const QVector<MonitorInstrument>& instruments) {
    QStringList batch;
    for (const MonitorInstrument& instrument : instruments) {
        if (instrument.enabled && !instrument.symbol.isEmpty())
            batch << instrument.symbol;
    }
    batch.removeDuplicates();
    return batch;
}

bool detection_allowed(ServiceState state) {
    return state == ServiceState::Running || state == ServiceState::Degraded;
}

FlushDecision decide_flush(bool shuttingDown, bool allowed, bool inFlight,
                           bool timerActive, bool hasDirty) {
    if (shuttingDown || !allowed || !hasDirty)
        return {};
    if (inFlight)
        return {false, true};
    if (timerActive)
        return {};
    return {true, false};
}

bool provisional_anchor_ready(qint64 provisionalSeq, qint64 latestMtfSeq) {
    return latestMtfSeq > provisionalSeq;
}

InstrumentHealth evaluate_instrument_health(const MonitorInstrument& instrument,
                                            bool catalogKnown, bool catalogHas,
                                            qint64 lastDataMs, qint64 nowMs,
                                            int staleAfterSeconds,
                                            const QStringList& staleTimeframes,
                                            const QStringList& missingTimeframes,
                                            const QString& lastError) {
    InstrumentHealth health;
    health.symbol = instrument.symbol;
    health.catalogKnown = catalogKnown && catalogHas;
    health.lastDataMs = lastDataMs;
    health.lastError = lastError;
    health.staleTimeframes = staleTimeframes;
    health.missingTimeframes = missingTimeframes;

    if (!instrument.enabled) {
        health.state = InstrumentState::Disabled;
        health.detail = QStringLiteral("disabled");
        return health;
    }
    if (!catalogKnown) {
        health.state = InstrumentState::Connecting;
        health.detail = QStringLiteral("waiting for the MT5 catalog");
        return health;
    }
    if (!catalogHas) {
        health.state = InstrumentState::Disconnected;
        health.detail = QStringLiteral("not in the MT5 catalog");
        return health;
    }
    if (!lastError.isEmpty() && lastDataMs == 0) {
        health.state = InstrumentState::Error;
        health.detail = lastError;
        return health;
    }
    if (lastDataMs == 0) {
        health.state = InstrumentState::Connecting;
        health.detail = QStringLiteral("no data yet");
        return health;
    }
    if (!staleTimeframes.isEmpty() || !missingTimeframes.isEmpty()) {
        QStringList parts;
        if (!staleTimeframes.isEmpty())
            parts << QStringLiteral("stale: ") + staleTimeframes.join(QLatin1Char(','));
        if (!missingTimeframes.isEmpty())
            parts << QStringLiteral("missing: ") + missingTimeframes.join(QLatin1Char(','));
        health.state = InstrumentState::Stale;
        health.detail = parts.join(QStringLiteral("; "));
        return health;
    }
    if (staleAfterSeconds > 0 && nowMs > lastDataMs &&
        (nowMs - lastDataMs) > static_cast<qint64>(staleAfterSeconds) * 1000) {
        health.state = InstrumentState::Stale;
        health.detail = QStringLiteral("no update for %1 s").arg((nowMs - lastDataMs) / 1000);
        return health;
    }
    if (!lastError.isEmpty()) {
        health.state = InstrumentState::Stale;
        health.detail = lastError;
        return health;
    }
    health.state = InstrumentState::Connected;
    health.detail = QStringLiteral("all timeframes fresh");
    return health;
}

} // namespace fincept::monitor
