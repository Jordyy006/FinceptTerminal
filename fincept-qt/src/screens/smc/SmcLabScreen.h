#pragma once
// SmcLabScreen — SMC Intelligence Lab.
//
// Reads the read-only MT5 producer topics:
//   smc:candle:<SYMBOL>:<TF>    raw normalized candles
//   smc:analysis:<SYMBOL>:<TF>  structure / order blocks / FVGs / liquidity
//   smc:mtf:<SYMBOL>            multi-timeframe confluence verdict

#include <QVariant>
#include <QWidget>

class QComboBox;
class QLabel;
class QTableWidget;
class QTimer;

namespace fincept::screens {

class SmcLabScreen : public QWidget {
    Q_OBJECT
  public:
    explicit SmcLabScreen(QWidget* parent = nullptr);

  private slots:
    void request_data();
    void refresh();

  private:
    void build_ui();
    void subscribe_topics();
    void fill_structure(const QVariantMap& analysis);
    void fill_zones(const QVariantMap& analysis);

    QComboBox* symbol_box_ = nullptr;
    QComboBox* timeframe_box_ = nullptr;
    QLabel* verdict_label_ = nullptr;
    QLabel* bias_label_ = nullptr;
    QTableWidget* structure_table_ = nullptr;
    QTableWidget* zones_table_ = nullptr;
    QTimer* timer_ = nullptr;
};

} // namespace fincept::screens
