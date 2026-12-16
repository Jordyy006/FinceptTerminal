#include "screens/smc/SmcLabScreen.h"

#include "core/config/AppPaths.h"
#include "datahub/DataHub.h"
#include "monitor/MonitorCoordinator.h"
#include "python/PythonRunner.h"

#include <QAbstractItemView>
#include <QCheckBox>
#include <QComboBox>
#include <QDateTime>
#include <QDoubleSpinBox>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QPointer>
#include <QPushButton>
#include <QSignalBlocker>
#include <QSlider>
#include <QTabWidget>
#include <QTableWidget>
#include <QTableWidgetItem>
#include <QTimer>
#include <QVBoxLayout>
#include <QVariantList>
#include <QVariantMap>

#include <QPair>

#include <algorithm>

namespace fincept::screens {

namespace {

constexpr const char* kAnalyst = "custom/analyst.py";
constexpr const char* kMt5Provider = "custom/data_providers/mt5/mt5_provider.py";
constexpr const char* kMt5Scanner = "custom/data_providers/mt5/mt5_scanner.py";

QString num(double v) {
    return QString::number(v, 'f', 5);
}

QString age_text(int seconds) {
    if (seconds < 0)
        return QStringLiteral("-");
    if (seconds < 60)
        return QStringLiteral("%1s").arg(seconds);
    if (seconds < 3600)
        return QStringLiteral("%1m").arg(seconds / 60);
    if (seconds < 86400)
        return QStringLiteral("%1h").arg(seconds / 3600);
    return QStringLiteral("%1d").arg(seconds / 86400);
}

ui::ChartColorRole direction_role(bool bullish) {
    return bullish ? ui::ChartColorRole::Positive : ui::ChartColorRole::Negative;
}

QStringList string_list(const QVariant& value) {
    QStringList out;
    for (const QVariant& item : value.toList())
        out << item.toString();
    return out;
}

void set_cell(QTableWidget* table, int row, int column, const QString& text) {
    table->setItem(row, column, new QTableWidgetItem(text));
}

void prepare_table(QTableWidget* table, const QStringList& headers) {
    table->setColumnCount(headers.size());
    table->setHorizontalHeaderLabels(headers);
    table->horizontalHeader()->setStretchLastSection(true);
    table->setEditTriggers(QAbstractItemView::NoEditTriggers);
    table->setSelectionBehavior(QAbstractItemView::SelectRows);
    table->verticalHeader()->setVisible(false);
}

QByteArray compact(const QJsonObject& obj) {
    return QJsonDocument(obj).toJson(QJsonDocument::Compact);
}

} // namespace

SmcLabScreen::SmcLabScreen(QWidget* parent) : QWidget(parent) {
    build_ui();
    subscribe_topics();

    const auto reset_replay = [this] {
        replay_actions_ = QJsonArray();
        replay_trade_rows_ = QJsonArray();
        replay_cursor_ = 0;
        if (replay_trades_)
            replay_trades_->setRowCount(0);
        if (replay_slider_) {
            const QSignalBlocker blocker(replay_slider_);
            replay_slider_->setValue(0);
        }
    };
    connect(symbol_box_, &QComboBox::currentTextChanged, this,
            [this, reset_replay](const QString&) { reset_replay(); request_data(); });
    connect(timeframe_box_, &QComboBox::currentTextChanged, this,
            [this, reset_replay](const QString&) { reset_replay(); request_data(); });

    auto& coordinator = monitor::MonitorCoordinator::instance();
    connect(&coordinator, &monitor::MonitorCoordinator::catalog_changed, this,
            [this](int) {
                refresh_symbol_catalog();
                request_data();
            });
    refresh_symbol_catalog();

    timer_ = new QTimer(this);
    timer_->setInterval(2000);
    connect(timer_, &QTimer::timeout, this, &SmcLabScreen::refresh);
    timer_->start();

    request_data();
}

// ---------------------------------------------------------------------------
// Construction
// ---------------------------------------------------------------------------

void SmcLabScreen::refresh_symbol_catalog() {
    const QStringList symbols = monitor::MonitorCoordinator::instance().catalogSymbols();
    if (symbols.isEmpty() || !symbol_box_)
        return;
    const QString current = symbol_box_->currentText();
    const QSignalBlocker blocker(symbol_box_);
    symbol_box_->clear();
    symbol_box_->addItems(symbols);
    const int index = symbols.indexOf(current);
    symbol_box_->setCurrentIndex(index >= 0 ? index : 0);
    if (index < 0 && !current.isEmpty())
        symbol_box_->setCurrentText(current);
    if (scan_symbols_ && (scan_auto_symbols_.isEmpty() || scan_symbols_->text() == scan_auto_symbols_)) {
        scan_auto_symbols_ = symbols.mid(0, 3).join(QStringLiteral(","));
        scan_symbols_->setText(scan_auto_symbols_);
    }
}

void SmcLabScreen::build_ui() {
    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(8, 8, 8, 8);
    root->setSpacing(6);

    auto* bar = new QHBoxLayout;
    bar->addWidget(new QLabel(tr("Symbol"), this));
    symbol_box_ = new QComboBox(this);
    symbol_box_->setEditable(true);
    refresh_symbol_catalog();
    bar->addWidget(symbol_box_);

    bar->addWidget(new QLabel(tr("Timeframe"), this));
    timeframe_box_ = new QComboBox(this);
    timeframe_box_->addItems({"M1", "M5", "M15", "M30", "H1", "H4"});
    timeframe_box_->setCurrentText("M15");
    bar->addWidget(timeframe_box_);

    auto* refresh_button = new QPushButton(tr("Refresh"), this);
    connect(refresh_button, &QPushButton::clicked, this, &SmcLabScreen::request_data);
    bar->addWidget(refresh_button);

    bar->addStretch(1);
    bias_label_ = new QLabel(tr("Bias: -"), this);
    verdict_label_ = new QLabel(tr("Verdict: -"), this);
    status_label_ = new QLabel(this);
    bar->addWidget(bias_label_);
    bar->addWidget(verdict_label_);
    bar->addWidget(status_label_);
    root->addLayout(bar);

    auto* confluence_row = new QHBoxLayout;
    context_label_ = new QLabel(tr("Context: -"), this);
    intermediate_label_ = new QLabel(tr("H1: -"), this);
    setup_label_ = new QLabel(tr("Setup: -"), this);
    execution_label_ = new QLabel(tr("Execution: -"), this);
    confluence_row->addWidget(context_label_);
    confluence_row->addWidget(intermediate_label_);
    confluence_row->addWidget(setup_label_);
    confluence_row->addWidget(execution_label_);
    confluence_row->addStretch(1);
    root->addLayout(confluence_row);

    tabs_ = new QTabWidget(this);
    tabs_->addTab(build_chart_tab(), tr("Chart"));
    tabs_->addTab(build_replay_tab(), tr("Replay"));
    tabs_->addTab(build_performance_tab(), tr("Performance"));
    tabs_->addTab(build_scanner_tab(), tr("Scanner"));
    root->addWidget(tabs_, 1);

    connect(tabs_, &QTabWidget::currentChanged, this, [this](int index) {
        replay_mode_ = index == 1;
        if (replay_mode_) {
            update_replay_chart();
        } else {
            apply_chart_data();
            rebuild_overlay();
        }
    });
}

QWidget* SmcLabScreen::build_chart_tab() {
    auto* page = new QWidget(this);
    auto* layout = new QVBoxLayout(page);
    layout->setContentsMargins(0, 4, 0, 0);

    auto* toggles = new QHBoxLayout;
    const auto add_toggle = [this, toggles](const QString& label, bool checked) {
        auto* box = new QCheckBox(label, this);
        box->setChecked(checked);
        connect(box, &QCheckBox::toggled, this, &SmcLabScreen::rebuild_overlay);
        toggles->addWidget(box);
        return box;
    };
    cb_structure_ = add_toggle(tr("Structure"), true);
    cb_ob_ = add_toggle(tr("Order blocks"), true);
    cb_fvg_ = add_toggle(tr("FVG"), true);
    cb_liquidity_ = add_toggle(tr("Liquidity"), true);
    cb_pd_ = add_toggle(tr("Premium/Discount"), false);
    cb_displacement_ = add_toggle(tr("Displacement"), true);
    toggles->addStretch(1);

    cb_forming_ = new QCheckBox(tr("Forming candle"), this);
    cb_forming_->setChecked(true);
    connect(cb_forming_, &QCheckBox::toggled, this, &SmcLabScreen::refresh);
    toggles->addWidget(cb_forming_);
    cb_provisional_ = new QCheckBox(tr("Provisional"), this);
    cb_provisional_->setChecked(true);
    connect(cb_provisional_, &QCheckBox::toggled, this, &SmcLabScreen::rebuild_overlay);
    toggles->addWidget(cb_provisional_);
    layout->addLayout(toggles);

    chart_ = new ui::CandleChart(page);
    chart_->set_price_formatter([](double v) { return QString::number(v, 'f', 5); });
    chart_->set_state(ui::CandleChart::State::Empty, tr("Waiting for MT5 candles"));
    layout->addWidget(chart_, 3);

    auto* tables = new QHBoxLayout;
    structure_table_ = new QTableWidget(page);
    prepare_table(structure_table_, {tr("Kind"), tr("Direction"), tr("Index"), tr("Level")});
    zones_table_ = new QTableWidget(page);
    prepare_table(zones_table_, {tr("Kind"), tr("Direction"), tr("Low"), tr("High"), tr("Mitigated")});
    tables->addWidget(structure_table_, 1);
    tables->addWidget(zones_table_, 1);
    layout->addLayout(tables, 1);

    mtf_table_ = new QTableWidget(page);
    prepare_table(mtf_table_, {tr("TF"), tr("Role"), tr("Bias"), tr("Last event"), tr("Price"),
                               tr("Zones"), tr("Validity"), tr("Last close (UTC)"), tr("Age")});
    mtf_table_->setMaximumHeight(190);
    layout->addWidget(mtf_table_);
    return page;
}

QWidget* SmcLabScreen::build_replay_tab() {
    auto* page = new QWidget(this);
    auto* layout = new QVBoxLayout(page);
    layout->setContentsMargins(0, 4, 0, 0);

    auto* controls = new QHBoxLayout;
    replay_play_ = new QPushButton(tr("Play"), page);
    auto* back = new QPushButton(tr("<"), page);
    auto* forward = new QPushButton(tr(">"), page);
    replay_speed_ = new QComboBox(page);
    for (double speed : {0.5, 1.0, 2.0, 5.0, 10.0})
        replay_speed_->addItem(QStringLiteral("%1x").arg(speed), speed);
    replay_speed_->setCurrentIndex(1);
    replay_slider_ = new QSlider(Qt::Horizontal, page);
    replay_slider_->setRange(0, 0);
    auto* stop_label = new QLabel(tr("Stop"), page);
    replay_stop_ = new QDoubleSpinBox(page);
    replay_stop_->setDecimals(5);
    replay_stop_->setRange(0.0, 1e9);
    auto* buy = new QPushButton(tr("Buy"), page);
    auto* sell = new QPushButton(tr("Sell"), page);
    auto* close = new QPushButton(tr("Close"), page);
    auto* analyze = new QPushButton(tr("SMC here"), page);

    controls->addWidget(replay_play_);
    controls->addWidget(back);
    controls->addWidget(forward);
    controls->addWidget(replay_speed_);
    controls->addWidget(replay_slider_, 1);
    controls->addWidget(stop_label);
    controls->addWidget(replay_stop_);
    controls->addWidget(buy);
    controls->addWidget(sell);
    controls->addWidget(close);
    controls->addWidget(analyze);
    layout->addLayout(controls);

    replay_state_ = new QLabel(tr("No candles yet."), page);
    layout->addWidget(replay_state_);

    replay_chart_ = new ui::CandleChart(page);
    replay_chart_->set_price_formatter([](double v) { return QString::number(v, 'f', 5); });
    replay_chart_->set_state(ui::CandleChart::State::Empty, tr("Waiting for MT5 candles"));
    layout->addWidget(replay_chart_, 3);

    replay_trades_ = new QTableWidget(page);
    prepare_table(replay_trades_, {tr("Side"), tr("Entry"), tr("Stop"), tr("Exit"),
                                   tr("R"), tr("Opened"), tr("Closed")});
    layout->addWidget(replay_trades_, 1);

    replay_timer_ = new QTimer(this);
    connect(replay_play_, &QPushButton::clicked, this, [this] {
        if (replay_timer_->isActive()) {
            replay_timer_->stop();
            replay_play_->setText(tr("Play"));
        } else {
            replay_timer_->setInterval(int(1000.0 / qMax(0.1, replay_speed_->currentData().toDouble())));
            replay_timer_->start();
            replay_play_->setText(tr("Pause"));
        }
    });
    connect(replay_timer_, &QTimer::timeout, this, [this] {
        if (replay_cursor_ >= closed_bars_.size() - 1) {
            replay_timer_->stop();
            replay_play_->setText(tr("Play"));
            return;
        }
        set_replay_cursor(replay_cursor_ + 1);
    });
    connect(replay_speed_, qOverload<int>(&QComboBox::currentIndexChanged), this, [this] {
        if (replay_timer_->isActive())
            replay_timer_->setInterval(int(1000.0 / qMax(0.1, replay_speed_->currentData().toDouble())));
    });
    connect(replay_slider_, &QSlider::valueChanged, this, [this](int value) {
        if (value != replay_cursor_)
            set_replay_cursor(value);
    });
    connect(back, &QPushButton::clicked, this, [this] { set_replay_cursor(replay_cursor_ - 1); });
    connect(forward, &QPushButton::clicked, this, [this] { set_replay_cursor(replay_cursor_ + 1); });
    connect(buy, &QPushButton::clicked, this, [this] { replay_trade(QStringLiteral("buy")); });
    connect(sell, &QPushButton::clicked, this, [this] { replay_trade(QStringLiteral("sell")); });
    connect(close, &QPushButton::clicked, this, &SmcLabScreen::close_replay_trade);
    connect(analyze, &QPushButton::clicked, this, &SmcLabScreen::analyze_replay_cursor);
    return page;
}

QWidget* SmcLabScreen::build_performance_tab() {
    auto* page = new QWidget(this);
    auto* layout = new QVBoxLayout(page);
    layout->setContentsMargins(0, 4, 0, 0);

    auto* controls = new QHBoxLayout;
    auto* refresh = new QPushButton(tr("Refresh"), page);
    auto* import_button = new QPushButton(tr("Import MT5 history (90 d)"), page);
    controls->addWidget(refresh);
    controls->addWidget(import_button);
    controls->addStretch(1);
    layout->addLayout(controls);

    connect(refresh, &QPushButton::clicked, this, &SmcLabScreen::load_performance);
    connect(import_button, &QPushButton::clicked, this, &SmcLabScreen::import_mt5_history);

    perf_summary_ = new QLabel(tr("No data loaded."), page);
    perf_summary_->setWordWrap(true);
    layout->addWidget(perf_summary_);

    perf_table_ = new QTableWidget(page);
    prepare_table(perf_table_, {tr("Section"), tr("Name"), tr("Trades"), tr("Win rate"),
                                tr("Total R"), tr("Expectancy"), tr("PF")});
    layout->addWidget(perf_table_, 1);
    return page;
}

QWidget* SmcLabScreen::build_scanner_tab() {
    auto* page = new QWidget(this);
    auto* layout = new QVBoxLayout(page);
    layout->setContentsMargins(0, 4, 0, 0);

    auto* row = new QHBoxLayout;
    row->addWidget(new QLabel(tr("Symbols"), page));
    scan_symbols_ = new QLineEdit(page);
    row->addWidget(scan_symbols_, 1);
    row->addWidget(new QLabel(tr("Timeframes"), page));
    scan_timeframes_ = new QComboBox(page);
    scan_timeframes_->addItems({"M15", "H1", "M5", "H4", "M15,H1"});
    row->addWidget(scan_timeframes_);
    layout->addLayout(row);

    auto* filters = new QHBoxLayout;
    scan_structure_ = new QCheckBox(tr("Structure"), page);
    scan_sweep_ = new QCheckBox(tr("Sweep"), page);
    scan_fvg_ = new QCheckBox(tr("FVG"), page);
    scan_ob_ = new QCheckBox(tr("OB"), page);
    scan_displacement_ = new QCheckBox(tr("Displacement"), page);
    scan_min_score_ = new QDoubleSpinBox(page);
    scan_min_score_->setRange(0.0, 100.0);
    scan_min_score_->setDecimals(1);
    scan_notify_ = new QLineEdit(page);
    scan_notify_->setPlaceholderText(tr("ntfy topic (optional)"));
    auto* scan_button = new QPushButton(tr("Scan"), page);
    filters->addWidget(scan_structure_);
    filters->addWidget(scan_sweep_);
    filters->addWidget(scan_fvg_);
    filters->addWidget(scan_ob_);
    filters->addWidget(scan_displacement_);
    filters->addWidget(new QLabel(tr("Min score"), page));
    filters->addWidget(scan_min_score_);
    filters->addWidget(scan_notify_, 1);
    filters->addWidget(scan_button);
    layout->addLayout(filters);

    connect(scan_button, &QPushButton::clicked, this, &SmcLabScreen::run_scanner);

    scan_status_ = new QLabel(tr("Not scanned yet."), page);
    scan_status_->setWordWrap(true);
    layout->addWidget(scan_status_);

    scan_table_ = new QTableWidget(page);
    prepare_table(scan_table_, {tr("Symbol"), tr("TF"), tr("Bias"), tr("Verdict"),
                                tr("Score"), tr("Events")});
    layout->addWidget(scan_table_, 1);
    return page;
}

// ---------------------------------------------------------------------------
// DataHub
// ---------------------------------------------------------------------------

void SmcLabScreen::subscribe_topics() {
    auto& hub = datahub::DataHub::instance();
    hub.subscribe_pattern(this, "smc:analysis:*", [this](const QString&, const QVariant&) { refresh(); });
    hub.subscribe_pattern(this, "smc:mtf:*", [this](const QString&, const QVariant&) { refresh(); });
    hub.subscribe_pattern_errors(this, "smc:*", [this](const QString& topic, const QString& error) {
        if (topic.contains(symbol_box_->currentText()))
            verdict_label_->setText(tr("Verdict: error - %1").arg(error));
    });
}

void SmcLabScreen::request_data() {
    const QString symbol = symbol_box_->currentText();
    const QString timeframe = timeframe_box_->currentText();
    const QStringList topics{
        QStringLiteral("smc:candle:%1:%2").arg(symbol, timeframe),
        QStringLiteral("smc:analysis:%1:%2").arg(symbol, timeframe),
        QStringLiteral("smc:mtf:%1").arg(symbol),
    };
    datahub::DataHub::instance().request(topics, /*force=*/true);
}

void SmcLabScreen::refresh() {
    auto& hub = datahub::DataHub::instance();
    const QString symbol = symbol_box_->currentText();
    const QString timeframe = timeframe_box_->currentText();

    const QVariantList raw = hub.peek_raw(QStringLiteral("smc:candle:%1:%2").arg(symbol, timeframe)).toList();
    if (!raw.isEmpty()) {
        QVector<QPair<qint64, QVariantMap>> ordered;
        ordered.reserve(raw.size());
        for (const QVariant& item : raw) {
            const QVariantMap map = item.toMap();
            const qint64 time = QDateTime::fromString(map.value("timestamp").toString(), Qt::ISODate)
                                    .toMSecsSinceEpoch();
            if (time > 0)
                ordered.append({time, map});
        }
        std::sort(ordered.begin(), ordered.end(),
                  [](const auto& a, const auto& b) { return a.first < b.first; });
        candles_.clear();
        bars_.clear();
        closed_candles_.clear();
        closed_bars_.clear();
        const bool show_forming = !cb_forming_ || cb_forming_->isChecked();
        for (const auto& pair : ordered) {
            ui::CandleChart::Bar bar;
            bar.time_ms = static_cast<double>(pair.first);
            bar.open = pair.second.value("open").toDouble();
            bar.high = pair.second.value("high").toDouble();
            bar.low = pair.second.value("low").toDouble();
            bar.close = pair.second.value("close").toDouble();
            bar.volume = pair.second.value("volume").toDouble();
            const bool closed = pair.second.contains("is_closed")
                                    ? pair.second.value("is_closed").toBool()
                                    : true;
            if (closed) {
                closed_candles_.append(pair.second);
                closed_bars_.append(bar);
            }
            // The forming candle is display-only; it never reaches SMC.
            if (closed || show_forming) {
                candles_.append(pair.second);
                bars_.append(bar);
            }
        }
        if (!replay_mode_) {
            const bool changed = chart_->bar_count() != bars_.size() ||
                                 (!bars_.isEmpty() && !chart_->bars().isEmpty() &&
                                  chart_->bars().last().time_ms != bars_.last().time_ms);
            if (changed)
                apply_chart_data();
        }
        if (replay_slider_->maximum() < closed_bars_.size() - 1)
            replay_slider_->setRange(0, qMax(0, int(closed_bars_.size()) - 1));
        if (replay_cursor_ >= closed_bars_.size())
            replay_cursor_ = qMax(0, int(closed_bars_.size()) - 1);
    }

    const QVariantMap analysis =
        hub.peek_raw(QStringLiteral("smc:analysis:%1:%2").arg(symbol, timeframe)).toMap();
    if (analysis.isEmpty()) {
        verdict_label_->setText(tr("Verdict: pending analysis"));
        structure_table_->setRowCount(0);
        zones_table_->setRowCount(0);
    } else {
        fill_structure(analysis);
        fill_zones(analysis);
        if (!replay_mode_)
            rebuild_overlay();
    }

    const QVariantMap mtf = hub.peek_raw(QStringLiteral("smc:mtf:%1").arg(symbol)).toMap();
    if (!mtf.isEmpty()) {
        const QStringList timeframes = mtf.value("timeframes").toMap().keys();
        bias_label_->setText(tr("Bias: %1 (%2% aligned)")
                                 .arg(mtf.value("bias").toString())
                                 .arg(qRound(mtf.value("alignment").toDouble() * 100.0)));
        verdict_label_->setText(tr("Overall: %1 | confirm %2 | %3")
                                    .arg(mtf.value("verdict").toString(),
                                         mtf.value("confirm_timeframe").toString(),
                                         timeframes.join(QStringLiteral(", "))));
        const QVariantMap context = mtf.value("context").toMap();
        const QVariantMap setup = mtf.value("setup").toMap();
        const QVariantMap execution = mtf.value("execution").toMap();
        // Empty MTF fields render as an honest dash, never "()".
        auto role_text = [](const QVariantMap& role) {
            const QString status = role.value("status").toString();
            const QString bias = role.value("bias").toString();
            if (status.isEmpty() && bias.isEmpty())
                return QStringLiteral("-");
            return QStringLiteral("%1 (%2)").arg(status.isEmpty() ? QStringLiteral("-") : status,
                                                 bias.isEmpty() ? QStringLiteral("-") : bias);
        };
        context_label_->setText(tr("Context: %1").arg(role_text(context)));
        const QVariantMap intermediate = mtf.value("intermediate").toMap();
        intermediate_label_->setText(tr("H1: %1").arg(role_text(intermediate)));
        setup_label_->setText(tr("Setup: %1").arg(role_text(setup)));
        execution_label_->setText(tr("Execution: %1").arg(role_text(execution)));

        const QStringList order{"H4", "H1", "M15", "M5", "M1"};
        const QVariantMap per_tf = mtf.value("timeframes").toMap();
        mtf_table_->setRowCount(0);
        for (const QString& tf : order) {
            if (!per_tf.contains(tf))
                continue;
            const QVariantMap row = per_tf.value(tf).toMap();
            const int i = mtf_table_->rowCount();
            mtf_table_->insertRow(i);
            const QVariantMap last = row.value("last_event").toMap();
            const QString event = last.isEmpty()
                                      ? QStringLiteral("-")
                                      : QStringLiteral("%1 %2 @ %3")
                                            .arg(last.value("kind").toString(),
                                                 last.value("direction").toString(),
                                                 num(last.value("level").toDouble()));
            const QVariantMap zones = row.value("zones").toMap();
            QString validity = row.contains("error") ? row.value("error").toString()
                                                    : row.value("status").toString();
            if (row.value("stale").toBool())
                validity += tr(" (stale)");
            const int age = [&row] {
                const QVariant value = row.value("age_seconds");
                return value.isNull() ? -1 : value.toInt();
            }();
            set_cell(mtf_table_, i, 0, tf);
            set_cell(mtf_table_, i, 1, row.value("role").toString());
            set_cell(mtf_table_, i, 2, row.value("bias").toString());
            set_cell(mtf_table_, i, 3, event);
            set_cell(mtf_table_, i, 4, num(row.value("price").toDouble()));
            set_cell(mtf_table_, i, 5, tr("OB %1 / FVG %2")
                                           .arg(zones.value("order_blocks").toInt())
                                           .arg(zones.value("fvgs").toInt()));
            set_cell(mtf_table_, i, 6, validity);
            set_cell(mtf_table_, i, 7, row.value("last_close_time").toString());
            set_cell(mtf_table_, i, 8, age < 0 ? QStringLiteral("-") : age_text(age));
        }
    }
}

// ---------------------------------------------------------------------------
// Chart
// ---------------------------------------------------------------------------

void SmcLabScreen::apply_chart_data() {
    if (!chart_ || bars_.isEmpty())
        return;
    chart_->set_bars(bars_);
    chart_->set_state(ui::CandleChart::State::Ready);
}

double SmcLabScreen::bar_time(int index) const {
    if (bars_.isEmpty())
        return 0.0;
    return bars_.value(qBound(0, index, int(bars_.size()) - 1)).time_ms;
}

void SmcLabScreen::rebuild_overlay() {
    if (!chart_)
        return;
    chart_->clear_annotations();
    chart_->clear_bands();
    const QVariantMap analysis =
        datahub::DataHub::instance()
            .peek_raw(QStringLiteral("smc:analysis:%1:%2")
                           .arg(symbol_box_->currentText(), timeframe_box_->currentText()))
            .toMap();
    if (analysis.isEmpty() || bars_.isEmpty())
        return;
    paint_overlay(chart_, analysis, bars_);
    if (cb_provisional_ && cb_provisional_->isChecked()) {
        const QVariantList provisional =
            datahub::DataHub::instance()
                .peek_raw(QStringLiteral("smc:provisional:%1:%2")
                              .arg(symbol_box_->currentText(), timeframe_box_->currentText()))
                .toList();
        paint_overlay_items(chart_, provisional, bars_, true);
    }
}

void SmcLabScreen::paint_overlay_items(ui::CandleChart* chart, const QVariantList& items,
                                       const QVector<ui::CandleChart::Bar>& bars,
                                       bool provisional) {
    if (!chart || bars.isEmpty())
        return;
    const double last_time = bars.last().time_ms;
    for (const QVariant& value : items) {
        const QVariantMap item = value.toMap();
        const QString kind = item.value("kind").toString();
        const QString label = (provisional ? tr("PROV ") : QString()) + kind;
        const QString type = item.value("type").toString();
        if (type == QStringLiteral("zone") || type == QStringLiteral("range")) {
            const QVariant start_value = item.value("start_index");
            const int start = (start_value.isValid() && !start_value.isNull())
                                  ? start_value.toInt()
                                  : item.value("from_index").toInt();
            chart->add_band(bars.value(qBound(0, start, int(bars.size()) - 1)).time_ms, last_time,
                            provisional ? ui::ChartColorRole::Warning : ui::ChartColorRole::Info, label);
        } else if (type == QStringLiteral("level")) {
            chart->add_hline(item.value("price").toDouble(), label,
                             provisional ? ui::ChartColorRole::Warning : ui::ChartColorRole::Info,
                             false);
        } else if (type == QStringLiteral("marker")) {
            const int index = item.value("index").toInt();
            if (index >= 0 && index < bars.size())
                chart->add_trade_marker(
                    bars[index].time_ms, item.value("price").toDouble(),
                    item.value("direction").toString() == QStringLiteral("bullish")
                        ? ui::CandleChart::TradeSide::Buy
                        : ui::CandleChart::TradeSide::Sell,
                    provisional ? QStringLiteral("P") : QStringLiteral("D"), label);
        }
    }
}

void SmcLabScreen::paint_overlay(ui::CandleChart* chart, const QVariantMap& analysis,
                                 const QVector<ui::CandleChart::Bar>& bars) {
    if (!chart || bars.isEmpty())
        return;
    const double last_time = bars.last().time_ms;

    if (cb_structure_ && cb_structure_->isChecked()) {
        const QVariantList events = analysis.value("structure").toList();
        const int start = std::max(0, int(events.size()) - 12);
        for (int i = start; i < events.size(); ++i) {
            const QVariantMap ev = events.at(i).toMap();
            const double level = ev.value("level").toDouble();
            chart->add_hline(level, QStringLiteral("%1 %2").arg(ev.value("kind").toString(), num(level)),
                             direction_role(ev.value("direction").toString() == "bullish"));
        }
    }

    const auto paint_zones = [&](const QVariantList& zones, const QString& prefix, int limit) {
        const int start = std::max(0, int(zones.size()) - limit);
        for (int i = start; i < zones.size(); ++i) {
            const QVariantMap zone = zones.at(i).toMap();
            const bool bullish = zone.value("direction").toString() == "bullish";
            const bool mitigated = zone.value("mitigated").toBool();
            const int created = zone.value("created_index").toInt();
            chart->add_band(bars.value(qBound(0, created, int(bars.size()) - 1)).time_ms, last_time,
                            mitigated ? ui::ChartColorRole::Warning : direction_role(bullish),
                            QStringLiteral("%1 %2").arg(prefix, bullish ? "bull" : "bear"));
        }
    };
    if (cb_ob_ && cb_ob_->isChecked())
        paint_zones(analysis.value("order_blocks").toList(), QStringLiteral("OB"), 20);
    if (cb_fvg_ && cb_fvg_->isChecked())
        paint_zones(analysis.value("fvgs").toList(), QStringLiteral("FVG"), 20);

    if (cb_liquidity_ && cb_liquidity_->isChecked()) {
        const QVariantMap liq = analysis.value("liquidity").toMap();
        const bool swept_high = liq.value("swept_high").toBool();
        const bool swept_low = liq.value("swept_low").toBool();
        const auto paint_levels = [&](const QVariantList& swings, const QString& label, bool swept) {
            const int start = std::max(0, int(swings.size()) - 8);
            for (int i = start; i < swings.size(); ++i) {
                const QVariantMap swing = swings.at(i).toMap();
                chart->add_hline(swing.value("price").toDouble(), label,
                                 swept ? ui::ChartColorRole::Warning : ui::ChartColorRole::Info, false);
            }
        };
        paint_levels(liq.value("equal_highs").toList(), tr("EQH"), swept_high);
        paint_levels(liq.value("equal_lows").toList(), tr("EQL"), swept_low);
    }

    if (cb_pd_ && cb_pd_->isChecked()) {
        const QVariantMap pd = analysis.value("premium_discount").toMap();
        const QVariantList premium = pd.value("premium").toList();
        const QVariantList discount = pd.value("discount").toList();
        if (premium.size() == 2)
            chart->add_band(bars.first().time_ms, last_time, ui::ChartColorRole::Negative, tr("Premium"));
        if (discount.size() == 2)
            chart->add_band(bars.first().time_ms, last_time, ui::ChartColorRole::Positive, tr("Discount"));
        if (pd.contains("equilibrium"))
            chart->add_hline(pd.value("equilibrium").toDouble(), tr("EQ"),
                             ui::ChartColorRole::Muted, false);
    }

    if (cb_displacement_ && cb_displacement_->isChecked()) {
        const QVariantList indexes = analysis.value("displacement").toList();
        const int start = std::max(0, int(indexes.size()) - 10);
        for (int i = start; i < indexes.size(); ++i) {
            const int index = indexes.at(i).toInt();
            if (index < 0 || index >= bars.size())
                continue;
            const ui::CandleChart::Bar& bar = bars.at(index);
            chart->add_trade_marker(bar.time_ms, bar.close,
                                    bar.close >= bar.open ? ui::CandleChart::TradeSide::Buy
                                                          : ui::CandleChart::TradeSide::Sell,
                                    QStringLiteral("D"), tr("displacement"));
        }
    }
}

void SmcLabScreen::fill_structure(const QVariantMap& analysis) {
    const QVariantList rows = analysis.value("structure").toList();
    structure_table_->setRowCount(rows.size());
    for (int i = 0; i < rows.size(); ++i) {
        const QVariantMap row = rows.at(i).toMap();
        set_cell(structure_table_, i, 0, row.value("kind").toString());
        set_cell(structure_table_, i, 1, row.value("direction").toString());
        set_cell(structure_table_, i, 2, QString::number(row.value("index").toInt()));
        set_cell(structure_table_, i, 3, num(row.value("level").toDouble()));
    }
}

void SmcLabScreen::fill_zones(const QVariantMap& analysis) {
    QVariantList zones = analysis.value("order_blocks").toList();
    zones += analysis.value("fvgs").toList();

    zones_table_->setRowCount(zones.size());
    for (int i = 0; i < zones.size(); ++i) {
        const QVariantMap zone = zones.at(i).toMap();
        set_cell(zones_table_, i, 0, zone.value("kind").toString());
        set_cell(zones_table_, i, 1, zone.value("direction").toString());
        set_cell(zones_table_, i, 2, num(zone.value("low").toDouble()));
        set_cell(zones_table_, i, 3, num(zone.value("high").toDouble()));
        set_cell(zones_table_, i, 4, zone.value("mitigated").toBool() ? tr("yes") : tr("no"));
    }
}

// ---------------------------------------------------------------------------
// Replay
// ---------------------------------------------------------------------------

void SmcLabScreen::set_replay_cursor(int cursor) {
    if (closed_bars_.isEmpty())
        return;
    replay_cursor_ = qBound(0, cursor, int(closed_bars_.size()) - 1);
    {
        const QSignalBlocker blocker(replay_slider_);
        replay_slider_->setValue(replay_cursor_);
    }
    update_replay_chart();
}

void SmcLabScreen::update_replay_chart() {
    if (!replay_chart_ || closed_bars_.isEmpty())
        return;
    replay_cursor_ = qBound(0, replay_cursor_, int(closed_bars_.size()) - 1);
    replay_chart_->set_bars(closed_bars_.mid(0, replay_cursor_ + 1));
    replay_chart_->set_state(ui::CandleChart::State::Ready);
    replay_chart_->clear_annotations();
    replay_chart_->clear_bands();
    draw_replay_trades();
    replay_state_->setText(tr("Bar %1 / %2  |  close %3")
                               .arg(replay_cursor_ + 1)
                               .arg(int(closed_bars_.size()))
                               .arg(num(closed_bars_.at(replay_cursor_).close)));
}

void SmcLabScreen::draw_replay_trades() {
    if (!replay_chart_ || closed_bars_.isEmpty())
        return;
    for (const QJsonValue& value : replay_trade_rows_) {
        const QJsonObject trade = value.toObject();
        const int opened = trade.value("opened_at").toInt(-1);
        if (opened >= 0 && opened < closed_bars_.size()) {
            const bool buy = trade.value("side").toString() == QStringLiteral("buy");
            replay_chart_->add_trade_marker(
                closed_bars_.at(opened).time_ms, trade.value("entry").toDouble(),
                buy ? ui::CandleChart::TradeSide::Buy : ui::CandleChart::TradeSide::Sell,
                buy ? QStringLiteral("B") : QStringLiteral("S"), tr("simulated entry"));
        }
        const int closed = trade.value("closed_at").toInt(-1);
        if (closed >= 0 && closed < closed_bars_.size()) {
            const bool buy = trade.value("side").toString() == QStringLiteral("buy");
            replay_chart_->add_trade_marker(
                closed_bars_.at(closed).time_ms, trade.value("exit").toDouble(),
                buy ? ui::CandleChart::TradeSide::Sell : ui::CandleChart::TradeSide::Buy,
                QStringLiteral("X"), tr("simulated exit"));
        }
    }
}

void SmcLabScreen::render_replay(const QJsonObject& snapshot) {
    replay_trade_rows_ = snapshot.value("trades").toArray();
    replay_trades_->setRowCount(0);
    const QJsonArray trades = replay_trade_rows_;
    for (const QJsonValue& value : trades) {
        const QJsonObject trade = value.toObject();
        const int row = replay_trades_->rowCount();
        replay_trades_->insertRow(row);
        set_cell(replay_trades_, row, 0, trade.value("side").toString());
        set_cell(replay_trades_, row, 1, num(trade.value("entry").toDouble()));
        set_cell(replay_trades_, row, 2, num(trade.value("stop").toDouble()));
        set_cell(replay_trades_, row, 3, num(trade.value("exit").toDouble()));
        set_cell(replay_trades_, row, 4, QString::number(trade.value("r_multiple").toDouble(), 'f', 2));
        set_cell(replay_trades_, row, 5, QString::number(trade.value("opened_at").toInt()));
        set_cell(replay_trades_, row, 6, QString::number(trade.value("closed_at").toInt()));
    }
    const QJsonObject position = snapshot.value("position").toObject();
    const QString position_text =
        position.isEmpty()
            ? tr("flat")
            : tr("open %1 @ %2 (stop %3)")
                  .arg(position.value("side").toString(), num(position.value("entry").toDouble()),
                       num(position.value("stop").toDouble()));
    update_replay_chart();
    replay_state_->setText(tr("Bar %1 / %2  |  %3  |  equity %4  |  realized %5 R")
                               .arg(snapshot.value("cursor").toInt() + 1)
                               .arg(snapshot.value("total").toInt())
                               .arg(position_text)
                               .arg(num(snapshot.value("equity").toDouble()))
                               .arg(QString::number(snapshot.value("realized_r").toDouble(), 'f', 2)));
}

void SmcLabScreen::replay_trade(const QString& side) {
    if (closed_bars_.isEmpty()) {
        set_status(tr("No candles to replay."));
        return;
    }
    if (replay_stop_->value() <= 0) {
        set_status(tr("Set a stop price first."));
        return;
    }
    QJsonObject action;
    action["at"] = replay_cursor_;
    action["kind"] = QStringLiteral("open");
    action["side"] = side;
    action["stop"] = replay_stop_->value();
    QJsonArray actions = replay_actions_;
    actions.append(action);

    QJsonObject payload;
    QJsonArray candle_array;
    for (const QVariantMap& row : closed_candles_)
        candle_array.append(QJsonObject::fromVariantMap(row));
    payload["candles"] = candle_array;
    payload["cursor"] = replay_cursor_;
    payload["balance"] = 10000.0;
    payload["risk_pct"] = 1.0;
    payload["actions"] = actions;

    call_python(kAnalyst, {"replay", "--payload", "-"}, compact(payload),
                [this, actions](const QJsonObject& snapshot) {
                    replay_actions_ = actions;
                    render_replay(snapshot);
                });
}

void SmcLabScreen::close_replay_trade() {
    if (closed_bars_.isEmpty()) {
        set_status(tr("No candles to replay."));
        return;
    }
    QJsonObject action;
    action["at"] = replay_cursor_;
    action["kind"] = QStringLiteral("close");
    action["exit"] = closed_bars_.at(replay_cursor_).close;
    action["reason"] = QStringLiteral("manual");
    QJsonArray actions = replay_actions_;
    actions.append(action);

    QJsonObject payload;
    QJsonArray candle_array;
    for (const QVariantMap& row : closed_candles_)
        candle_array.append(QJsonObject::fromVariantMap(row));
    payload["candles"] = candle_array;
    payload["cursor"] = replay_cursor_;
    payload["balance"] = 10000.0;
    payload["risk_pct"] = 1.0;
    payload["actions"] = actions;

    call_python(kAnalyst, {"replay", "--payload", "-"}, compact(payload),
                [this, actions](const QJsonObject& snapshot) {
                    replay_actions_ = actions;
                    render_replay(snapshot);
                });
}

void SmcLabScreen::analyze_replay_cursor() {
    if (closed_bars_.isEmpty())
        return;
    QJsonObject payload;
    QJsonArray candle_array;
    for (int i = 0; i <= replay_cursor_ && i < closed_candles_.size(); ++i)
        candle_array.append(QJsonObject::fromVariantMap(closed_candles_.at(i)));
    payload["candles"] = candle_array;
    payload["cursor"] = replay_cursor_;
    payload["actions"] = replay_actions_;

    call_python(kAnalyst, {"replay", "--payload", "-", "--analyze"}, compact(payload),
                [this](const QJsonObject& snapshot) {
                    const QVector<ui::CandleChart::Bar> visible = closed_bars_.mid(0, replay_cursor_ + 1);
                    replay_chart_->clear_annotations();
                    replay_chart_->clear_bands();
                    paint_overlay(replay_chart_,
                                  snapshot.value("analysis").toObject().toVariantMap(), visible);
                    draw_replay_trades();
                    set_status(tr("SMC computed on %1 visible candles (no look-ahead).")
                                   .arg(int(visible.size())));
                });
}

// ---------------------------------------------------------------------------
// Performance / scanner
// ---------------------------------------------------------------------------

void SmcLabScreen::load_performance() {
    call_python(kAnalyst, {"journal-performance", "--db", journal_path(), "--start-equity", "10000"},
                {}, [this](const QJsonObject& out) {
                    if (out.value("trades").toInt() == 0) {
                        perf_summary_->setText(tr("Journal empty - import MT5 history first (%1).")
                                                   .arg(out.value("db").toString()));
                        perf_table_->setRowCount(0);
                        return;
                    }
                    const auto pf_text = [](const QJsonObject& group) {
                        if (group.value("profit_factor_infinite").toBool())
                            return QStringLiteral("inf");
                        if (group.value("profit_factor").isNull() || group.value("profit_factor").isUndefined())
                            return QStringLiteral("-");
                        return QString::number(group.value("profit_factor").toDouble(), 'f', 2);
                    };
                    perf_summary_->setText(
                        tr("Trades %1 | Win %2% | Expectancy %3 R | PF %4 | Max DD %5% | Total %6 R | Stored %7")
                            .arg(out.value("trades").toInt())
                            .arg(out.value("win_rate").toDouble() * 100.0, 0, 'f', 1)
                            .arg(out.value("expectancy_r").toDouble(), 0, 'f', 3)
                            .arg(pf_text(out))
                            .arg(out.value("max_drawdown_pct").toDouble(), 0, 'f', 2)
                            .arg(out.value("total_r").toDouble(), 0, 'f', 2)
                            .arg(out.value("stored").toInt()));
                    perf_table_->setRowCount(0);
                    const QStringList sections{"by_setup", "by_session", "by_timeframe", "by_instrument"};
                    for (const QString& section : sections) {
                        const QJsonObject groups = out.value(section).toObject();
                        for (auto it = groups.begin(); it != groups.end(); ++it) {
                            const QJsonObject group = it.value().toObject();
                            const int row = perf_table_->rowCount();
                            perf_table_->insertRow(row);
                            set_cell(perf_table_, row, 0, section.mid(3));
                            set_cell(perf_table_, row, 1, it.key());
                            set_cell(perf_table_, row, 2, QString::number(group.value("trades").toInt()));
                            set_cell(perf_table_, row, 3,
                                     QString::number(group.value("win_rate").toDouble() * 100.0, 'f', 1) + "%");
                            set_cell(perf_table_, row, 4,
                                     QString::number(group.value("total_r").toDouble(), 'f', 2));
                            set_cell(perf_table_, row, 5,
                                     QString::number(group.value("expectancy_r").toDouble(), 'f', 3));
                            set_cell(perf_table_, row, 6, pf_text(group));
                        }
                    }
                });
}

void SmcLabScreen::import_mt5_history() {
    call_python(kMt5Provider, {"--history", "90"}, {}, [this](const QJsonObject& out) {
        const QJsonArray entries = out.value("entries").toArray();
        if (entries.isEmpty()) {
            set_status(tr("No MT5 history in the last 90 days."));
            return;
        }
        const QByteArray payload = QJsonDocument(entries).toJson(QJsonDocument::Compact);
        call_python(kAnalyst, {"journal-import", "--db", journal_path()}, payload,
                    [this](const QJsonObject& result) {
                        set_status(tr("Imported %1 MT5 trades (%2 stored).")
                                       .arg(result.value("imported").toInt())
                                       .arg(result.value("count").toInt()));
                        load_performance();
                    });
    });
}

void SmcLabScreen::run_scanner() {
    QJsonObject filters;
    if (scan_structure_->isChecked())
        filters["require_structure"] = QJsonArray{"BOS"};
    if (scan_sweep_->isChecked())
        filters["require_sweep"] = true;
    if (scan_fvg_->isChecked())
        filters["require_fvg"] = true;
    if (scan_ob_->isChecked())
        filters["require_ob"] = true;
    if (scan_displacement_->isChecked())
        filters["require_displacement"] = true;
    if (scan_min_score_->value() > 0)
        filters["min_score"] = scan_min_score_->value();

    QStringList args{"--symbols", scan_symbols_->text().trimmed(),
                     "--timeframes", scan_timeframes_->currentText()};
    if (!filters.isEmpty())
        args << "--filters" << QString::fromUtf8(compact(filters));
    if (!scan_notify_->text().trimmed().isEmpty())
        args << "--notify-topic" << scan_notify_->text().trimmed();

    scan_status_->setText(tr("Scanning..."));
    call_python(kMt5Scanner, args, {}, [this](const QJsonObject& out) {
        scan_table_->setRowCount(0);
        for (const QJsonValue& value : out.value("matches").toArray()) {
            const QJsonObject match = value.toObject();
            const int row = scan_table_->rowCount();
            scan_table_->insertRow(row);
            set_cell(scan_table_, row, 0, match.value("symbol").toString());
            set_cell(scan_table_, row, 1, match.value("timeframe").toString());
            set_cell(scan_table_, row, 2, match.value("bias").toString());
            set_cell(scan_table_, row, 3, match.value("verdict").toString());
            set_cell(scan_table_, row, 4, QString::number(match.value("score").toDouble(), 'f', 1));
            set_cell(scan_table_, row, 5, string_list(match.value("events").toVariant()).join(QStringLiteral(", ")));
        }
        QString status = tr("Scanned %1, matched %2.")
                             .arg(out.value("scanned").toInt())
                             .arg(out.value("matched").toInt());
        const QJsonObject errors = out.value("errors").toObject();
        if (!errors.isEmpty())
            status += tr(" Errors: %1").arg(errors.keys().join(QStringLiteral(", ")));
        if (out.contains("notification"))
            status += tr(" ntfy sent.");
        status += tr(" %1").arg(out.value("disclaimer").toString());
        scan_status_->setText(status);
    });
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

void SmcLabScreen::call_python(const QString& script, const QStringList& args,
                               const QByteArray& stdin_data,
                               std::function<void(const QJsonObject&)> on_json) {
    QPointer<SmcLabScreen> self(this);
    python::PythonRunner::instance().run(
        script, args,
        [self, on_json](python::PythonResult result) {
            if (!self)
                return;
            if (!result.success) {
                self->set_status(tr("Python error: %1").arg(result.error.left(200)));
                return;
            }
            const QJsonDocument doc =
                QJsonDocument::fromJson(python::extract_json(result.output).toUtf8());
            if (!doc.isObject()) {
                self->set_status(tr("Invalid JSON: %1").arg(result.output.left(120)));
                return;
            }
            const QJsonObject object = doc.object();
            if (object.contains(QStringLiteral("error"))) {
                self->set_status(object.value(QStringLiteral("error")).toString());
                return;
            }
            on_json(object);
        },
        {}, stdin_data);
}

QString SmcLabScreen::journal_path() const {
    return AppPaths::root() + QStringLiteral("/journal.db");
}

void SmcLabScreen::set_status(const QString& text) {
    if (status_label_)
        status_label_->setText(text);
}

} // namespace fincept::screens
