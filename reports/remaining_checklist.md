# Чек-лист перед сдачей (актуально на 17.12.2026)

> История ранних этапов и замеров — в `docs/open_data_sources.md`,
> `HANDOVER.md`, `notes/peer_projects_review.md` (локально). Этот файл —
> короткий список того, что реально осталось.

## 1. Сделано и проверено

- [x] **Данные:** Commons 18,9 ГБ / 151 024 555 строк → 1 932 501 кандидат
      (41 МБ Parquet+ZSTD) → 304 288 → 24 569 скачано → **2 122 фото / 124
      бренда** после OCR-гейта; OFF 12,93 ГБ → 2 820 записей → **1 293** в
      curated; итог **3 415 фото / 124 класса**, сплиты train 2 394 / val 505
      / test 516 (pHash-кластеры).
- [x] **Код ETL:** `etl/00..06`, `common.py`, `spark_session.py`; реальные
      прогоны, артефакты `data/staged`, `data/curated` (gitignored).
- [x] **Обучение:** EfficientNet-B0 @224px (pretrain 905 с, finetune 2 384 с):
      top-1 0,5156, top-5 0,6680, macro-F1 0,4041 (119 классов); CLIP
      zero-shot 0,4707; 38 чистых брендов 0,5973; артефакты `models/final/`,
      метрики `data/metrics/`.
- [x] **Визуализации:** 18 PNG в `reports/figures/` (`analysis/dashboards.py`,
      `tools/cloud/make_examples_cls.py`); 10 встроены в `report.docx`.
- [x] **Отчёт:** `reports/report.md` → `reports/report.docx` (исправлены
      устаревшие цифры и ссылки, добавлены `printSchema()`, рисунки, глава
      о затратах).
- [x] **Презентация:** `reports/presentation.pptx` — 7 слайдов с реальными
      цифрами и 4 графиками.
- [x] **README:** переписан под фактическое состояние, команды воспроизведения
      сверены со скриптами.
- [x] **Затраты:** `analysis/cost_estimate.md` (тарифы, 3 сценария),
      `analysis/cost_report.md` (факт 0 ₽ в Yandex Cloud, реестр ресурсов,
      чеклист уборки).
- [x] **Архивы:** `dist/brand_monitoring_dataset_v2.tar.gz`,
      `dist/brand_monitoring_artifacts.tar.gz` (обновить после пересборки
      отчёта/презентации).
- [x] **GitHub:** https://github.com/vikalinet/open_brands_bigdata.

## 2. Осталось сделать

### Блокеры сдачи

- [ ] **ФИО и группа:** подставить вместо «Фамилия Имя» / «группа №___» в
      `README.md`, `reports/report.md`, `tools/brands/make_presentation.py`
      и пересобрать DOCX/PPTX; переименовать отчёт в
      `Фамилия_Имя_BigData_Распознавание_брендов.docx`.
- [ ] **Яндекс Диск:** создать папку «Проект_№Группы», положить отчёт
      Word/PDF и презентацию, проверить доступ по ссылке.
- [ ] **LMS:** прикрепить отчёт и ссылки (GitHub, Я.Диск; облачные ссылки —
      если появятся).
- [ ] **Git:** закоммитить правки и запушить `main` в origin (локально на 1
      коммит впереди origin и есть незакоммиченные изменения).

### Опционально — если есть аккаунт Yandex Cloud

- [ ] каталог, `sa-storage` (`storage.editor`) + ключи, бакет
      `bm-<фамилия>-artifacts`, запустить `tools/cloud/upload_artifacts.py`;
- [ ] проект DataSphere, загрузить 4 ноутбука, прогнать 01 и 04;
- [ ] скриншоты структуры бакета, DataSphere, расходов; заполнить ссылки в
      `reports/report.md` §6.1, `analysis/cost_report.md`,
      `reports/README_ARCHIVE.md`;
- [ ] обновить формулировки «облако не создавалось» в отчёте, презентации,
      README, `cost_report.md`; пересобрать DOCX/PPTX/архивы;
- [ ] после сдачи остановить ячейки DataSphere (бакет можно оставить —
      ~660 МБ в пределах бесплатного 1 ГБ).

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
- [ ] `presentation.pptx` — 7 слайдов, без «Фамилия Имя» и старых 24,5 мин;
- [ ] `git status` не содержит секретов/`data/`/`models/`/`dist/`;
- [ ] ссылки GitHub/Я.Диск открываются в режиме инкогнито.
