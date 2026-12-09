#include "services/agents/ResearchSessionRunner.h"

#include "core/config/AppPaths.h"
#include "python/PythonRunner.h"
#include "services/llm/LlmService.h"

#include <QDateTime>
#include <QFile>
#include <QJsonDocument>
#include <QPointer>
#include <QSet>
#include <QTimer>
#include <QUuid>

#include <vector>

namespace fincept::services {

namespace {

constexpr const char* kResearchAnalyst = "custom/analyst.py";
constexpr int kAgentRetries = 2;
constexpr int kParseRetries = 1; // a received but non-JSON answer gets one targeted retry

QString short_id(const QString& id) {
    return id.left(8);
}

// Single point for the AI Research output budget. By default every role uses
// the user's Max Tokens setting, passed explicitly so a per-profile 4096 can
// not silently override it. FINCEPT_AI_RESEARCH_TOKEN_POLICY is a JSON object
// {agent: tokens} for per-role tuning, e.g. {"red_team": 12000}.
int output_budget_for(const QString& agent) {
    static const QHash<QString, int> overrides = [] {
        QHash<QString, int> map;
        const QJsonObject obj = QJsonDocument::fromJson(
                                   qgetenv("FINCEPT_AI_RESEARCH_TOKEN_POLICY"))
                                   .object();
        for (auto it = obj.begin(); it != obj.end(); ++it)
            if (it.value().isDouble() && it.value().toInt() > 0)
                map.insert(it.key(), it.value().toInt());
        return map;
    }();
    const int role_cap = overrides.value(agent, 0);
    if (role_cap > 0)
        return role_cap;
    return qMax(0, ai_chat::LlmService::instance().active_max_tokens());
}

bool has_json_object(const QString& text) {
    const int start = text.indexOf(QLatin1Char('{'));
    const int end = text.lastIndexOf(QLatin1Char('}'));
    if (start < 0 || end <= start)
        return false;
    QJsonParseError error{};
    QJsonDocument::fromJson(text.mid(start, end - start + 1).toUtf8(), &error);
    return error.error == QJsonParseError::NoError;
}

} // namespace

ResearchSessionRunner::ResearchSessionRunner(QObject* parent) : QObject(parent) {
    connect(&ai_chat::LlmService::instance(), &ai_chat::LlmService::finished_streaming,
            this, [this](const ai_chat::LlmResponse& response) { on_llm_finished(response); });
}

ResearchSessionRunner::~ResearchSessionRunner() = default;

void ResearchSessionRunner::reset_state() {
    agent_prompts_ = QJsonArray();
    agent_answers_ = QJsonObject();
    prior_agents_.clear();
    agent_index_ = 0;
    agent_retries_ = 0;
    agent_parse_retries_ = 0;
    repair_attempted_.clear();
    repair_queue_.clear();
    repair_instructions_.clear();
    repairing_agent_.clear();
    current_agent_.clear();
    pending_session_.clear();
    reply_buffer_.clear();
    llm_provider_.clear();
    llm_model_.clear();
    agent_started_at_.clear();
    current_prior_agents_.clear();
    current_prior_parseable_.clear();
    current_prior_unusable_.clear();
    current_replanning_status_.clear();
    context_path_.clear();
    session_id_.clear();
    resolved_category_.clear();
    run_prompt_tokens_ = 0;
    run_completion_tokens_ = 0;
}

void ResearchSessionRunner::start(const LaunchRequest& request) {
    if (running_) {
        emit failed(QStringLiteral("busy"),
                    QStringLiteral("a research is already running in this runner"));
        return;
    }
    request_ = request;
    origin_ = request.origin;
    reset_state();
    running_ = true;
    cancelled_ = false;
    diagnostic_mode_ = request.diagnostic;

    if (request_.instrument.trimmed().isEmpty()) {
        fail_stage(QStringLiteral("request"), QStringLiteral("instrument is required"), false);
        return;
    }
    if (request_.frames.isEmpty()) {
        fail_stage(QStringLiteral("request"), QStringLiteral("no candle frames"), false);
        return;
    }
    if (request_.timeframes.isEmpty())
        request_.timeframes = request_.frames.keys();

    auto& llm = ai_chat::LlmService::instance();
    emit diagnostic(QStringLiteral("LLM provider configured"), llm.is_configured(),
                    QStringLiteral("%1 / %2").arg(llm.active_provider(), llm.active_model()));
    if (!llm.is_configured()) {
        fail_stage(QStringLiteral("llm"),
                   QStringLiteral("no LLM provider configured (Settings > LLM configuration)"),
                   false);
        return;
    }

    set_status(tr("Building the shared market context..."));
    const QByteArray data = QJsonDocument(request_.frames).toJson(QJsonDocument::Compact);
    call_python(QStringLiteral("market_context"), kResearchAnalyst,
                {"context", "--data", "-", "--instrument", request_.instrument,
                 "--category", request_.category},
                data,
                [this](const QJsonObject& context) {
                    const QJsonObject info = context.value("instrument").toObject();
                    emit diagnostic(QStringLiteral("Market context generated"), true,
                                    context.value("context_hash").toString().left(12));
                    emit diagnostic(QStringLiteral("Category resolved"), true,
                                    info.value("category").toString());
                    if (info.value("category_mismatch").toBool()) {
                        fail_stage(QStringLiteral("market_context"),
                                   tr("category mismatch: %1 looks like %2, not %3")
                                       .arg(info.value("symbol").toString(),
                                            info.value("inferred_category").toString(),
                                            info.value("requested_category").toString()),
                                   false);
                        return;
                    }
                    context_path_ = temp_json(context);
                    emit context_ready(context, context_path_);
                    const QString resolved_category = info.value("category").toString();
                    resolved_category_ = resolved_category;
                    call_python(
                        QStringLiteral("workspace_start"), kResearchAnalyst,
                        {"workspace", "--action", "start", "--instrument", request_.instrument,
                         "--category", resolved_category,
                         "--timeframes", request_.timeframes.join(QLatin1Char(',')),
                         "--as-of", context.value("as_of").toString(),
                         "--context-hash", context.value("context_hash").toString()},
                        {},
                        [this](const QJsonObject& session) {
                            session_id_ = session.value("id").toString();
                            emit diagnostic(QStringLiteral("Workspace session created"), true,
                                            short_id(session_id_));
                            QStringList plan_args{"research-plan", "--context",
                                                  QStringLiteral("@") + context_path_};
                            if (!request_.agents.isEmpty())
                                plan_args << "--agents" << request_.agents.join(QLatin1Char(','));
                            call_python(
                                QStringLiteral("research_plan"), kResearchAnalyst, plan_args, {},
                                [this](const QJsonObject& plan) {
                                    agent_prompts_ = plan.value("agents").toArray();
                                    const QJsonObject rounds =
                                        plan.value("team_config").toObject()
                                            .value("rounds").toObject();
                                    for (auto it = rounds.begin(); it != rounds.end(); ++it) {
                                        if (it.key() == QStringLiteral("analysis"))
                                            continue;
                                        for (const QJsonValue& value : it.value().toArray())
                                            prior_agents_.insert(value.toString());
                                    }
                                    bool complete = !agent_prompts_.isEmpty();
                                    QSet<QString> planned;
                                    for (const QJsonValue& value : agent_prompts_)
                                        planned.insert(value.toObject().value("agent").toString());
                                    for (const QString& agent : request_.agents)
                                        if (!planned.contains(agent))
                                            complete = false;
                                    emit diagnostic(QStringLiteral("Research plan ready"),
                                                    complete,
                                                    QString::number(agent_prompts_.size()));
                                    if (!complete) {
                                        fail_stage(QStringLiteral("research_plan"),
                                                   tr("incomplete research plan (%1 agents)")
                                                       .arg(agent_prompts_.size()),
                                                   true);
                                        return;
                                    }
                                    emit plan_ready(agent_prompts_);
                                    start_next_agent();
                                },
                                [this](const QString& error) {
                                    fail_stage(QStringLiteral("research_plan"), error, true);
                                });
                        },
                        [this](const QString& error) {
                            fail_stage(QStringLiteral("workspace_start"), error, false);
                        });
                },
                [this](const QString& error) {
                    fail_stage(QStringLiteral("market_context"), error, false);
                });
}

void ResearchSessionRunner::start_next_agent() {
    if (cancelled_) {
        cancel();
        return;
    }
    if (agent_index_ >= agent_prompts_.size()) {
        evaluate();
        return;
    }
    const QJsonObject entry = agent_prompts_.at(agent_index_).toObject();
    const QString agent = entry.value("agent").toString();
    // Applicability is decided BEFORE any model call: on a synthetic index,
    // macro and news cannot be directional inputs. They stay in the run with
    // an explicit NOT_APPLICABLE status instead of costing two LLM calls.
    if (resolved_category_ == QStringLiteral("synthetic") &&
        (agent == QStringLiteral("macro_analyst") || agent == QStringLiteral("news_analyst"))) {
        record_not_applicable(agent);
        return;
    }
    current_prior_agents_.clear();
    current_replanning_status_.clear();
    if (prior_agents_.contains(agent) && !agent_answers_.isEmpty()) {
        current_prior_agents_ = agent_answers_.keys();
        current_replanning_status_ = QStringLiteral("pending");
        current_prior_parseable_.clear();
        current_prior_unusable_.clear();
        QJsonObject prior;
        for (auto it = agent_answers_.begin(); it != agent_answers_.end(); ++it) {
            QJsonObject envelope = it.value().toObject();
            const QString text = envelope.value(QStringLiteral("response")).toString();
            const bool usable = envelope.value(QStringLiteral("error")).toString().isEmpty()
                                && has_json_object(text);
            envelope.insert(QStringLiteral("transport_status"),
                            usable ? QStringLiteral("usable")
                                   : (text.trimmed().isEmpty() ? QStringLiteral("empty")
                                                              : QStringLiteral("invalid_json")));
            if (usable)
                current_prior_parseable_.append(it.key());
            else
                current_prior_unusable_.append(it.key());
            prior.insert(it.key(), envelope);
        }
        const QString prior_path = temp_json(prior);
        set_status(tr("Preparing %1 with the other agents' reports...").arg(agent));
        call_python(QStringLiteral("research_plan_prior"), kResearchAnalyst,
                    {"research-plan", "--context", QStringLiteral("@") + context_path_,
                     "--agent", agent, "--prior", QStringLiteral("@") + prior_path},
                    {},
                    [this, agent, entry](const QJsonObject& plan) {
                        const QJsonArray agents = plan.value("agents").toArray();
                        if (agents.isEmpty()) {
                            current_replanning_status_ = QStringLiteral("empty_plan");
                            set_status(tr("%1: empty prior plan - static prompt used.").arg(agent));
                            dispatch_agent(agent, entry.value("messages").toArray());
                            return;
                        }
                        current_replanning_status_ = QStringLiteral("success");
                        dispatch_agent(agent,
                                       agents.at(0).toObject().value("messages").toArray());
                    },
                    [this, agent, entry](const QString& error) {
                        current_replanning_status_ = QStringLiteral("fallback");
                        set_status(tr("%1: prior reports unavailable (%2) - static prompt used.")
                                       .arg(agent, error.left(120)));
                        dispatch_agent(agent, entry.value("messages").toArray());
                    });
        return;
    }
    dispatch_agent(agent, entry.value("messages").toArray());
}

void ResearchSessionRunner::record_not_applicable(const QString& agent) {
    const bool macro = agent == QStringLiteral("macro_analyst");
    QJsonObject payload;
    payload.insert(QStringLiteral("agent"), agent);
    payload.insert(QStringLiteral("role"), macro ? QStringLiteral("Macro Analyst")
                                                : QStringLiteral("News Analyst"));
    payload.insert(QStringLiteral("findings"), QJsonArray());
    payload.insert(QStringLiteral("evidence"), QJsonArray());
    payload.insert(QStringLiteral("scenarios"),
                   QJsonObject{{QStringLiteral("bullish"), QJsonArray()},
                               {QStringLiteral("bearish"), QJsonArray()}});
    payload.insert(QStringLiteral("invalidations"), QJsonArray());
    payload.insert(QStringLiteral("confidence"), QStringLiteral("low"));
    payload.insert(QStringLiteral("insufficient_evidence"), true);
    payload.insert(QStringLiteral("host_generated"), true);
    payload.insert(QStringLiteral("note"), macro
                 ? QStringLiteral("NOT_APPLICABLE: synthetic index - macro is not a directional factor")
                 : QStringLiteral("NOT_APPLICABLE: synthetic index - news is informational only"));

    QJsonObject envelope;
    envelope.insert(QStringLiteral("response"),
                    QString::fromUtf8(QJsonDocument(payload).toJson(QJsonDocument::Compact)));
    envelope.insert(QStringLiteral("provider"), QString());
    envelope.insert(QStringLiteral("model"), QString());
    envelope.insert(QStringLiteral("attempts"), 0);
    envelope.insert(QStringLiteral("retry_count"), 0);
    envelope.insert(QStringLiteral("response_empty"), false);
    envelope.insert(QStringLiteral("error"), QString());
    envelope.insert(QStringLiteral("skipped"), QStringLiteral("not_applicable"));
    envelope.insert(QStringLiteral("reason"),
                    QStringLiteral("synthetic instrument: macro/news is not a directional input"));
    agent_answers_.insert(agent, envelope);
    emit agent_skipped(agent, agent_index_, QStringLiteral("not_applicable"));
    ++agent_index_;
    start_next_agent();
}

void ResearchSessionRunner::dispatch_agent(const QString& agent, const QJsonArray& messages) {
    current_agent_ = agent;
    if (diagnostic_mode_ && agent_index_ == 0 && agent_retries_ == 0)
        emit diagnostic(QStringLiteral("First agent request dispatched"), true, current_agent_);

    std::vector<ai_chat::ConversationMessage> history;
    QString user_message;
    for (const QJsonValue& value : messages) {
        const QJsonObject message = value.toObject();
        if (message.value("role").toString() == QStringLiteral("system"))
            history.push_back({QStringLiteral("system"), message.value("content").toString()});
        else
            user_message += message.value("content").toString();
    }
    if (user_message.isEmpty())
        user_message = QStringLiteral("Continue.");

    reply_buffer_.clear();
    agent_started_at_ = QDateTime::currentDateTimeUtc().toString(Qt::ISODate);
    llm_provider_ = ai_chat::LlmService::instance().active_provider();
    llm_model_ = ai_chat::LlmService::instance().active_model();
    pending_session_ = QStringLiteral("research-%1").arg(
        QUuid::createUuid().toString(QUuid::WithoutBraces));
    emit agent_started(agent, agent_index_, static_cast<int>(agent_prompts_.size()));
    set_status(tr("Agent %1/%2: %3")
                   .arg(agent_index_ + 1)
                   .arg(static_cast<int>(agent_prompts_.size()))
                   .arg(current_agent_));

    ai_chat::LlmService::instance().chat_streaming(
        user_message, history,
        [this](const QString& chunk, bool) {
            // on_chunk runs on a background thread: marshal to the runner thread.
            QMetaObject::invokeMethod(this, [this, chunk] { reply_buffer_ += chunk; },
                                      Qt::QueuedConnection);
        },
        ai_chat::LlmService::ToolPolicy::None, pending_session_, output_budget_for(agent));
}

void ResearchSessionRunner::on_llm_finished(const ai_chat::LlmResponse& response) {
    if (pending_session_.isEmpty() || response.origin_session_id != pending_session_)
        return;
    pending_session_.clear();

    if (diagnostic_mode_) {
        emit diagnostic(QStringLiteral("First LLM response received"), response.success,
                        response.success ? tr("%1 chars").arg(response.content.size())
                                         : response.error.left(120));
        diagnostic_mode_ = false;
        if (!session_id_.isEmpty()) {
            call_python(QStringLiteral("workspace_cancel"), kResearchAnalyst,
                        {"workspace", "--action", "cancel", "--session", session_id_},
                        {},
                        [this](const QJsonObject&) {
                            emit cancelled();
                            finish_run();
                        },
                        [this](const QString&) {
                            emit cancelled();
                            finish_run();
                        });
        } else {
            emit cancelled();
            finish_run();
        }
        return;
    }

    if (response.cancelled) {
        if (!cancelled_)
            cancel();
        return;
    }

    // The final content is authoritative; the streamed buffer is only a
    // fallback because chunks are delivered asynchronously.
    const QString final_text = response.content.trimmed().isEmpty() ? reply_buffer_
                                                                     : response.content;
    const bool structural_failure = response.success && !has_json_object(final_text);

    // Two independent budgets: a request failure and a non-JSON answer are
    // different problems. No retry during a repair pass.
    if (!response.success && agent_retries_ < kAgentRetries && !cancelled_ &&
        repairing_agent_.isEmpty()) {
        ++agent_retries_;
        set_status(tr("Agent %1 failed (%2) - retry %3/%4")
                       .arg(current_agent_, response.error.left(80))
                       .arg(agent_retries_).arg(kAgentRetries));
        QTimer::singleShot(1500 * agent_retries_, this, [this] {
            if (!cancelled_)
                start_next_agent();
        });
        return;
    }
    if (structural_failure && agent_parse_retries_ < kParseRetries && !cancelled_ &&
        repairing_agent_.isEmpty()) {
        ++agent_parse_retries_;
        set_status(tr("Agent %1 returned no JSON object - retry %2/%3")
                       .arg(current_agent_).arg(agent_parse_retries_).arg(kParseRetries));
        QTimer::singleShot(1500 * agent_parse_retries_, this, [this] {
            if (!cancelled_)
                start_next_agent();
        });
        return;
    }
    const bool repairing = !repairing_agent_.isEmpty();
    const int retries_used = agent_retries_ + agent_parse_retries_;
    agent_retries_ = 0;
    agent_parse_retries_ = 0;

    QJsonObject envelope;
    envelope.insert(QStringLiteral("response"), response.success ? final_text : QString());
    envelope.insert(QStringLiteral("provider"),
                    response.provider.isEmpty() ? llm_provider_ : response.provider);
    envelope.insert(QStringLiteral("model"),
                    response.model.isEmpty() ? llm_model_ : response.model);
    envelope.insert(QStringLiteral("started_at"), agent_started_at_);
    envelope.insert(QStringLiteral("completed_at"),
                    QDateTime::currentDateTimeUtc().toString(Qt::ISODate));
    envelope.insert(QStringLiteral("attempts"), retries_used + 1 + (repairing ? 1 : 0));
    envelope.insert(QStringLiteral("retry_count"), retries_used);
    envelope.insert(QStringLiteral("prompt_tokens"), response.prompt_tokens);
    envelope.insert(QStringLiteral("completion_tokens"), response.completion_tokens);
    envelope.insert(QStringLiteral("total_tokens"), response.total_tokens);
    envelope.insert(QStringLiteral("content_chars"), response.content.size());
    envelope.insert(QStringLiteral("buffer_chars"), reply_buffer_.size());
    envelope.insert(QStringLiteral("response_empty"), final_text.trimmed().isEmpty());
    envelope.insert(QStringLiteral("repair"), repairing);
    envelope.insert(QStringLiteral("requested_max_output_tokens"),
                    response.requested_max_output_tokens);
    envelope.insert(QStringLiteral("reasoning_tokens"), response.reasoning_tokens);
    envelope.insert(QStringLiteral("visible_output_tokens"), response.visible_output_tokens);
    envelope.insert(QStringLiteral("finish_reason"), response.finish_reason);
    envelope.insert(QStringLiteral("request_id"), response.request_id);
    envelope.insert(QStringLiteral("error"), response.success ? QString() : response.error);
    if (!current_prior_agents_.isEmpty()) {
        envelope.insert(QStringLiteral("prior_agents_received"),
                        QJsonArray::fromStringList(current_prior_agents_));
        envelope.insert(QStringLiteral("prior_reports_count"), current_prior_agents_.size());
        envelope.insert(QStringLiteral("prior_parseable_agents"),
                        QJsonArray::fromStringList(current_prior_parseable_));
        envelope.insert(QStringLiteral("prior_unusable_agents"),
                        QJsonArray::fromStringList(current_prior_unusable_));
        envelope.insert(QStringLiteral("replanning_status"), current_replanning_status_);
    }
    agent_answers_.insert(current_agent_, QJsonValue(envelope));
    run_prompt_tokens_ += response.prompt_tokens;
    run_completion_tokens_ += response.completion_tokens;
    emit usage_reported(run_prompt_tokens_, run_completion_tokens_);
    emit agent_finished(current_agent_, agent_index_, response.success, final_text.size(),
                        retries_used + 1 + (repairing ? 1 : 0));

    if (repairing) {
        repairing_agent_.clear();
        run_next_repair();
        return;
    }
    ++agent_index_;
    start_next_agent();
}

void ResearchSessionRunner::evaluate() {
    set_status(tr("Evaluating the team reports..."));
    const QString reports_path = temp_json(agent_answers_);
    call_python(QStringLiteral("research_evaluate"), kResearchAnalyst,
                {"research-evaluate", "--context", QStringLiteral("@") + context_path_,
                 "--reports", QStringLiteral("@") + reports_path},
                {},
                [this](const QJsonObject& result) {
                    emit decision_ready(result);
                    if (begin_repairs(result))
                        return;
                    save_evaluation(result);
                },
                [this](const QString& error) {
                    fail_stage(QStringLiteral("research_evaluate"), error, true);
                });
}

void ResearchSessionRunner::save_evaluation(const QJsonObject& result) {
    const QString result_path = temp_json(result);
    call_python(QStringLiteral("workspace_save"), kResearchAnalyst,
                {"workspace", "--action", "save", "--session", session_id_,
                 "--result", QStringLiteral("@") + result_path},
                {},
                [this](const QJsonObject& payload) {
                    // `saved` would shadow the signal of the same name.
                    emit saved(session_id_, payload.value("status").toString());
                    finish_run();
                },
                [this](const QString& error) {
                    fail_stage(QStringLiteral("workspace_save"), error, false);
                });
}

bool ResearchSessionRunner::begin_repairs(const QJsonObject& result) {
    const QJsonObject reports = result.value(QStringLiteral("reports")).toObject();
    repair_queue_.clear();
    repair_instructions_.clear();
    for (auto it = reports.begin(); it != reports.end(); ++it) {
        if (repair_attempted_.contains(it.key()))
            continue;
        const QJsonObject diagnostic = it.value().toObject();
        if (diagnostic.value(QStringLiteral("status")).toString()
            != QStringLiteral("validation_failed"))
            continue;
        QString errors;
        for (const QJsonValue& value : diagnostic.value(QStringLiteral("errors")).toArray())
            errors += value.toString() + QStringLiteral(" ");
        if (errors.contains(QStringLiteral("quoted a statistic"))) {
            repair_queue_ << it.key();
            repair_instructions_.insert(
                it.key(),
                tr("Your previous answer quoted a statistic unavailable in history_stats. "
                   "Remove that statistic and return only conclusions supported by the "
                   "supplied data. Set insufficient_evidence=true."));
        }
    }
    if (repair_queue_.isEmpty())
        return false;
    for (const QString& agent : repair_queue_)
        repair_attempted_.insert(agent);
    run_next_repair();
    return true;
}

void ResearchSessionRunner::run_next_repair() {
    if (repair_queue_.isEmpty()) {
        repairing_agent_.clear();
        evaluate();
        return;
    }
    const QString agent = repair_queue_.takeFirst();
    int index = -1;
    QJsonArray messages;
    for (int i = 0; i < agent_prompts_.size(); ++i) {
        const QJsonObject candidate = agent_prompts_.at(i).toObject();
        if (candidate.value(QStringLiteral("agent")).toString() == agent) {
            index = i;
            messages = candidate.value(QStringLiteral("messages")).toArray();
            break;
        }
    }
    if (index < 0) {
        run_next_repair();
        return;
    }
    QJsonObject instruction;
    instruction.insert(QStringLiteral("role"), QStringLiteral("user"));
    instruction.insert(QStringLiteral("content"), repair_instructions_.value(agent));
    messages.append(instruction);
    agent_index_ = index;
    repairing_agent_ = agent;
    set_status(tr("Repairing %1 after a validation failure...").arg(agent));
    dispatch_agent(agent, messages);
}

void ResearchSessionRunner::fail_stage(const QString& stage, const QString& error,
                                       bool mark_failed) {
    set_status(tr("Python error at stage: %1 - %2").arg(stage, error.left(300)));
    pending_session_.clear();
    cancelled_ = true;
    emit failed(stage, error);
    if (mark_failed && !session_id_.isEmpty()) {
        const QString id = session_id_;
        session_id_.clear();
        QJsonObject partial;
        partial.insert(QStringLiteral("stage"), stage);
        partial.insert(QStringLiteral("error"), error);
        partial.insert(QStringLiteral("agent"), current_agent_);
        partial.insert(QStringLiteral("agent_index"), agent_index_);
        partial.insert(QStringLiteral("answers"), agent_answers_);
        const QString path = temp_json(partial);
        // Best effort: never recurse into another failure handler.
        call_python(QStringLiteral("workspace_save_failed"), kResearchAnalyst,
                    {"workspace", "--action", "save", "--session", id, "--status", "failed",
                     "--result", QStringLiteral("@") + path},
                    {},
                    [this](const QJsonObject&) { finish_run(); },
                    [this](const QString&) { finish_run(); });
    } else {
        finish_run();
    }
}

void ResearchSessionRunner::cancel() {
    if (!running_ || cancelled_)
        return;
    cancelled_ = true;
    if (!pending_session_.isEmpty()) {
        ai_chat::LlmService::instance().cancel_active_request(pending_session_);
        pending_session_.clear();
    }
    if (!session_id_.isEmpty()) {
        call_python(QStringLiteral("workspace_cancel"), kResearchAnalyst,
                    {"workspace", "--action", "cancel", "--session", session_id_},
                    {},
                    [this](const QJsonObject&) {
                        emit cancelled();
                        finish_run();
                    },
                    [this](const QString&) {
                        emit cancelled();
                        finish_run();
                    });
    } else {
        emit cancelled();
        finish_run();
    }
}

void ResearchSessionRunner::call_python(
    const QString& stage, const QString& script, const QStringList& args,
    const QByteArray& stdin_data, std::function<void(const QJsonObject&)> on_json,
    std::function<void(const QString&)> on_error) {
    QPointer<ResearchSessionRunner> self(this);
    python::PythonRunner::instance().run(
        script, args,
        [self, stage, on_json, on_error](python::PythonResult result) {
            if (!self)
                return;
            if (!result.success) {
                const QString error = result.error.isEmpty() ? result.output.left(400)
                                                            : result.error;
                if (on_error)
                    on_error(error);
                else
                    emit self->failed(stage, error);
                return;
            }
            const QJsonDocument doc =
                QJsonDocument::fromJson(python::extract_json(result.output).toUtf8());
            if (!doc.isObject()) {
                const QString error = QStringLiteral("invalid JSON: ") + result.output.left(200);
                if (on_error)
                    on_error(error);
                else
                    emit self->failed(stage, error);
                return;
            }
            const QJsonObject object = doc.object();
            // A null/empty "error" is not a failure: session payloads carry a
            // nullable error field that is null on success.
            const QJsonValue error_value = object.value(QStringLiteral("error"));
            if (error_value.isString() && !error_value.toString().isEmpty()) {
                const QString error = error_value.toString();
                if (on_error)
                    on_error(error);
                else
                    emit self->failed(stage, error);
                return;
            }
            // A callback that lands after cancel/failure must not resume the
            // workflow on a finished run.
            if (!self->running_)
                return;
            if (on_json)
                on_json(object);
        },
        {}, stdin_data);
}

QString ResearchSessionRunner::temp_json(const QJsonObject& obj) const {
    const QString path = AppPaths::temp_file(
        QStringLiteral("research_%1.json")
            .arg(QUuid::createUuid().toString(QUuid::WithoutBraces)));
    QFile file(path);
    if (file.open(QIODevice::WriteOnly))
        file.write(QJsonDocument(obj).toJson(QJsonDocument::Compact));
    return path;
}

void ResearchSessionRunner::finish_run() {
    if (!running_)
        return;
    running_ = false;
    emit run_finished();
}

} // namespace fincept::services
