#include "screens/ai_research/AiResearchScreen.h"

#include "datahub/DataHub.h"
#include "python/PythonRunner.h"
#include "services/agents/ResearchSessionRunner.h"
#include "services/llm/LlmService.h"

#include <QAbstractItemView>
#include <QComboBox>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QJsonArray>
#include <QJsonDocument>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QPointer>
#include <QPushButton>
#include <QSignalBlocker>
#include <QSplitter>
#include <QTabWidget>
#include <QTableWidget>
#include <QTableWidgetItem>
#include <QTextBrowser>
#include <QTimer>
#include <QVBoxLayout>

#include <algorithm>
#include <functional>

namespace fincept::screens {

namespace {

constexpr const char* kResearchAnalyst = "custom/analyst.py";
const QStringList kTimeframes{QStringLiteral("H4"), QStringLiteral("H1"),
                              QStringLiteral("M15"), QStringLiteral("M5"),
                              QStringLiteral("M1")};

} // namespace

AiResearchScreen::AiResearchScreen(QWidget* parent) : QWidget(parent) {
    build_ui();
    wire_runner();
    subscribe_topics();

    timer_ = new QTimer(this);
    timer_->setInterval(2000);
    connect(timer_, &QTimer::timeout, this, &AiResearchScreen::refresh_market);
    timer_->start();

    refresh_catalog(false);
    load_history();
}

void AiResearchScreen::wire_runner() {
    runner_ = new services::ResearchSessionRunner(this);
    connect(runner_, &services::ResearchSessionRunner::status_changed, this,
            [this](const QString& text) { set_status(text); });
    connect(runner_, &services::ResearchSessionRunner::context_ready, this,
            [this](const QJsonObject& context, const QString&) {
                context_view_->setPlainText(QString::fromUtf8(
                    QJsonDocument(context).toJson(QJsonDocument::Indented)));
            });
    connect(runner_, &services::ResearchSessionRunner::plan_ready, this,
            [this](const QJsonArray& agents) {
                agent_table_->setRowCount(static_cast<int>(agents.size()));
                for (int i = 0; i < agents.size(); ++i) {
                    const QJsonObject entry = agents.at(i).toObject();
                    agent_table_->setItem(i, 0, new QTableWidgetItem(
                        entry.value("agent").toString()));
                    agent_table_->setItem(i, 1, new QTableWidgetItem(tr("pending")));
                    agent_table_->setItem(i, 2, new QTableWidgetItem(QStringLiteral("0")));
                    agent_table_->setItem(i, 3, new QTableWidgetItem(QStringLiteral("0")));
                }
            });
    connect(runner_, &services::ResearchSessionRunner::agent_started, this,
            [this](const QString& agent, int index, int total) {
                if (agent_table_->item(index, 1))
                    agent_table_->item(index, 1)->setText(tr("running"));
                set_status(tr("Agent %1/%2: %3").arg(index + 1).arg(total).arg(agent));
            });
    connect(runner_, &services::ResearchSessionRunner::agent_finished, this,
            [this](const QString&, int index, bool success, int chars, int attempts) {
                if (agent_table_->item(index, 1))
                    agent_table_->item(index, 1)->setText(
                        success ? tr("done") : tr("error"));
                if (agent_table_->item(index, 2))
                    agent_table_->item(index, 2)->setText(QString::number(chars));
                if (agent_table_->item(index, 3))
                    agent_table_->item(index, 3)->setText(QString::number(attempts));
            });
    connect(runner_, &services::ResearchSessionRunner::agent_skipped, this,
            [this](const QString&, int index, const QString& reason) {
                if (agent_table_->item(index, 1))
                    agent_table_->item(index, 1)->setText(
                        reason == QStringLiteral("not_applicable") ? tr("NOT_APPLICABLE")
                                                                   : reason);
            });
    connect(runner_, &services::ResearchSessionRunner::decision_ready, this,
            [this](const QJsonObject& result) {
                decision_view_->setPlainText(QString::fromUtf8(
                    QJsonDocument(result.value("decision").toObject())
                        .toJson(QJsonDocument::Indented)));
            });
    connect(runner_, &services::ResearchSessionRunner::saved, this,
            [this](const QString&, const QString& status) {
                set_status(tr("Research saved (%1).").arg(status));
                load_history();
            });
    connect(runner_, &services::ResearchSessionRunner::failed, this,
            [this](const QString& stage, const QString& error) {
                set_status(tr("Research failed at stage: %1 - %2")
                               .arg(stage, error.left(300)));
            });
    connect(runner_, &services::ResearchSessionRunner::cancelled, this, [this] {
        set_status(tr("Research cancelled."));
        load_history();
    });
    connect(runner_, &services::ResearchSessionRunner::diagnostic, this,
            &AiResearchScreen::diagnostic);
    connect(runner_, &services::ResearchSessionRunner::run_finished, this, [this] {
        run_->setEnabled(true);
        cancel_->setEnabled(false);
    });
}

void AiResearchScreen::build_ui() {
    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(8, 8, 8, 8);

    auto* bar = new QHBoxLayout;
    bar->addWidget(new QLabel(tr("Instrument"), this));
    instrument_ = new QComboBox(this);
    instrument_->setMinimumWidth(240);
    bar->addWidget(instrument_);
    bar->addWidget(new QLabel(tr("Category"), this));
    category_ = new QComboBox(this);
    category_->addItems({"auto", "synthetic", "fx", "index", "commodity", "crypto"});
    bar->addWidget(category_);
    run_ = new QPushButton(tr("Run research"), this);
    cancel_ = new QPushButton(tr("Cancel"), this);
    cancel_->setEnabled(false);
    bar->addWidget(run_);
    bar->addWidget(cancel_);
    status_ = new QLabel(tr("Idle."), this);
    status_->setWordWrap(true);
    bar->addWidget(status_, 1);
    root->addLayout(bar);

    auto* bar2 = new QHBoxLayout;
    symbol_search_ = new QLineEdit(this);
    symbol_search_->setPlaceholderText(tr("Search an instrument by name or description..."));
    bar2->addWidget(symbol_search_, 1);
    symbol_filter_ = new QComboBox(this);
    symbol_filter_->addItems({"All", "Visible", "Synthetic", "Forex", "Index", "Commodity", "Crypto"});
    bar2->addWidget(symbol_filter_);
    auto* refresh_symbols = new QPushButton(tr("Refresh symbols"), this);
    auto* diagnostics_button = new QPushButton(tr("Diagnostic"), this);
    llm_label_ = new QLabel(tr("LLM: not configured"), this);
    bar2->addWidget(refresh_symbols);
    bar2->addWidget(diagnostics_button);
    bar2->addWidget(llm_label_);
    root->addLayout(bar2);

    auto* split = new QSplitter(Qt::Horizontal, this);
    auto* left = new QWidget(split);
    auto* left_layout = new QVBoxLayout(left);
    left_layout->setContentsMargins(0, 0, 0, 0);
    left_layout->addWidget(new QLabel(tr("Research history"), left));
    history_ = new QListWidget(left);
    left_layout->addWidget(history_, 1);
    split->addWidget(left);

    auto* right = new QWidget(split);
    auto* right_layout = new QVBoxLayout(right);
    right_layout->setContentsMargins(0, 0, 0, 0);
    auto* tabs = new QTabWidget(right);

    agent_table_ = new QTableWidget(right);
    agent_table_->setColumnCount(4);
    agent_table_->setHorizontalHeaderLabels({tr("Agent"), tr("Status"), tr("Chars"), tr("Attempts")});
    agent_table_->horizontalHeader()->setStretchLastSection(true);
    agent_table_->setEditTriggers(QAbstractItemView::NoEditTriggers);
    tabs->addTab(agent_table_, tr("Agents"));

    decision_view_ = new QTextBrowser(right);
    tabs->addTab(decision_view_, tr("Decision"));
    context_view_ = new QTextBrowser(right);
    tabs->addTab(context_view_, tr("Context"));
    diagnostics_view_ = new QTextBrowser(right);
    tabs->addTab(diagnostics_view_, tr("Diagnostics"));

    right_layout->addWidget(tabs, 1);
    split->addWidget(right);
    split->setStretchFactor(0, 0);
    split->setStretchFactor(1, 1);
    root->addWidget(split, 1);

    connect(run_, &QPushButton::clicked, this, &AiResearchScreen::start_research);
    connect(cancel_, &QPushButton::clicked, this, &AiResearchScreen::cancel_research);
    connect(diagnostics_button, &QPushButton::clicked, this, &AiResearchScreen::run_diagnostics);
    connect(refresh_symbols, &QPushButton::clicked, this, [this] { refresh_catalog(true); });
    connect(history_, &QListWidget::itemClicked, this, &AiResearchScreen::open_session);
    connect(symbol_search_, &QLineEdit::textChanged, this, [this](const QString&) { apply_catalog(); });
    connect(symbol_filter_, qOverload<int>(&QComboBox::currentIndexChanged), this,
            [this](int) { apply_catalog(); });
    connect(instrument_, &QComboBox::currentTextChanged, this, [this](const QString&) {
        // A category chosen for another instrument must not survive.
        category_->setCurrentIndex(0);
        const QVariantMap row = instrument_->currentData().toMap();
        if (!row.isEmpty())
            set_status(tr("%1 - %2 - %3")
                           .arg(instrument_->currentText(),
                                row.value("category").toString(),
                                row.value("path").toString()));
        request_data();
    });
}

void AiResearchScreen::subscribe_topics() {
    auto& hub = datahub::DataHub::instance();
    hub.subscribe_pattern(this, "smc:candle:*", [this](const QString&, const QVariant&) { refresh_market(); });
    hub.subscribe_pattern(this, "mt5:symbols*", [this](const QString&, const QVariant& value) {
        const QVariantMap payload = value.toMap();
        catalog_.clear();
        for (const QVariant& row : payload.value("symbols").toList())
            catalog_.append(row.toMap());
        apply_catalog();
    });
    hub.subscribe_pattern_errors(this, "mt5:symbols*", [this](const QString&, const QString& error) {
        set_status(tr("MT5 symbol catalog error: %1").arg(error));
    });
}

void AiResearchScreen::request_data() {
    if (instrument_->currentText().isEmpty())
        return;
    QStringList topics;
    for (const QString& tf : kTimeframes)
        topics << QStringLiteral("smc:candle:%1:%2").arg(instrument_->currentText(), tf);
    datahub::DataHub::instance().request(topics, /*force=*/true);
}

void AiResearchScreen::refresh_market() {
    auto& hub = datahub::DataHub::instance();
    QStringList parts;
    int total = 0;
    for (const QString& tf : kTimeframes) {
        const QVariantList raw =
            hub.peek_raw(QStringLiteral("smc:candle:%1:%2").arg(instrument_->currentText(), tf)).toList();
        QVector<QVariantMap> rows;
        rows.reserve(raw.size());
        for (const QVariant& value : raw) {
            const QVariantMap row = value.toMap();
            if (!row.value("timestamp").toString().isEmpty())
                rows.append(row);
        }
        std::sort(rows.begin(), rows.end(), [](const QVariantMap& a, const QVariantMap& b) {
            return a.value("timestamp").toString() < b.value("timestamp").toString();
        });
        candles_[tf] = rows;
        total += rows.size();
        parts << QStringLiteral("%1:%2").arg(tf).arg(rows.size());
    }
    if (total > 0 && (!runner_ || !runner_->running()))
        set_status(tr("Candles loaded - %1").arg(parts.join(QStringLiteral(" "))));
}

void AiResearchScreen::refresh_catalog(bool manual) {
    set_status(tr("Loading MT5 instruments..."));
    datahub::DataHub::instance().request(
        manual ? QStringLiteral("mt5:symbols:manual") : QStringLiteral("mt5:symbols"), true);
}

void AiResearchScreen::apply_catalog() {
    const QString search = symbol_search_->text().trimmed().toLower();
    const QString filter = symbol_filter_->currentText();
    const QString previous = instrument_->currentText();
    {
        const QSignalBlocker blocker(instrument_);
        instrument_->clear();
        for (const QVariantMap& row : catalog_) {
            const QString name = row.value("name").toString();
            const QString description = row.value("description").toString();
            const QString category = row.value("category").toString();
            if (!search.isEmpty() && !name.toLower().contains(search) &&
                !description.toLower().contains(search))
                continue;
            if (filter == QStringLiteral("Visible") && !row.value("visible").toBool())
                continue;
            if (filter == QStringLiteral("Synthetic") && category != QStringLiteral("synthetic"))
                continue;
            if (filter == QStringLiteral("Forex") && category != QStringLiteral("fx"))
                continue;
            if (filter == QStringLiteral("Index") && category != QStringLiteral("index"))
                continue;
            if (filter == QStringLiteral("Commodity") && category != QStringLiteral("commodity"))
                continue;
            if (filter == QStringLiteral("Crypto") && category != QStringLiteral("crypto"))
                continue;
            instrument_->addItem(name, row);
        }
        const int index = instrument_->findText(previous);
        if (index >= 0)
            instrument_->setCurrentIndex(index);
    }
    if (!catalog_.isEmpty())
        set_status(tr("%1 instruments shown (%2 in the MT5 catalog)")
                       .arg(instrument_->count()).arg(catalog_.size()));
    // Only a real selection change triggers a data request - not every
    // keystroke in the search box.
    const QString selected = instrument_->currentText();
    if (!selected.isEmpty() && selected != previous) {
        category_->setCurrentIndex(0);
        request_data();
    } else if (!selected.isEmpty() && previous.isEmpty()) {
        request_data();
    }
}

QJsonObject AiResearchScreen::frames_payload() const {
    QJsonObject frames;
    for (const QString& tf : kTimeframes) {
        QJsonArray rows;
        for (const QVariantMap& candle : candles_.value(tf))
            rows.append(QJsonObject::fromVariantMap(candle));
        frames[tf] = rows;
    }
    return frames;
}

void AiResearchScreen::launch(bool diagnostic_mode) {
    diagnostic_mode_ = diagnostic_mode;
    if (diagnostic_mode_) {
        diagnostic_lines_.clear();
        diagnostics_view_->clear();
    }
    if (instrument_->currentText().isEmpty()) {
        set_status(tr("Select an MT5 instrument first."));
        return;
    }
    if (catalog_.isEmpty()) {
        diagnostic(QStringLiteral("MT5 symbol catalog"), false, tr("empty"));
        set_status(tr("MT5 symbol catalog is not available yet."));
        return;
    }
    diagnostic(QStringLiteral("MT5 symbol catalog"), true,
               QStringLiteral("%1 symbols").arg(catalog_.size()));

    QStringList missing;
    for (const QString& tf : kTimeframes)
        if (candles_.value(tf).isEmpty())
            missing << tf;
    diagnostic(QStringLiteral("Five timeframes available"), missing.isEmpty(),
               missing.isEmpty() ? QString() : tr("missing %1").arg(missing.join(QStringLiteral(","))));
    if (!missing.isEmpty()) {
        set_status(tr("Waiting for MT5 candles: %1").arg(missing.join(QStringLiteral(","))));
        request_data();
        return;
    }
    diagnostic(QStringLiteral("Selected symbol"), true, instrument_->currentText());

    auto& llm = ai_chat::LlmService::instance();
    llm_label_->setText(llm.is_configured()
                            ? tr("LLM: %1 / %2").arg(llm.active_provider(), llm.active_model())
                            : tr("LLM: not configured"));
    if (!llm.is_configured()) {
        set_status(tr("No LLM provider configured (Settings > LLM configuration)."));
        return;
    }

    run_->setEnabled(false);
    cancel_->setEnabled(true);
    services::ResearchSessionRunner::LaunchRequest request;
    request.instrument = instrument_->currentText();
    request.category = category_->currentText();
    request.timeframes = kTimeframes;
    request.frames = frames_payload();
    request.origin = QStringLiteral("manual");
    request.diagnostic = diagnostic_mode;
    runner_->start(request);
}

void AiResearchScreen::cancel_research() {
    if (runner_)
        runner_->cancel();
}

void AiResearchScreen::load_history() {
    call_python(QStringLiteral("workspace_list"), kResearchAnalyst,
                {"workspace", "--action", "list", "--limit", "30"}, {},
                [this](const QJsonObject& out) {
                    history_->clear();
                    for (const QJsonValue& value : out.value("sessions").toArray()) {
                        const QJsonObject session = value.toObject();
                        auto* item = new QListWidgetItem(
                            QStringLiteral("%1  %2  %3")
                                .arg(session.value("instrument").toString(),
                                     session.value("status").toString(),
                                     session.value("created_at").toString()));
                        item->setData(Qt::UserRole, session.value("id").toString());
                        history_->addItem(item);
                    }
                },
                nullptr);
}

bool AiResearchScreen::open_section(const QString& section, const QString& focus) {
    if (section == QStringLiteral("session")) {
        open_session_id(focus);
        return true;
    }
    if (section == QStringLiteral("history")) {
        history_->setFocus();
        return true;
    }
    return false;
}

void AiResearchScreen::open_session(QListWidgetItem* item) {
    open_session_id(item->data(Qt::UserRole).toString());
}

void AiResearchScreen::open_session_id(const QString& id) {
    call_python(QStringLiteral("workspace_get"), kResearchAnalyst,
                {"workspace", "--action", "get", "--session", id}, {},
                [this](const QJsonObject& session) {
                    const QJsonValue result = session.value("result");
                    if (result.isObject())
                        decision_view_->setPlainText(QString::fromUtf8(
                            QJsonDocument(result.toObject()).toJson(QJsonDocument::Indented)));
                    else
                        decision_view_->setPlainText(tr("Session %1: no result yet.")
                                                         .arg(session.value("status").toString()));
                },
                nullptr);
}

void AiResearchScreen::diagnostic(const QString& name, bool ok, const QString& detail) {
    if (!diagnostic_mode_)
        return;
    diagnostic_lines_ << QStringLiteral("%1 %2%3")
                             .arg(ok ? QStringLiteral("PASS") : QStringLiteral("FAIL"), name,
                                  detail.isEmpty() ? QString() : QStringLiteral(" - ") + detail);
    diagnostics_view_->setPlainText(diagnostic_lines_.join(QLatin1Char('\n')));
}

void AiResearchScreen::call_python(const QString& stage, const QString& script,
                                   const QStringList& args, const QByteArray& stdin_data,
                                   std::function<void(const QJsonObject&)> on_json,
                                   std::function<void(const QString&)> on_error) {
    QPointer<AiResearchScreen> self(this);
    python::PythonRunner::instance().run(
        script, args,
        [self, stage, on_json, on_error](python::PythonResult result) {
            if (!self)
                return;
            if (!result.success) {
                const QString error = result.error.isEmpty() ? result.output.left(400) : result.error;
                self->set_status(tr("Python error at stage: %1 - %2").arg(stage, error.left(300)));
                if (on_error)
                    on_error(error);
                return;
            }
            const QJsonDocument doc =
                QJsonDocument::fromJson(python::extract_json(result.output).toUtf8());
            if (!doc.isObject()) {
                const QString error = QStringLiteral("invalid JSON: ") + result.output.left(200);
                self->set_status(tr("Python error at stage: %1 - %2").arg(stage, error));
                if (on_error)
                    on_error(error);
                return;
            }
            const QJsonObject object = doc.object();
            // A null/empty "error" is not a failure: session payloads carry a
            // nullable error field that is null on success.
            const QJsonValue error_value = object.value(QStringLiteral("error"));
            if (error_value.isString() && !error_value.toString().isEmpty()) {
                const QString error = error_value.toString();
                self->set_status(tr("Python error at stage: %1 - %2").arg(stage, error));
                if (on_error)
                    on_error(error);
                return;
            }
            if (on_json)
                on_json(object);
        },
        {}, stdin_data);
}

void AiResearchScreen::set_status(const QString& text) {
    if (status_)
        status_->setText(text);
}

} // namespace fincept::screens
