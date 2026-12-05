#!/usr/bin/env python3
"""Упаковка датасета и скриптов в ZIP.

В архив попадает:
  - финальный датасет data/african_brands_ocr (фото + metadata_licenses.csv);
  - рабочие скрипты tools/brands (кроме одноразовых _probe*);
  - контактный лист;
  - README.txt с описанием, лицензиями и ограничениями.

Запуск:  python tools/brands/package_dataset.py
"""

import os
import sys
import zipfile
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(ROOT, "data", "african_brands_ocr")
SCRIPTS = os.path.join(ROOT, "tools", "brands")
EXAMPLES = os.path.join(ROOT, "data", "african_brands_examples")
OUT = os.path.join(ROOT, f"african_brands_dataset_{date.today():%Y-%m-%d}.zip")

SKIP_SCRIPTS = ("_probe", "__pycache__", ".pyc")

README = """Датасет фотографий африканских брендов
Собран {today}

ЧТО ВНУТРИ

  examples/                   ПРИМЕРЫ — начните отсюда
    sheet_1.png ... sheet_5.png   контактные листы, по 10 брендов на страницу
    photos/                       по 2 фото на бренд (1024 px, подписаны
                                  именем бренда через "__")
    index.txt                     бренд | файл | лицензия | OCR | текст на фото
  data/                       полный датасет: фотографии по папкам брендов
        metadata_licenses.csv атрибуция: бренд, язык, файл, источник,
                              лицензия, автор, ссылка, ширина, высота
        african_brands_names.csv      названия и языки брендов
        african_brands_verification.csv  статусы проверки брендов
  scripts/                    скрипты сбора и проверки

ПРИМЕРЫ

  Листы sheet_*.png — быстрый визуальный обзор: слева название бренда,
  справа его фото, под каждым — лицензия. Этого достаточно, чтобы оценить
  качество датасета за пару минут.

  index.txt — то же самое текстом. Колонка OCR: OK означает, что название
  бренда распозналось с самой картинки; NO-OCR — что OCR ничего не нашёл
  (например, логотип есть, но не читается). Таких файла два из семидесяти
  шести, они оставлены и помечены честно.

  Фото в examples/photos — уменьшенные копии (длинная сторона 1024 px) для
  показа. Работать нужно с data/: там оригиналы в исходном разрешении.

ИСТОЧНИКИ

  Wikimedia Commons API и Openverse API. Только файлы с машиночитаемой
  лицензией, разрешающей коммерческое использование.

ЛИЦЕНЗИИ

  Разрешены: Public Domain, CC0, CC BY, CC BY-SA.
  Отсекаются: любая лицензия с NC (non-commercial) или ND (no derivatives).

  ВАЖНО: CC BY-SA означает share-alike. Производные материалы формально
  нужно распространять под той же лицензией. При публикации датасета или
  модели, обученной на нём, проверьте совместимость с юристом.

  Товарные знаки лицензией не покрываются: права на названия и логотипы
  остаются у владельцев. Датасет предназначен для исследований.

  Атрибуция обязательна для CC BY и CC BY-SA. Колонка Author в CSV — автор,
  Source_URL ведёт на страницу файла с полными условиями.

КАК СОБРАНО

  Кандидат проходит пять фильтров, иначе не сохраняется:

  1. Метаданные: поиск вида intitle:"Бренд" плюс подсказка по стране;
     название, описание и категории файла должны указывать на бренд.
  2. deny-списки: омонимы и чужие компании (Engen = немецкий город,
     MTN = mountain, FNB = бортовые номера самолётов, ShopRite = сеть США).
  3. Лицензия и разрешение: не меньше 300 px по короткой стороне.
  4. Дедупликация по SHA-256 и по id объекта Openverse; отсекаются фото
     с крупными лицами.
  5. OCR-гейт: RapidOCR распознаёт текст на самой картинке, и название
     бренда должно там читаться. Это главный фильтр против «левых» фото.

ЗАПУСК С КРАСНОГО ЛИСТА

  pip install requests pillow numpy opencv-python rapidocr-onnxruntime

  python scripts/collect_v2.py --brands Shoprite --limit 10   # один бренд
  python scripts/collect_v2.py --limit 15                     # все бренды
  python scripts/make_examples.py              # примеры + листы для показа
  python scripts/make_contact_sheet.py         # полный лист всего датасета
  python scripts/ocr_audit.py                  # OCR-проверка всего датасета

  Скрипты ищут данные относительно корня проекта (два уровня от scripts/),
  поэтому распакуйте архив целиком и запускайте из его корня.
  Флаг --no-ocr отключает OCR-гейт (фото станет заметно больше, но
  вернётся шлак). Модель для детекции лиц лежит рядом: faces.py.

ОГРАНИЧЕНИЯ — ПРОЧИТАЙТЕ ПЕРЕД ИСПОЛЬЗОВАНИЕМ

  - OCR-гейт проверяет наличие НАЗВАНИЯ на фото. Это не детекция логотипа
    и не рамка: bbox в датасете нет, только метка изображения.
  - Название может быть не вывеской, а мелким текстом (логотип на модеме,
    надпись на конверте). Для детекции уличных вывесок такие примеры слабые.
  - Один объект может повторяться: несколько ракурсов одного здания дают
      несколько файлов. SHA-256 разные кадры не объединяет — при делении на
      сплиты это утечка между train и test. Делите по объектам вручную или
      добавьте перцептивный хеш.
  - Покрытие очень неровное: у лидеров 20-30 фото, у большинства 1-3;
    61 из 114 брендов каталога не дали ни одного фото с читаемой вывеской
    под свободной лицензией.
  - Релевантность проверена OCR: старые примеры (76 файлов) — 74 с
    подтверждённым брендом, 2 помечены NO-OCR. Новые фото проходят
    OCR-гейт при сборе.
"""


def main():
    if not os.path.isdir(DATA):
        sys.exit(f"нет датасета: {DATA}")

    n_files = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        # данные
        for folder, _, files in os.walk(DATA):
            for name in sorted(files):
                full = os.path.join(folder, name)
                rel = os.path.relpath(full, DATA)
                zf.write(full, os.path.join("african_brands_dataset", "data", rel))
                n_files += 1
            if n_files % 50 == 0:
                print(f"данные: {n_files}", flush=True)

        # таблицы названий и проверки брендов
        for name in ("african_brands_names.csv", "african_brands_verification.csv"):
            path = os.path.join(ROOT, "data", name)
            if os.path.isfile(path):
                zf.write(path, os.path.join("african_brands_dataset", "data", name))
                n_files += 1

        # скрипты
        n_scripts = 0
        for name in sorted(os.listdir(SCRIPTS)):
            if any(s in name for s in SKIP_SCRIPTS):
                continue
            zf.write(
                os.path.join(SCRIPTS, name),
                os.path.join("african_brands_dataset", "scripts", name),
            )
            n_scripts += 1

        # примеры: листы + уменьшенные фото + index.txt
        n_examples = 0
        if os.path.isdir(EXAMPLES):
            for folder, _, files in os.walk(EXAMPLES):
                for name in sorted(files):
                    full = os.path.join(folder, name)
                    rel = os.path.relpath(full, EXAMPLES)
                    zf.write(
                        full,
                        os.path.join("african_brands_dataset", "examples", rel),
                    )
                    n_examples += 1
        else:
            print(f"внимание: нет папки примеров {EXAMPLES}")

        # README
        zf.writestr(
            os.path.join("african_brands_dataset", "README.txt"),
            README.format(today=date.today().strftime("%Y-%m-%d")),
        )

    size = os.path.getsize(OUT) / 1048576
    print(f"\nготово: {OUT}")
    print(f"файлов данных: {n_files} | скриптов: {n_scripts} | примеров: {n_examples}")
    print(f"размер архива: {size:.0f} MB")


if __name__ == "__main__":
    main()
