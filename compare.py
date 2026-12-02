
import csv
import argparse
from pathlib import Path
from decimal import Decimal, InvalidOperation


def read_csv(filename):
    """Читает CSV и сохраняет исходные строки для проверки."""
    with open(filename, "r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file, delimiter=";")
        rows = []

        for line_number, row in enumerate(reader, start=2):
            clean_row = {
                key.strip(): (value or "").strip()
                for key, value in row.items()
                if key is not None
            }
            clean_row["_line"] = line_number
            clean_row["_source"] = ";".join(
                clean_row.get(key, "")
                for key in reader.fieldnames
            )
            clean_row["_article"] = clean_row.get("article", "").strip().upper()
            rows.append(clean_row)

        return rows


def number(value):
    """Преобразует значение в число."""
    if value == "":
        return None
    try:
        return Decimal(value.replace(",", "."))
    except InvalidOperation:
        return None



def fmt(value):
    if value is None:
        return "не определено"

    result = format(value, "f")

    if "." in result:
        result = result.rstrip("0").rstrip(".")

    return result




def inspect_duplicates(rows, source_name, review):
    """Удаляет одинаковые дубли, конфликтующие отправляет на проверку."""
    grouped = {}

    for row in rows:
        article = row["_article"]

        if not article:
            review.append({
                "Артикул": "не указан",
                "Источник": source_name,
                "Строка": row["_line"],
                "Причина": "Пустой артикул",
                "Исходная строка": row["_source"]
            })
            continue

        grouped.setdefault(article, []).append(row)

    result = {}

    for article, group in grouped.items():
        signatures = set()

        for row in group:
            signature = tuple(sorted(
                (
                    key,
                    value.strip().upper() if key == "article"
                    else value.strip()
                )
                for key, value in row.items()
                if not key.startswith("_")
            ))
            signatures.add(signature)

        if len(signatures) == 1:
            result[article] = group[0]

            if len(group) > 1:
                review.append({
                    "Артикул": article,
                    "Источник": source_name,
                    "Строка": ", ".join(str(r["_line"]) for r in group),
                    "Причина": f"Одинаковый дубль: учтён один раз ({len(group)} строки)",
                    "Исходная строка": " | ".join(r["_source"] for r in group)
                })

        else:
            for row in group:
                review.append({
                    "Артикул": article,
                    "Источник": source_name,
                    "Строка": row["_line"],
                    "Причина": "Конфликтующий дубль: требуется ручная проверка",
                    "Исходная строка": row["_source"]
                })

    return result


def save_csv(filename, rows, columns):
    with open(filename, "w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=columns,
            delimiter=";"
        )
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(
        description="Сравнение текущего каталога и прайса поставщика"
    )
    parser.add_argument("catalog", nargs="?", default="catalog.csv")
    parser.add_argument("price", nargs="?", default="price.csv")
    args = parser.parse_args()

    review = []
    report = []

    catalog_rows = read_csv(args.catalog)
    price_rows = read_csv(args.price)

    catalog = inspect_duplicates(catalog_rows, "Текущий каталог", review)
    price = inspect_duplicates(price_rows, "Прайс поставщика", review)

    # Проверяем текущий каталог
    valid_catalog = {}

    for article, row in catalog.items():
        price_value = number(row.get("price", ""))
        stock_value = number(row.get("stock", ""))

        if price_value is None or stock_value is None:
            review.append({
                "Артикул": article,
                "Источник": "Текущий каталог",
                "Строка": row["_line"],
                "Причина": "Некорректная или пустая цена/остаток",
                "Исходная строка": row["_source"]
            })
            continue

        valid_catalog[article] = {
            "price": price_value,
            "stock": stock_value
        }

    # Проверяем прайс и переводим упаковки в штуки
    valid_price = {}

    for article, row in price.items():
        package_price = number(row.get("package_price", ""))
        pieces = number(row.get("pieces_per_package", ""))
        packages = number(row.get("packages_stock", ""))

        if package_price is None:
            review.append({
                "Артикул": article,
                "Источник": "Прайс поставщика",
                "Строка": row["_line"],
                "Причина": "Пустая или некорректная цена упаковки",
                "Исходная строка": row["_source"]
            })

        if pieces is None or pieces <= 0:
            review.append({
                "Артикул": article,
                "Источник": "Прайс поставщика",
                "Строка": row["_line"],
                "Причина": "Нулевое или некорректное количество штук в упаковке",
                "Исходная строка": row["_source"]
            })

        if packages is None or packages < 0:
            review.append({
                "Артикул": article,
                "Источник": "Прайс поставщика",
                "Строка": row["_line"],
                "Причина": "Некорректный остаток упаковок",
                "Исходная строка": row["_source"]
            })

        unit_price = (
            package_price / pieces
            if package_price is not None and pieces is not None and pieces > 0
            else None
        )
        unit_stock = (
            packages * pieces
            if packages is not None and pieces is not None
            and pieces > 0 and packages >= 0
            else None
        )

        valid_price[article] = {
            "name": row.get("name", ""),
            "price": unit_price,
            "stock": unit_stock,
            "source": row["_source"],
            "line": row["_line"]
        }

    # Сравниваем товары
    for article, new in valid_price.items():
        if article not in valid_catalog:
            statuses = ["Новая позиция"]
            if new["price"] is None or new["stock"] is None:
                statuses.append("Требует проверки")
            if new["stock"] == 0:
                statuses.append("Недоступен для публикации")

            report.append({
                "Артикул": article,
                "Название": new["name"],
                "Старая цена": "—",
                "Новая цена за штуку": fmt(new["price"]),
                "Старый остаток": "—",
                "Новый остаток, шт.": fmt(new["stock"]),
                "Результат": "; ".join(statuses),
                "Исходная строка": new["source"]
            })
            continue

        old = valid_catalog[article]
        statuses = []

        if new["price"] is None:
            statuses.append("Цена требует проверки")
        elif new["price"] != old["price"]:
            statuses.append("Изменение цены")
        if new["stock"] is None:
            statuses.append("Остаток требует проверки")
        elif new["stock"] != old["stock"]:
            statuses.append("Изменение наличия")

        if not statuses:
            statuses.append("Без изменений")

        if new["stock"] == 0:
            statuses.append("Недоступен для публикации")

        report.append({
            "Артикул": article,
            "Название": new["name"],
            "Старая цена": fmt(old["price"]),
            "Новая цена за штуку": fmt(new["price"]),
            "Старый остаток": fmt(old["stock"]),
            "Новый остаток, шт.": fmt(new["stock"]),
            "Результат": "; ".join(statuses),
            "Исходная строка": new["source"]
        })

    # Товары из старого каталога, которых нет в прайсе
        # Добавляем конфликтующие товары в основной отчёт
    conflict_articles = sorted({
        r["Артикул"] for r in review
        if r["Источник"] == "Прайс поставщика"
        and "Конфликтующий дубль" in r["Причина"]
    })

    for article in conflict_articles:
        if article not in valid_catalog:
            continue

        old = valid_catalog[article]

        conflict_rows = [
            r for r in review
            if r["Артикул"] == article
            and r["Источник"] == "Прайс поставщика"
            and "Конфликтующий дубль" in r["Причина"]
        ]

        source_fields = conflict_rows[0]["Исходная строка"].split(";")
        name = source_fields[1] if len(source_fields) > 1 else ""

        report.append({
            "Артикул": article,
            "Название": name,
            "Старая цена": fmt(old["price"]),
            "Новая цена за штуку": "не определено",
            "Старый остаток": fmt(old["stock"]),
            "Новый остаток, шт.": "не определено",
            "Результат": "Конфликтующий дубль — требуется ручная проверка",
            "Исходная строка": " | ".join(
                r["Исходная строка"] for r in conflict_rows
            )
        })
    # Товары из старого каталога, которых нет в прайсе
    for article, old in valid_catalog.items():
        if article not in price:
            conflict = any(
                r["Артикул"] == article
                and r["Источник"] == "Прайс поставщика"
                and "Конфликтующий дубль" in r["Причина"]
                for r in review
            )

            if conflict:
                continue

            report.append({
                "Артикул": article,
                "Название": "",
                "Старая цена": fmt(old["price"]),
                "Новая цена за штуку": "—",
                "Старый остаток": fmt(old["stock"]),
                "Новый остаток, шт.": "—",
                "Результат": "Отсутствует в новом прайсе",
                "Исходная строка": ""
            })

    report_columns = [
        "Артикул", "Название", "Старая цена",
        "Новая цена за штуку", "Старый остаток",
        "Новый остаток, шт.", "Результат", "Исходная строка"
    ]

    review_columns = [
        "Артикул", "Источник", "Строка",
        "Причина", "Исходная строка"
    ]

    save_csv("comparison_report.csv", report, report_columns)
    save_csv("review_report.csv", review, review_columns)

    print("\nСРАВНЕНИЕ ЗАВЕРШЕНО")
    print(f"Товаров в отчёте: {len(report)}")
    print(f"Строк на проверку: {len(review)}")
    print("\nСозданы файлы:")
    print("- comparison_report.csv — результаты сравнения")
    print("- review_report.csv — ошибки и спорные строки")


if __name__ == "__main__":
    main()
