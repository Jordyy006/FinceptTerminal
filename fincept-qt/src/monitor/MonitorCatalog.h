#pragma once
// MonitorCatalog - the MT5 instrument catalog consumed from DataHub
// `mt5:symbols`, with the category already resolved by mt5_provider.

#include <QHash>
#include <QString>
#include <QStringList>
#include <QVariantMap>

namespace fincept::monitor {

class MonitorCatalog {
  public:
    void update(const QVariantMap& payload);
    void clear();

    bool empty() const { return order_.isEmpty(); }
    int count() const { return static_cast<int>(order_.size()); }
    QString asOf() const { return as_of_; }
    bool contains(const QString& symbol) const { return categories_.contains(symbol); }
    QString category(const QString& symbol) const { return categories_.value(symbol); }
    QStringList symbols() const { return order_; }

  private:
    QStringList order_;
    QHash<QString, QString> categories_;
    QString as_of_;
};

} // namespace fincept::monitor
