#include "screens/smc/SmcLabScreen.h"

#include "datahub/DataHub.h"

#include <QAbstractItemView>
#include <QComboBox>
#include <QHBoxLayout>
#include <QHeaderView>
#include <QLabel>
#include <QPushButton>
#include <QStringList>
#include <QTableWidget>
#include <QTableWidgetItem>
#include <QTimer>
#include <QVBoxLayout>
#include <QVariantList>
#include <QVariantMap>

namespace fincept::screens {

namespace {
QString num(double v) {
    return QString::number(v, 'f', 5);
}
} // namespace

SmcLabScreen::SmcLabScreen(QWidget* parent) : QWidget(parent) {
    build_ui();
    subscribe_topics();

    connect(symbol_box_, &QComboBox::currentTextChanged, this, &SmcLabScreen::request_data);
    connect(timeframe_box_, &QComboBox::currentTextChanged, this, &SmcLabScreen::request_data);

    timer_ = new QTimer(this);
    timer_->setInterval(2000);
    connect(timer_, &QTimer::timeout, this, &SmcLabScreen::refresh);
    timer_->start();

    request_data();
}

void SmcLabScreen::build_ui() {
    auto* root = new QVBoxLayout(this);
    root->setContentsMargins(8, 8, 8, 8);
    root->setSpacing(6);

    auto* bar = new QHBoxLayout;
    bar->addWidget(new QLabel(tr("Symbol"), this));
    symbol_box_ = new QComboBox(this);
    symbol_box_->addItems({"EURUSD", "GBPUSD", "USDJPY", "XAUUSD", "NAS100", "US30"});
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
    bias_label_ = new QLabel(tr("Bias: —"), this);
    verdict_label_ = new QLabel(tr("Verdict: —"), this);
    bar->addWidget(bias_label_);
    bar->addWidget(verdict_label_);
    root->addLayout(bar);

    structure_table_ = new QTableWidget(this);
    structure_table_->setColumnCount(4);
    structure_table_->setHorizontalHeaderLabels({tr("Kind"), tr("Direction"), tr("Index"), tr("Level")});
    structure_table_->horizontalHeader()->setStretchLastSection(true);
    structure_table_->setEditTriggers(QAbstractItemView::NoEditTriggers);
    structure_table_->setSelectionBehavior(QAbstractItemView::SelectRows);
    root->addWidget(structure_table_, 1);

    zones_table_ = new QTableWidget(this);
    zones_table_->setColumnCount(5);
    zones_table_->setHorizontalHeaderLabels(
        {tr("Kind"), tr("Direction"), tr("Low"), tr("High"), tr("Mitigated")});
    zones_table_->horizontalHeader()->setStretchLastSection(true);
    zones_table_->setEditTriggers(QAbstractItemView::NoEditTriggers);
    zones_table_->setSelectionBehavior(QAbstractItemView::SelectRows);
    root->addWidget(zones_table_, 1);
}

void SmcLabScreen::subscribe_topics() {
    auto& hub = datahub::DataHub::instance();
    hub.subscribe_pattern(this, "smc:analysis:*",
                          [this](const QString&, const QVariant&) { refresh(); });
    hub.subscribe_pattern(this, "smc:mtf:*",
                          [this](const QString&, const QVariant&) { refresh(); });
    hub.subscribe_pattern_errors(this, "smc:*",
                                 [this](const QString& topic, const QString& error) {
                                     if (topic.contains(symbol_box_->currentText()))
                                         verdict_label_->setText(tr("Verdict: error — %1").arg(error));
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

    const QVariantMap analysis =
        hub.peek_raw(QStringLiteral("smc:analysis:%1:%2").arg(symbol, timeframe)).toMap();
    if (analysis.isEmpty()) {
        verdict_label_->setText(tr("Verdict: pending analysis"));
        structure_table_->setRowCount(0);
        zones_table_->setRowCount(0);
    } else {
        fill_structure(analysis);
        fill_zones(analysis);
    }

    const QVariantMap mtf = hub.peek_raw(QStringLiteral("smc:mtf:%1").arg(symbol)).toMap();
    if (!mtf.isEmpty()) {
        bias_label_->setText(tr("Bias: %1 (%2% aligned)")
                                 .arg(mtf.value("bias").toString())
                                 .arg(qRound(mtf.value("alignment").toDouble() * 100.0)));
        verdict_label_->setText(tr("MTF: %1 / confirm %2")
                                    .arg(mtf.value("verdict").toString(),
                                         mtf.value("confirm_timeframe").toString()));
    }
}

void SmcLabScreen::fill_structure(const QVariantMap& analysis) {
    const QVariantList rows = analysis.value("structure").toList();
    structure_table_->setRowCount(rows.size());
    for (int i = 0; i < rows.size(); ++i) {
        const QVariantMap row = rows.at(i).toMap();
        structure_table_->setItem(i, 0, new QTableWidgetItem(row.value("kind").toString()));
        structure_table_->setItem(i, 1, new QTableWidgetItem(row.value("direction").toString()));
        structure_table_->setItem(i, 2, new QTableWidgetItem(QString::number(row.value("index").toInt())));
        structure_table_->setItem(i, 3, new QTableWidgetItem(num(row.value("level").toDouble())));
    }
}

void SmcLabScreen::fill_zones(const QVariantMap& analysis) {
    QVariantList zones = analysis.value("order_blocks").toList();
    zones += analysis.value("fvgs").toList();

    zones_table_->setRowCount(zones.size());
    for (int i = 0; i < zones.size(); ++i) {
        const QVariantMap zone = zones.at(i).toMap();
        zones_table_->setItem(i, 0, new QTableWidgetItem(zone.value("kind").toString()));
        zones_table_->setItem(i, 1, new QTableWidgetItem(zone.value("direction").toString()));
        zones_table_->setItem(i, 2, new QTableWidgetItem(num(zone.value("low").toDouble())));
        zones_table_->setItem(i, 3, new QTableWidgetItem(num(zone.value("high").toDouble())));
        zones_table_->setItem(i, 4,
                              new QTableWidgetItem(zone.value("mitigated").toBool() ? tr("yes") : tr("no")));
    }
}

} // namespace fincept::screens
