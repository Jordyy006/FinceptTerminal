#include "monitor/MonitorQualificationService.h"

#include "datahub/DataHub.h"
#include "python/PythonRunner.h"
#include "services/agents/ResearchSessionRunner.h"
#include "storage/repositories/MonitorEventRepository.h"
#include "storage/repositories/MonitorQualificationRepository.h"
#include "storage/repositories/MonitorWatchRepository.h"
#include "storage/repositories/SettingsRepository.h"

#include <QDateTime>
#include <QHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QTimer>

namespace fincept::monitor {

namespace {

constexpr const char* kAnalystScript = "custom/analyst.py";
constexpr int kCycleMs = 60 * 1000;
constexpr int kMaxEventsPerCycle = 500;
constexpr const char* kAutoKey = "monitor.automatic_research_enabled";

QStringList string_list(const QJsonArray& array) {
    QStringList out;
    for (const QJsonValue& value : array)
        out << value.toString();
    return out;
}

} // namespace

MonitorQualificationService& MonitorQualificationService::instance() {
    static MonitorQualificationService service;
    return service;
}

MonitorQualificationService::MonitorQualificationService() {
    timer_ = new QTimer(this);
    timer_->setInterval(kCycleMs);
    connect(timer_, &QTimer::timeout, this, &MonitorQualificationService::cycle);

    runner_ = new services::ResearchSessionRunner(this);
    connect(runner_, &services::ResearchSessionRunner::usage_reported, this,
            [this](int prompt, int completion) {
                job_prompt_tokens_ = prompt;
                job_completion_tokens_ = completion;
            });
    connect(runner_, &services::ResearchSessionRunner::saved, this,
            [this](const QString& sessionId, const QString&) {
                if (running_job_.id.isEmpty())
                    return;
                running_job_.state = QStringLiteral("completed");
                running_job_.sessionId = sessionId;
                running_job_.promptTokens = job_prompt_tokens_;
                running_job_.completionTokens = job_completion_tokens_;
                (void)MonitorQualificationRepository::instance().update_job(running_job_);
                (void)MonitorQualificationRepository::instance().record_budget(
                    QDateTime::currentDateTimeUtc().date().toString(Qt::ISODate),
                    running_symbol_, running_job_.qualificationId, running_job_.id,
                    job_prompt_tokens_, job_completion_tokens_);
                emit research_job_changed(running_job_.id, running_job_.state);
                clear_running_job();
            });
    connect(runner_, &services::ResearchSessionRunner::failed, this,
            [this](const QString& stage, const QString& error) {
                if (running_job_.id.isEmpty())
                    return;
                running_job_.state = QStringLiteral("failed");
                running_job_.error = QStringLiteral("%1: %2").arg(stage, error);
                running_job_.promptTokens = job_prompt_tokens_;
                running_job_.completionTokens = job_completion_tokens_;
                (void)MonitorQualificationRepository::instance().update_job(running_job_);
                emit research_job_changed(running_job_.id, running_job_.state);
                clear_running_job();
            });
    connect(runner_, &services::ResearchSessionRunner::cancelled, this, [this] {
        if (running_job_.id.isEmpty())
            return;
        running_job_.state = QStringLiteral("cancelled");
        (void)MonitorQualificationRepository::instance().update_job(running_job_);
        emit research_job_changed(running_job_.id, running_job_.state);
        clear_running_job();
    });
    connect(runner_, &services::ResearchSessionRunner::run_finished, this, [this] {
        QTimer::singleShot(0, this, &MonitorQualificationService::dispatch_pending);
    });
}

MonitorQualificationService::~MonitorQualificationService() {
    if (timer_)
        timer_->stop();
}

void MonitorQualificationService::start() {
    if (started_)
        return;
    started_ = true;
    shutting_down_ = false;
    // An interrupted session is marked, never replayed automatically.
    auto running = MonitorQualificationRepository::instance().jobs(QStringLiteral("running"));
    if (running.is_ok()) {
        for (ResearchJob job : running.value()) {
            job.state = QStringLiteral("interrupted");
            job.error = QStringLiteral("application stopped during the research");
            (void)MonitorQualificationRepository::instance().update_job(job);
        }
    }
    clear_running_job();
    timer_->start();
    QTimer::singleShot(0, this, &MonitorQualificationService::cycle);
}

void MonitorQualificationService::stop() {
    shutting_down_ = true;
    if (timer_)
        timer_->stop();
    if (runner_)
        runner_->cancel();
    started_ = false;
}

bool MonitorQualificationService::automaticResearchEnabled() const {
    const auto value = SettingsRepository::instance().get(QString::fromLatin1(kAutoKey),
                                                          QStringLiteral("0"));
    return value.is_ok() && value.value() == QStringLiteral("1");
}

void MonitorQualificationService::setAutomaticResearchEnabled(bool enabled) {
    (void)SettingsRepository::instance().set(QString::fromLatin1(kAutoKey),
                                             enabled ? QStringLiteral("1") : QStringLiteral("0"),
                                             QStringLiteral("monitor"));
    if (enabled)
        dispatch_pending();
}

void MonitorQualificationService::cycle_now() { cycle(); }

void MonitorQualificationService::cycle() {
    if (!started_ || in_flight_ || shutting_down_)
        return;

    const auto watches = MonitorWatchRepository::instance().list_all();
    if (watches.is_err()) {
        emit error_occurred(QString::fromStdString(watches.error()));
        return;
    }
    const auto events = MonitorEventRepository::instance().recent(kMaxEventsPerCycle);
    if (events.is_err()) {
        emit error_occurred(QString::fromStdString(events.error()));
        return;
    }
    QHash<QString, QVector<MonitorEvent>> by_symbol;
    for (const MonitorEvent& event : events.value())
        by_symbol[event.instrument].append(event);
    if (by_symbol.isEmpty())
        return;

    QJsonArray instruments;
    for (const MonitorInstrument& watch : watches.value()) {
        if (!watch.enabled)
            continue;
        const QVector<MonitorEvent> rows = by_symbol.value(watch.symbol);
        if (rows.isEmpty())
            continue;
        QJsonObject row;
        row.insert(QStringLiteral("symbol"), watch.symbol);
        row.insert(QStringLiteral("category"), watch.category);
        row.insert(QStringLiteral("enabled"), watch.enabled);
        row.insert(QStringLiteral("as_of"),
                   QDateTime::currentDateTimeUtc().toString(Qt::ISODate));
        QJsonArray event_array;
        for (const MonitorEvent& event : rows)
            event_array.append(event.toJson());
        row.insert(QStringLiteral("events"), event_array);
        QJsonObject frames;
        if (gather_candles(watch, &frames))
            row.insert(QStringLiteral("candles"), frames);
        const auto usage = MonitorQualificationRepository::instance().usage_for(watch.symbol);
        row.insert(QStringLiteral("usage"), usage.is_ok() ? usage.value() : QJsonObject{});
        instruments.append(row);
    }
    if (instruments.isEmpty())
        return;

    QJsonObject batch;
    batch.insert(QStringLiteral("instruments"), instruments);
    batch.insert(QStringLiteral("policy"), policy_json());
    batch.insert(QStringLiteral("now"), QDateTime::currentDateTimeUtc().toString(Qt::ISODate));

    in_flight_ = true;
    python::PythonRunner::instance().run(
        kAnalystScript, {"monitor-qualify", "--data", "-"},
        [this](python::PythonResult result) {
            in_flight_ = false;
            if (shutting_down_)
                return;
            if (!result.success) {
                emit error_occurred(result.error.isEmpty() ? result.output.left(300)
                                                           : result.error);
                return;
            }
            const QJsonDocument document =
                QJsonDocument::fromJson(python::extract_json(result.output).toUtf8());
            if (!document.isObject()) {
                emit error_occurred(QStringLiteral("invalid monitor-qualify JSON"));
                return;
            }
            const QJsonObject object = document.object();
            int qualifications = 0;
            int jobs_queued = 0;
            for (const QJsonValue& value :
                 object.value(QStringLiteral("qualifications")).toArray()) {
                const QJsonObject qualification = value.toObject();
                const QJsonObject policy = qualification.value(QStringLiteral("policy")).toObject();
                const QString state = qualification.value(QStringLiteral("state")).toString();
                const QStringList agents = string_list(policy.value(QStringLiteral("agents")).toArray());
                const QJsonArray blockers = qualification.value(QStringLiteral("blockers")).toArray();
                const QJsonArray awaiting = qualification.value(QStringLiteral("awaiting")).toArray();
                const QString reason =
                    state == QStringLiteral("VALIDATED")
                        ? QStringLiteral("validated")
                        : (!blockers.isEmpty() ? blockers.first().toString()
                                              : (!awaiting.isEmpty() ? awaiting.first().toString()
                                                                    : state));
                const QString id = qualification.value(QStringLiteral("qualification_id")).toString();
                const QString trigger = policy.value(QStringLiteral("trigger_key")).toString();
                const QString profile = policy.value(QStringLiteral("profile")).toString();
                const auto written = MonitorQualificationRepository::instance().upsert(
                    qualification, state, reason, trigger, profile, agents);
                if (written.is_err()) {
                    emit error_occurred(QString::fromStdString(written.error()));
                    continue;
                }
                ++qualifications;
                emit qualification_updated(id, state);
                if (!policy.value(QStringLiteral("allowed")).toBool())
                    continue;
                auto job = MonitorQualificationRepository::instance().reserve_job(
                    id, trigger, profile, agents);
                if (job.is_ok() && (job.value().created || job.value().state == QStringLiteral("pending")))
                    ++jobs_queued;
            }
            emit cycle_finished(qualifications, jobs_queued);
            dispatch_pending();
        },
        {}, QJsonDocument(batch).toJson(QJsonDocument::Compact));
}

void MonitorQualificationService::dispatch_pending() {
    if (!running_job_.id.isEmpty() || shutting_down_ || !automaticResearchEnabled())
        return;
    const auto jobs = MonitorQualificationRepository::instance().jobs(QStringLiteral("pending"), 5);
    if (jobs.is_err() || jobs.value().isEmpty())
        return;
    start_job(jobs.value().first());
}

void MonitorQualificationService::start_job(const ResearchJob& job) {
    const auto qualification = MonitorQualificationRepository::instance().get(job.qualificationId);
    if (qualification.is_err()) {
        ResearchJob failed = job;
        failed.state = QStringLiteral("failed");
        failed.error = QStringLiteral("qualification not found");
        (void)MonitorQualificationRepository::instance().update_job(failed);
        emit research_job_changed(job.id, failed.state);
        return;
    }
    const QJsonObject situation = qualification.value();
    const QString symbol = situation.value(QStringLiteral("instrument")).toString();

    MonitorInstrument watch;
    watch.symbol = symbol;
    const auto watches = MonitorWatchRepository::instance().list_all();
    if (watches.is_ok()) {
        for (const MonitorInstrument& candidate : watches.value()) {
            if (candidate.symbol == symbol) {
                watch = candidate;
                break;
            }
        }
    }
    QJsonObject frames;
    if (!gather_candles(watch, &frames)) {
        ResearchJob failed = job;
        failed.state = QStringLiteral("failed");
        failed.error = QStringLiteral("no candles for a headless market context");
        (void)MonitorQualificationRepository::instance().update_job(failed);
        emit research_job_changed(job.id, failed.state);
        QTimer::singleShot(0, this, &MonitorQualificationService::dispatch_pending);
        return;
    }

    running_job_ = job;
    running_symbol_ = symbol;
    job_prompt_tokens_ = 0;
    job_completion_tokens_ = 0;
    running_job_.state = QStringLiteral("running");
    (void)MonitorQualificationRepository::instance().update_job(running_job_);
    emit research_job_changed(job.id, running_job_.state);

    services::ResearchSessionRunner::LaunchRequest request;
    request.instrument = symbol;
    request.category = watch.category;
    request.timeframes = watch.timeframes;
    request.frames = frames;
    request.agents = job.agents;
    request.origin = QStringLiteral("monitor");
    runner_->start(request);
}

void MonitorQualificationService::clear_running_job() {
    running_job_ = ResearchJob{};
    running_symbol_.clear();
    job_prompt_tokens_ = 0;
    job_completion_tokens_ = 0;
}

bool MonitorQualificationService::gather_candles(const MonitorInstrument& instrument,
                                                 QJsonObject* frames) const {
    if (instrument.symbol.isEmpty())
        return false;
    QJsonObject collected;
    for (const QString& timeframe : instrument.timeframes) {
        const QVariant raw = datahub::DataHub::instance().peek_raw(
            QStringLiteral("smc:candle:%1:%2").arg(instrument.symbol, timeframe));
        const QVariantList rows = raw.toList();
        if (rows.isEmpty())
            return false;
        QJsonArray array;
        for (const QVariant& row : rows)
            array.append(QJsonObject::fromVariantMap(row.toMap()));
        collected.insert(timeframe, array);
    }
    *frames = collected;
    return true;
}

QJsonObject MonitorQualificationService::policy_json() const {
    QJsonObject policy;
    policy.insert(QStringLiteral("global_automatic_research_enabled"),
                  automaticResearchEnabled());
    const struct {
        const char* setting;
        const char* field;
    } kMap[] = {
        {"monitor.max_research_per_instrument_per_hour", "max_research_per_instrument_per_hour"},
        {"monitor.max_research_per_instrument_per_day", "max_research_per_instrument_per_day"},
        {"monitor.max_concurrent_research_sessions", "max_concurrent_research_sessions"},
        {"monitor.cooldown_seconds_per_instrument", "cooldown_seconds_per_instrument"},
        {"monitor.cooldown_seconds_per_policy", "cooldown_seconds_per_policy"},
        {"monitor.max_tokens_per_research", "max_tokens_per_research"},
        {"monitor.max_total_tokens_per_day", "max_total_tokens_per_day"},
    };
    for (const auto& entry : kMap) {
        const auto value = SettingsRepository::instance().get(QString::fromLatin1(entry.setting));
        if (value.is_err() || value.value().isEmpty())
            continue;
        bool ok = false;
        const int number = value.value().toInt(&ok);
        if (ok && number > 0)
            policy.insert(QString::fromLatin1(entry.field), number);
    }
    return policy;
}

} // namespace fincept::monitor
