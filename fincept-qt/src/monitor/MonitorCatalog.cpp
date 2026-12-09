#include "monitor/MonitorCatalog.h"

#include <QVariantList>

namespace fincept::monitor {

void MonitorCatalog::update(const QVariantMap& payload) {
    QStringList order;
    QHash<QString, QString> categories;
    const QVariantList rows = payload.value(QStringLiteral("symbols")).toList();
    order.reserve(rows.size());
    for (const QVariant& value : rows) {
        const QVariantMap row = value.toMap();
        const QString name = row.value(QStringLiteral("name")).toString();
        if (name.isEmpty())
            continue;
        order << name;
        categories.insert(name, row.value(QStringLiteral("category")).toString());
    }
    order_ = order;
    categories_ = categories;
    as_of_ = payload.value(QStringLiteral("as_of")).toString();
}

void MonitorCatalog::clear() {
    order_.clear();
    categories_.clear();
    as_of_.clear();
}

} // namespace fincept::monitor
