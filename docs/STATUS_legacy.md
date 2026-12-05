# Датасет африканских брендов — статус

Обновлено: 2026-11-23. Рабочая папка: `D:\projects\Logo`.

## Что на диске

```
Logo\
├── tools\brands\                    скрипты сбора и проверки
│   ├── collect_v2.py                сборщик: поиск, фильтры, OCR-гейт
│   ├── brand_filters.py             114 брендов: паттерны, deny, OCR, языки
│   ├── faces.py                     детекция крупных лиц (YuNet)
│   ├── face_detection_yunet.onnx    модель (SHA-256 сверен с opencv_zoo)
│   ├── verify_brand_text.py         OCR-проверка одного датасета
│   ├── ocr_audit.py                 OCR-аудит всего датасета
│   ├── make_examples.py             примеры: листы + превью + index.txt
│   ├── make_contact_sheet.py        контактный лист
│   ├── validate_brand_names.py      проверка датасета названий
│   ├── validate_photo_dataset.py    проверка фото: файлы, лицензии, тип
│   ├── package_dataset.py           упаковка в ZIP
│   └── estimate_counts.py, estimate_v2.py, african_brands_collector.py
├── data\
│   ├── african_brands_ocr\          433 фото, 53 бренда + metadata_licenses.csv
│   ├── african_brands_names.csv     64 названия (af/zu/xh/st)
│   ├── african_brands_verification.csv  64 статуса проверки брендов
│   ├── african_brands_rejected\     17 отклонённых файлов + rejected.csv
│   ├── african_brands_examples\     старые примеры: 5 листов, 76 фото
│   └── african_brands_reports\      contact_sheet_ocr.png (полный лист)
└── african_brands_dataset_2026-11-21.zip   старый ZIP (397 фото)
```

`african_brands_examples` и ZIP относятся к версии 397 фото; после расширения
их нужно пересобрать.

Всё стороннее (проект afrilogo, logodet3k, старый датасет v1, кэши) удалено в
Корзину — папка содержит только наработки этого чата.

## Ход работ

### 1. Исходный скрипт был нерабочий

Не скачивал ни одного файла. Исправлено:

- неверные эндпоинты: сайты `wikimedia.org` / `openverse.org` заменены на API
  `commons.wikimedia.org/w/api.php` и `api.openverse.org/v1/images/`;
- 403 от `upload.wikimedia.org` (robot policy): скачивание через `thumburl`
  с `thumb.wikimedia.org`;
- фильтр лицензий не использовался и давал ложные срабатывания: сделана
  нормализация лицензий + явный отсев NC/ND;
- утечки `utm_*` в URL, отсутствие повторов при 429, дубликаты между
  источниками (SHA-256 + id Openverse);
- User-Agent с контактом `logo.ai@yandex.ru`.

### 2. Три итерации к качеству

| Итерация | Фото | Результат |
|---|---:|---|
| v1: 18 брендов, поиск по словам | 819 | OCR-аудит: бренд читается лишь на 18% — самолёты «FNB», город «Engen» (Германия), «Mountain Dew» вместо MTN |
| v2: `intitle:"бренд"` + deny-правила + детекция лиц | — | точнее, но пустые фасады проходили |
| v3 (финал): 50 африканских брендов + OCR-гейт | 397 | название бренда подтверждено OCR на каждом сохранённом фото |

### 3. Пайплайн кандидата (collect_v2.py)

1. Метаданные: поиск `intitle:"Бренд"` + подсказка по стране; название,
   описание и категории файла должны указывать на бренд.
2. deny-списки омонимов и чужих компаний.
3. Лицензия PD/CC0/CC BY/CC BY-SA (NC и ND отсекаются), разрешение >= 300 px.
4. Дедупликация по SHA-256 и id Openverse; отсев фото с крупными лицами.
5. **OCR-гейт**: RapidOCR читает текст с самой картинки; если название бренда
   не распознано — фото не сохраняется.

### 4. Фотодатасет на 2026-11-23

- 433 фото, 53 бренда с фото; ещё 61 бренд в каталоге без фото.
- Лидеры: Nando's 30, Woolworths 24, Makro 22, Kenya Airways 20,
  Spoornet 20, Ethiopian Airlines 19. Аутсайдеры: 1–3 фото.
- Лицензии: CC BY-SA 320, CC BY 57, CC0/PD/PDM 56 (всего 433).
- 11 старых не-фотографий (графики, скриншоты, документы), 5 фото общих
  слов (`Lekker`, `Amasi`) и 1 плоский логотип убраны в
  `data\african_brands_rejected`; причины — `rejected.csv`.
- Контроль качества: у новых фото проверяются лицензия, тип изображения
  (не слайд/скриншот) и наличие бренда по OCR.

### 5. Датасет названий брендов (af / zu / xh / st)

- `data\african_brands_names.csv` — 64 записи: 24 Afrikaans (`af`),
  20 Zulu (`zu`), 19 Xhosa (`xh`), 1 Sesotho (`st`).
- Naledi исправлена на `st`/Sesotho: это не коса, хотя в исходном списке
  она была в разделе Xhosa.
- Поля: `Brand`, `Language_Code`, `Language`, `Industry`, `Original_Words`,
  `Literal_Translation`; UTF-8 без BOM, CRLF, разделитель — запятая.
- Пропущен Makro: бренд уже есть в фотодатасете (папка `Makro`, 22 фото).
- Проверка: `python tools\brands\validate_brand_names.py` — схема, кодировка,
  коды языков и уникальность.

### 6. Проверка брендов и расширение фото

- В каталог `brand_filters.py` добавлены 64 бренда из списка; для 11 из них
  собрано 48 новых фото, остальные 53 дали 0.
- Повторный добор по 28 подтверждённым брендам без фото (запросы `logo`,
  `sign`, `store`, `bottle`, `incategory`) дал 0: в Commons/Openverse нет
  свободных фото с читаемым брендом. Нужны другие источники или разрешение
  правообладателей.
- `data\african_brands_verification.csv` — 64 статуса: 39 подтверждённых,
  9 неоднозначных, 9 неподтверждённых, 3 не-бренда, 2 региональных бренда,
  1 с неафриканским владельцем (Ubuntu / Canonical, Лондон), 1 с неверным
  языком (Naledi).
- `Lekker`, `Amasi`, `Xanadu` не являются едиными брендами: фото `Lekker`
  и `Amasi` убраны, `Xanadu` фото не собрал.
- `Mzanzi Magic` исправлено на `Mzansi Magic` (официальное написание DStv).
- В `metadata_licenses.csv` добавлены `Language_Code` и `Language`; у новых
  фото: `af` 43, `zu` 3, `xh` 2.

## Что нужно доделать

### Блокеры

1. **Нет bbox.** Метка есть только на уровне изображения. Датасет пригоден для
   классификации/поиска, но не для детекции логотипов. Нужна разметка —
   ручная или полуавтоматическая.
2. **Дубли одного объекта.** Несколько ракурсов одного здания — это разные
   файлы с разными SHA-256. При делении на train/val/test будет утечка между
   сплитами. Нужно: перцептивный хеш (pHash/dHash) и разбиение по объектам.

### Качество

3. Мелкий текст вместо вывески: Telkom прошёл по логотипу на модеме, SAA по
   надписи на конверте. Нужен фильтр по размеру/положению распознанного
   текста.
4. 61 бренд без фото (8 старых + 53 новых) — в Commons нет их фото с
   читаемой вывеской под свободной лицензией. Только другие источники или
   принятие покрытия.
5. Сильный перекос покрытия по брендам — для балансировки нужен oversampling
   или добор данных.
6. 9 неоднозначных и 9 неподтверждённых названий из `african_brands_verification.csv`
   нельзя считать брендами без отдельной проверки; фото для них не собирать.

### Юридическое

7. CC BY-SA (share-alike) требует распространения производных под совместимой
   лицензией; товарные знаки лицензией не покрываются. Перед публикацией
   датасета или обученной модели — юридическая проверка. Атрибуция: колонки
   Author и Source_URL в metadata_licenses.csv.

### Вне проекта

8. В Windows Defender выключена RealTimeProtection (сам сервис включён,
   сигнатуры свежие). К данным не относится, но включить стоит.

## Приоритеты

- Цель «детектор логотипов»: сначала п.2 (пHash), затем п.1 (bbox). Без них
  433 фото — только разведка.
- Цель «классификация/поиск»: п.2 и п.3, датасет уже рабочая заготовка.

## Команды (из `D:\projects\Logo`)

```powershell
pip install requests pillow numpy opencv-python rapidocr-onnxruntime

python tools\brands\collect_v2.py --brands Shoprite --limit 10   # один бренд
python tools\brands\collect_v2.py --limit 15                     # все бренды
python tools\brands\make_examples.py --per-brand 2               # примеры
python tools\brands\validate_brand_names.py                      # датасет названий
python tools\brands\validate_photo_dataset.py                    # фото/лицензии/тип
python tools\brands\validate_photo_dataset.py --ocr              # + бренд по OCR
python tools\brands\make_contact_sheet.py                        # полный лист
python tools\brands\ocr_audit.py                                 # OCR-проверка
python tools\brands\package_dataset.py                           # зип
```

Флаг `--no-ocr` у collect_v2 отключает OCR-гейт (файлов больше, качество ниже).
