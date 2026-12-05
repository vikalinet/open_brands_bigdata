# tools/brands — проверенный пайплайн сбора

Сюда переносится содержимое `D:\projects\Logo\tools\brands` (работающий код
из предыдущих итераций — не переписывать с нуля):

- `collect_v2.py` — сборщик: поиск `intitle:"Бренд"`, deny-правила, фильтр
  лицензий, дедуп SHA-256, OCR-гейт;
- `brand_filters.py` — 114 брендов: паттерны, deny-списки, OCR-слова;
- `faces.py` + `face_detection_yunet.onnx` — детекция крупных лиц (YuNet);
- `verify_brand_text.py`, `ocr_audit.py` — OCR-проверки;
- `validate_photo_dataset.py` — валидация фото/лицензий/типа;
- `make_contact_sheet.py`, `make_examples.py` — визуальные примеры;
- `package_dataset.py` — упаковка в ZIP.

Команда копирования (PowerShell):

```powershell
Copy-Item -Recurse D:\projects\Logo\tools\brands\* D:\projects\Logo\brand-monitoring\tools\brands\
```

Изменения при переносе:

1. фильтр лицензий переключить на политику `config/settings.yaml`
   (`license.mode`: strict по умолчанию);
2. выход сбора писать в зоны `raw/candidates` + `staged/candidates_meta`,
   а не в `data/` проекта;
3. `collect_v2.py` вызвать из `etl/03_download_candidates.py` как библиотеку.
