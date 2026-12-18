# Чек-лист перед сдачей (актуально на 18.12.2026)

> История ранних этапов и замеров — в `docs/open_data_sources.md`,
> `HANDOVER.md`, `reports/audit_checklist.md`. Этот файл — короткий список
> того, что реально осталось.

## 1. Сделано и проверено

- [x] **Данные:** Commons 18,9 ГБ / 151 024 555 строк → 1 932 501 кандидат
      (41 МБ Parquet+ZSTD) → 304 288 → 24 569 скачано → **2 122 фото / 124
      бренда** после OCR-гейта; OFF 12,93 ГБ → 2 820 записей → **1 293** в
      curated; итог **3 415 строк / 124 класса**, сплиты train 2 394 / val 505
      / test 516 (pHash-кластеры).
- [x] **Код ETL:** `etl/00..06`, `common.py`, `spark_session.py`; реальные
      прогоны, артефакты `data/staged`, `data/curated` (gitignored).
- [x] **Обучение:** EfficientNet-B0 @224px (pretrain 905 с, finetune 2 384 с):
      top-1 0,5156, top-5 0,6680, macro-F1 0,4041 (119 классов); CLIP
      zero-shot 0,4707; 38 чистых брендов 0,5973; артефакты `models/final/`,
      метрики `data/metrics/`.
- [x] **Визуализации:** 18 PNG в `reports/figures/`; 10 встроены в `report.docx`.
- [x] **Отчёт:** `reports/report.md` → `reports/report.docx` (реальные
      `printSchema()`, рисунки, исправлены числа и `.cache()` в 05/06).
- [x] **Презентация:** `reports/presentation.pptx` — 7 слайдов, 4 графика.
- [x] **README:** фактические цифры и команды воспроизведения.
- [x] **Ноутбуки:** 4 файла в `notebooks/`; 01, 02, 04 проверены локально на
      реальном S3 (0 ₽): 01 — 3 415 строк / 124 бренда / 850 commercial_ok /
      17 отраслей; 02 — Spark 4.0.1 + S3A, агрегация и запись; 04 — метрики
      0,5156 / CLIP 0,4707. В DataSphere пока не загружены и не запущены.
- [x] **Yandex Cloud — подготовлено:**
      каталог `kalinina-victoria` (`b1gb8escnm3kdgvh0815`);
      сервисный аккаунт `vikalinet-sa-storage` (роль `storage.editor`) +
      статический ключ в локальном `.env`;
      бакет **`bm-kalinina-artifacts`** — 3 746 файлов, 639,78 МБ
      (`curated/`, `staged/`, `models/final/`, `metrics/`, `reports/figures/`),
      хранение 0 ₽/мес;
      проект DataSphere **`brand-monitoring`** (`bt1duubncebofrd82mab`) создан,
      3 секрета добавлены, JupyterLab неактивен.
- [x] **Затраты:** расчёт по тарифам и фактические расходы ведутся в
      `reports/report.md` §6.2 (обновить факт после прогона).
- [x] **Архивы:** `dist/brand_monitoring_dataset_v2.tar.gz`,
      `dist/brand_monitoring_artifacts.tar.gz` (пересобрать после финальных
      правок отчёта/презентации).
- [x] **GitHub:** https://github.com/vikalinet/open_brands_bigdata; локально
      `main` впереди `origin/main` на 3 коммита (push впереди).

## 2. Осталось сделать

### Ближайший шаг — облачный прогон DataSphere (~5–9 ₽)

- [ ] Открыть `brand-monitoring` → JupyterLab (CPU **c1.4**, без GPU),
      загрузить свежие 4 ноутбука из `notebooks/`;
- [ ] выполнить `01_storage_s3.ipynb`, `04_eval_report.ipynb`,
      `02_processing_spark.ipynb` (в этом порядке); `03_train_gpu.ipynb`
      **не запускать**;
- [ ] сохранить каждый (Ctrl+S), сделать скриншоты вывода;
- [ ] нажать **«Остановить JupyterLab и ВМ»**, убедиться: статус
      «Неактивный», «Нет активных конфигураций».

### После прогона

- [ ] обновить `reports/report.md` §6.1–6.3 (ссылки на бакет и DataSphere,
      фактические расходы, скриншоты, убрать «не создавался»), пересобрать
      `reports/report.docx`;
- [ ] обновить `reports/report.md` §6.1–6.3 (реестр ресурсов, расходы,
      ссылки), `README.md` §9–10, `reports/README_ARCHIVE.md`, при
      необходимости `reports/presentation.pptx`;
- [ ] пересобрать `dist/brand_monitoring_artifacts.tar.gz`;
- [ ] **ФИО и группа:** заменить «Фамилия Имя» / «группа №___» в `README.md`,
      `reports/report.md`, `config/settings.yaml`,
      `tools/brands/make_presentation.py`; пересобрать DOCX/PPTX; переименовать
      отчёт в `Фамилия_Имя_BigData_Распознавание_брендов.docx`;
- [ ] **Яндекс Диск:** папка «Проект_№Группы» (отчёт Word/PDF, презентация,
      архивы), проверить доступ по ссылке;
- [ ] **Git:** коммит и push `main` в origin;
- [ ] **LMS:** прикрепить отчёт и ссылки;
- [ ] после сдачи отозвать статический ключ `vikalinet-sa-storage`
      (бакет 640 МБ можно оставить — 0 ₽/мес).

## 3. Сборка артефактов (после правок)

```bash
python tools/brands/md_to_docx.py reports/report.md reports/report.docx
python tools/brands/make_presentation.py
# затем пересобрать dist/brand_monitoring_artifacts.tar.gz:
# models/final, data/metrics, reports/figures, reports/report.md,
# reports/report.docx, reports/presentation.pptx, reports/README_ARCHIVE.md
```

## 4. Проверка перед отправкой

- [ ] `report.docx` открывается, содержит 10 рисунков и актуальные цифры;
- [ ] `presentation.pptx` — 7 слайдов, без «Фамилия Имя» и старых чисел;
- [ ] `git status` не содержит секретов/`data/`/`models/`/`dist/`;
- [ ] ссылки GitHub/Я.Диск/DataSphere открываются в режиме инкогнито.
