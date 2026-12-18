"""Сборка config/brands_catalog.csv — единого каталога брендов проекта.

Зачем нужен отдельный каталог
------------------------------
`etl/06_openfoodfacts.py` фильтрует дамп Open Food Facts по полю `brands_tags`,
а `etl/02_filter_candidates.py` — по тексту страниц Commons. Обоим нужен один
список брендов с алиасами, страной и отраслью. Пример из 10 строк давал в OFF
всего 122 фото на весь дамп — каталог надо расширять.

Что внутри
----------
1. FMCG-бренды Африки (еда, напитки, снеки) — основной вклад в OFF-слой.
   Банки и авиакомпании в дампе продуктов не встречаются, поэтому «уличные»
   бренды вынесены в отдельную секцию и работают только на Commons.
2. Реальные бренды из `tools/brands/brand_filters.py` (банки, телеком,
   ритейл, авиа, медиа) — для уличного слоя. Синтетические слова-заполнители
   оттуда (Lekker, Ubuntu, Indaba и т.п.) намеренно не переносятся.
3. Строки из `config/brands_catalog.example.csv` (если файл есть).

Схема выхода (совместима с примером):
    brand,aliases_regex,industry,country,deny_regex,search_hint

Все регексы — в нижнем регистре: в ETL текстовые поля приводятся к lower()
перед `rlike`, поэтому `(?i)` не нужен и только замедлил бы matching.

Запуск:
    python tools/brands/build_off_catalog.py            # записать CSV
    python tools/brands/build_off_catalog.py --dry-run  # показать результат
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_BRAND_FILTERS_ERR = None
try:
    sys.path.insert(0, str(ROOT / "tools" / "brands"))
    import brand_filters as bf
except Exception as _exc:  # pragma: no cover
    bf = None
    _BRAND_FILTERS_ERR = _exc

OUT_CSV = ROOT / "config" / "brands_catalog.csv"
EXAMPLE_CSV = ROOT / "config" / "brands_catalog.example.csv"

# ---------------------------------------------------------------------------
# Курируемый список. Кортеж: (brand, aliases_regex, industry, country, deny_regex)
#
# Правила заполнения:
#   * aliases_regex  — готовый регекс БЕЗ внешних скобок, в нижнем регистре;
#     скрипт сам обернёт его в (?:...);
#   * country        — ISO-3166 alpha-2, для панафриканских брендов "AF";
#   * deny_regex     — только реальные омонимы-ловушки (пустая строка, если нет).
# ---------------------------------------------------------------------------

CATALOG: list[tuple[str, str, str, str, str]] = [
    # ======================= ЮАР: еда и напитки ============================
    ("Tiger Brands", r"tiger\s*brands", "food", "ZA", ""),
    ("Koo", r"\bkoo\b(?!\s*(san|fan))", "food", "ZA", "kool|koons"),
    ("All Gold", r"all\s*gold", "food", "ZA", ""),
    ("Ouma Rusks", r"\bouma\b", "food", "ZA", ""),
    ("Albany", r"\balbany\b", "food", "ZA", r"albany\s*(ny|county|park)"),
    ("Sasko", r"\bsasko\b", "food", "ZA", ""),
    ("Blue Ribbon", r"blue\s*ribbon", "food", "ZA", ""),
    ("Snowflake", r"snow\s*flake", "food", "ZA", ""),
    ("Iwisa", r"\biwisa\b", "food", "ZA", ""),
    ("Ace Maize", r"\bace\b\s*(maize|super\s*maize)", "food", "ZA", ""),
    ("White Star", r"white\s*star", "food", "ZA", ""),
    ("Tastic", r"\btastic\b", "food", "ZA", ""),
    ("Spekko", r"\bspekko\b", "food", "ZA", ""),
    ("Royco", r"\broyco\b", "food", "ZA", ""),
    ("Aromat", r"\baromat\b", "food", "ZA", ""),
    ("Rajah", r"\brajah\b", "food", "ZA", ""),
    ("Six Gun Grill", r"six\s*gun", "food", "ZA", ""),
    ("Knorrox", r"\bknorrox\b", "food", "ZA", ""),
    ("Imana", r"\bimana\b", "food", "ZA", ""),
    ("Ina Paarman's", r"ina\s*paarman'?s", "food", "ZA", ""),
    ("Mrs Ball's Chutney", r"mrs\.?\s*ball'?s", "food", "ZA", ""),
    ("Willards", r"\bwillards\b", "food", "ZA", ""),
    (
        "Simba Chips",
        r"\bsimba\b(?!\s*(lion|super|king))",
        "food",
        "ZA",
        r"simba\s*(lion|super|king)",
    ),
    ("NikNaks", r"nik\s*naks", "food", "ZA", ""),
    ("Ghost Pops", r"ghost\s*pops", "food", "ZA", ""),
    ("Flings", r"\bflings\b", "food", "ZA", ""),
    ("Cheese Naks", r"cheese\s*naks", "food", "ZA", ""),
    ("Bokomo", r"\bbokomo\b", "food", "ZA", ""),
    ("Weet-Bix", r"weet\s*-?\s*bix", "food", "ZA", ""),
    ("Ceres", r"\bceres\b(?!\s*(fruit|juice)\s*$)", "food", "ZA", ""),
    ("Liqui-Fruit", r"liqui\s*-?\s*fruit", "food", "ZA", ""),
    ("Oros", r"\boros\b", "food", "ZA", ""),
    ("Cottee's", r"cottee'?s", "food", "ZA", ""),
    ("Appletiser", r"appletiser", "food", "ZA", ""),
    ("Grapetiser", r"grapetiser", "food", "ZA", ""),
    ("Valpre", r"valpr[eé]", "food", "ZA", ""),
    ("aQuelle", r"a\s*quelle", "food", "ZA", ""),
    ("Clover", r"\bclover\b(?!\s*(leaf|field|hill))", "food", "ZA", ""),
    ("Douglasdale", r"douglasdale", "food", "ZA", ""),
    ("Lancewood", r"lancewood", "food", "ZA", ""),
    ("Simonsberg", r"simonsberg", "food", "ZA", ""),
    ("Woodlands Dairy", r"woodlands\s*dairy", "food", "ZA", ""),
    ("Fair Cape", r"fair\s*cape", "food", "ZA", ""),
    ("Cremora", r"\bcremora\b", "food", "ZA", ""),
    ("Ellis Brown", r"ellis\s*brown", "food", "ZA", ""),
    ("Sunshine D", r"sunshine\s*d\b", "food", "ZA", ""),
    ("Willowton", r"willowton", "food", "ZA", ""),
    ("Five Roses", r"five\s*roses", "food", "ZA", ""),
    ("Joko", r"\bjoko\b", "food", "ZA", ""),
    ("Frisco", r"\bfrisco\b", "food", "ZA", ""),
    ("Ricoffy", r"ricoffy", "food", "ZA", ""),
    ("Nando's", r"nando'?s", "food", "ZA", ""),
    ("Steers", r"\bsteers\b", "food", "ZA", ""),
    ("Spur", r"\bspur\b(?!\s*(of|road|gear))", "food", "ZA", ""),
    ("Wimpy", r"\bwimpy\b", "food", "ZA", ""),
    ("Debonairs Pizza", r"debonairs", "food", "ZA", ""),
    ("Mugg & Bean", r"mugg\s*(&|and)\s*bean", "food", "ZA", ""),
    ("Ocean Basket", r"ocean\s*basket", "food", "ZA", ""),
    ("Chicken Licken", r"chicken\s*licken", "food", "ZA", ""),
    ("Panarottis", r"panarottis", "food", "ZA", ""),
    ("John Dory's", r"john\s*dory'?s", "food", "ZA", ""),
    ("Simply Asia", r"simply\s*asia", "food", "ZA", ""),
    ("Kauai", r"\bkauai\b", "food", "ZA", ""),
    ("Col'Cacchio", r"col'?\s*cacchio", "food", "ZA", ""),
    ("Roman's Pizza", r"roman'?s\s*pizza", "food", "ZA", ""),
    ("Pizza Perfect", r"pizza\s*perfect", "food", "ZA", ""),
    # --- напитки ЮАР ---
    (
        "South African Breweries",
        r"south\s*african\s*breweries|\bsab\b\s*(ltd|breweries)?",
        "beverage",
        "ZA",
        "",
    ),
    ("Castle Lager", r"castle\s*(lager|lite|milk\s*stout|beer)", "beverage", "ZA", ""),
    ("Hansa Pilsener", r"\bhansa\b", "beverage", "ZA", ""),
    ("Carling Black Label", r"(carling\s*)?black\s*label", "beverage", "ZA", ""),
    ("Flying Fish", r"flying\s*fish", "beverage", "ZA", ""),
    ("Brutal Fruit", r"brutal\s*fruit", "beverage", "ZA", ""),
    ("Redd's", r"redd'?s", "beverage", "ZA", ""),
    ("Bernini", r"\bbernini\b", "beverage", "ZA", ""),
    ("Savanna Dry", r"savanna(h)?\s*(dry|cider)", "beverage", "ZA", ""),
    ("Hunter's Gold", r"hunter'?s\s*(gold|dry|cider)", "beverage", "ZA", ""),
    ("4th Street", r"4th\s*street", "beverage", "ZA", ""),
    ("King James", r"king\s*james\s*(wine|vin)", "beverage", "ZA", ""),
    ("Two Oceans", r"two\s*oceans", "beverage", "ZA", ""),
    ("Nederburg", r"nederburg", "beverage", "ZA", ""),
    ("Drostdy-Hof", r"drostdy\s*-?\s*hof", "beverage", "ZA", ""),
    ("Obikwa", r"\bobikwa\b", "beverage", "ZA", ""),
    ("Robertson Winery", r"robertson\s*(winery|wines)", "beverage", "ZA", ""),
    ("Van Loveren", r"van\s*loveren", "beverage", "ZA", ""),
    ("JC Le Roux", r"jc\s*le\s*roux", "beverage", "ZA", ""),
    ("KWV", r"\bkwv\b", "beverage", "ZA", ""),
    ("Amarula", r"\bamarula\b", "beverage", "ZA", ""),
    ("Klipdrift", r"klipdrift", "beverage", "ZA", ""),
    ("Richelieu", r"richelieu\s*(brandy)?", "beverage", "ZA", ""),
    ("Meerlust", r"meerlust", "beverage", "ZA", ""),
    ("Boschendal", r"boschendal", "beverage", "ZA", ""),
    ("Vergelegen", r"vergelegen", "beverage", "ZA", ""),
    ("Klein Constantia", r"klein\s*constantia", "beverage", "ZA", ""),
    ("Simonsig", r"simonsig", "beverage", "ZA", ""),
    ("Spier", r"\bspier\b(?!\s*(road|street))", "beverage", "ZA", ""),
    ("Delheim", r"\bdelheim\b", "beverage", "ZA", ""),
    ("Neethlingshof", r"neethlingshof", "beverage", "ZA", ""),
    ("Durbanville Hills", r"durbanville\s*hills", "beverage", "ZA", ""),
    ("Fleur du Cap", r"fleur\s*du\s*cap", "beverage", "ZA", ""),
    ("Bon Courage", r"bon\s*courage", "beverage", "ZA", ""),
    ("Buitenverwachting", r"buitenverwachting", "beverage", "ZA", ""),
    ("Groot Constantia", r"groot\s*constantia", "beverage", "ZA", ""),
    ("Rustenberg", r"rustenberg", "beverage", "ZA", ""),
    ("Thelema", r"\bthelema\b", "beverage", "ZA", ""),
    ("Kanonkop", r"kanonkop", "beverage", "ZA", ""),
    ("Graham Beck", r"graham\s*beck", "beverage", "ZA", ""),
    ("Villiera", r"villiera", "beverage", "ZA", ""),
    ("Haute Cabriere", r"haute\s*cabri[eè]re", "beverage", "ZA", ""),
    ("Pongracz", r"pongr[aá]cz", "beverage", "ZA", ""),
    ("Krone", r"\bkrone\b(?!\s*(bore|r))", "beverage", "ZA", ""),
    # ============================ НИГЕРИЯ ==================================
    ("Dangote", r"dangote", "food", "NG", ""),
    ("BUA Foods", r"\bbua\b\s*(foods|group|sugar|cement)?", "food", "NG", ""),
    ("Flour Mills of Nigeria", r"flour\s*mills\s*(of\s*nigeria)?", "food", "NG", ""),
    ("Golden Penny", r"golden\s*penny", "food", "NG", ""),
    ("Honeywell Noodles", r"honeywell\s*(noodles|group|flour)?", "food", "NG", ""),
    ("Cadbury Nigeria", r"cadbury\s*(nigeria)?", "food", "NG", ""),
    ("Bournvita", r"bournvita", "food", "NG", ""),
    (
        "Chi Limited",
        r"\bchi\b\s*(limited|exotic|juice|beverages|drinks)",
        "food",
        "NG",
        "",
    ),
    ("Chivita", r"chivita", "food", "NG", ""),
    ("La Casera", r"la\s*casera", "food", "NG", ""),
    ("Bigi", r"\bbigi\b", "food", "NG", ""),
    ("Rite Sausage", r"\brite\b\s*(sausage|foods)", "food", "NG", ""),
    ("Nigerian Breweries", r"nigerian\s*breweries", "beverage", "NG", ""),
    ("Star Lager", r"star\s*(lager|beer)", "beverage", "NG", ""),
    ("Gulder", r"\bgulder\b", "beverage", "NG", ""),
    ("Maltina", r"\bmaltina\b", "beverage", "NG", ""),
    ("Amstel Malta", r"amstel\s*malta", "beverage", "NG", ""),
    ("Trophy Lager", r"trophy\s*(lager|beer)", "beverage", "NG", ""),
    ("Goldberg Lager", r"\bgoldberg\b", "beverage", "NG", ""),
    ("Life Beer", r"\blife\b\s*(beer|lager)", "beverage", "NG", ""),
    ("33 Export", r"33\s*export", "beverage", "NG", ""),
    ("Legend Stout", r"\blegend\b\s*(stout|beer|extra)", "beverage", "NG", ""),
    ("Orijin", r"\borijin\b", "beverage", "NG", ""),
    ("Alomo Bitters", r"alomo\s*(bitters)?", "beverage", "GH", ""),
    ("Dansa", r"\bdansa\b", "food", "NG", ""),
    ("5 Alive", r"5\s*alive", "food", "NG", ""),
    ("Nutri Yoghurt", r"nutri\s*(yoghurt|yogurt|milk|juice)", "food", "NG", ""),
    ("Hollandia", r"hollandia", "food", "NG", ""),
    ("Cowbell", r"\bcowbell\b", "food", "NG", ""),
    ("Loya Milk", r"loya\s*milk", "food", "NG", ""),
    ("Three Crowns", r"three\s*crowns", "food", "NG", ""),
    ("Gino", r"\bgino\b(?!\s*(s|'s)\s*(pizza|bar))", "food", "NG", ""),
    ("TGI Foods", r"\btgi\b\s*(foods|group)", "food", "NG", ""),
    ("Tomato Jos", r"tomato\s*jos", "food", "NG", ""),
    ("Sonia Foods", r"sonia\s*foods", "food", "NG", ""),
    # ============================== КЕНИЯ ==================================
    ("Bidco Africa", r"bidco\s*(africa)?", "food", "KE", ""),
    ("Kimbo", r"\bkimbo\b", "food", "KE", ""),
    ("Kasuku", r"\bkasuku\b", "food", "KE", ""),
    ("Elianto", r"\belianto\b", "food", "KE", ""),
    ("Menengai", r"menengai", "food", "KE", ""),
    ("Fresh Fri", r"fresh\s*fri", "food", "KE", ""),
    ("Kenchic", r"kenchic", "food", "KE", ""),
    ("Farmer's Choice", r"farmer'?s\s*choice", "food", "KE", ""),
    ("Brookside Dairy", r"brookside", "food", "KE", ""),
    ("Ilara", r"\bilara\b", "food", "KE", ""),
    ("Tuzo", r"\btuzo\b", "food", "KE", ""),
    ("Molo Milk", r"molo\s*(milk)?", "food", "KE", ""),
    ("Sasini", r"\bsasini\b", "food", "KE", ""),
    ("Ketepa", r"\bketepa\b", "food", "KE", ""),
    ("Kericho Gold", r"kericho\s*gold", "food", "KE", ""),
    ("Williamson Tea", r"williamson\s*tea", "food", "KE", ""),
    ("Java House", r"java\s*house", "food", "KE", ""),
    ("Artcaffe", r"art\s*caff[eé]", "food", "KE", ""),
    ("Tusker", r"\btusker\b", "beverage", "KE", ""),
    ("White Cap", r"white\s*cap", "beverage", "KE", ""),
    ("Keroche", r"keroche", "beverage", "KE", ""),
    ("Summit Lager", r"summit\s*lager", "beverage", "KE", ""),
    ("Balozi", r"\bbalozi\b", "beverage", "KE", ""),
    # =============================== ГАНА ==================================
    ("Fan Milk", r"fan\s*milk", "food", "GH", ""),
    ("FanIce", r"fan\s*ice", "food", "GH", ""),
    ("Kasapreko", r"kasapreko", "beverage", "GH", ""),
    ("Club Beer", r"club\s*(beer|premium)", "beverage", "GH", ""),
    ("Star Beer", r"star\s*beer", "beverage", "GH", ""),
    ("Vitamilk", r"vitamilk", "food", "GH", ""),
    ("Tasty Tom", r"tasty\s*tom", "food", "GH", ""),
    ("Golden Tree", r"golden\s*tree", "food", "GH", ""),
    ("Cocoa Processing Company", r"cocoa\s*processing", "food", "GH", ""),
    # ============================= ЭФИОПИЯ =================================
    ("St. George Beer", r"st\.?\s*george\s*(beer|lager)", "beverage", "ET", ""),
    ("Bedele Beer", r"\bbedele\b", "beverage", "ET", ""),
    ("Harar Beer", r"harar\s*(beer|lager)", "beverage", "ET", ""),
    ("Dashen Beer", r"dashen\s*(beer|brewery)", "beverage", "ET", ""),
    ("Meta Beer", r"\bmeta\b\s*(beer|brewery)", "beverage", "ET", ""),
    ("Raya Beer", r"raya\s*(beer|brewery)", "beverage", "ET", ""),
    ("Walia Beer", r"walia\s*(beer|lager)", "beverage", "ET", ""),
    ("Habesha Beer", r"habesha\s*(beer|brewery)", "beverage", "ET", ""),
    ("Ambo Mineral Water", r"ambo\s*(mineral\s*water|water)", "beverage", "ET", ""),
    ("BGI Ethiopia", r"\bbgi\b\s*(ethiopia)?", "beverage", "ET", ""),
    ("Kaldi's Coffee", r"kaldi'?s", "food", "ET", ""),
    ("Tomoca", r"tomoca", "food", "ET", ""),
    # ============================ ТАНЗАНИЯ =================================
    ("Kilimanjaro Beer", r"kilimanjaro\s*(beer|lager)?", "beverage", "TZ", ""),
    ("Serengeti Beer", r"serengeti\s*(beer|lager)?", "beverage", "TZ", ""),
    ("Tanzania Breweries", r"tanzania\s*breweries", "beverage", "TZ", ""),
    ("Azam", r"\bazam\b", "food", "TZ", ""),
    ("Bakhresa", r"bakhresa", "food", "TZ", ""),
    ("Mama's Choice", r"mama'?s\s*choice", "food", "TZ", ""),
    # ============================== ЕГИПЕТ =================================
    ("Juhayna", r"juhayna", "food", "EG", ""),
    ("Domty", r"\bdomty\b", "food", "EG", ""),
    ("Edita", r"\bedita\b", "food", "EG", ""),
    ("Chipsy", r"chipsy", "food", "EG", ""),
    ("Bake Rolz", r"bake\s*rolz", "food", "EG", ""),
    ("Rich Bake", r"rich\s*bake", "food", "EG", ""),
    ("El Arosa", r"el\s*arosa", "food", "EG", ""),
    ("Best Cheese", r"best\s*cheese", "food", "EG", ""),
    ("Panda Cheese", r"panda\s*(cheese|foods)?", "food", "EG", ""),
    ("Faragalla", r"faragalla", "food", "EG", ""),
    ("Vitrac", r"\bvitrac\b", "food", "EG", ""),
    ("Al Ahram Beverages", r"al\s*ahram\s*(beverages)?", "beverage", "EG", ""),
    ("Stella Beer", r"stella\s*(beer|egypt)", "beverage", "EG", ""),
    ("Sakara", r"\bsakara\b", "beverage", "EG", ""),
    ("Meister", r"\bmeister\b", "beverage", "EG", ""),
    ("Fayrouz", r"fayrouz", "beverage", "EG", ""),
    ("Birell", r"\bbirell\b", "beverage", "EG", ""),
    ("Baraka", r"\bbaraka\b\s*(water|juice)?", "beverage", "EG", ""),
    # ============================== МАРОККО ================================
    ("Centrale Danone", r"centrale\s*danone", "food", "MA", ""),
    ("Copag", r"\bcopag\b", "food", "MA", ""),
    ("Lesieur Cristal", r"lesieur\s*(cristal)?", "food", "MA", ""),
    ("Sidi Ali", r"sidi\s*ali", "beverage", "MA", ""),
    ("Ain Saiss", r"ain\s*saiss", "beverage", "MA", ""),
    ("Aicha", r"\baicha\b", "food", "MA", ""),
    ("Oulmes", r"\boulm[eè]s\b", "beverage", "MA", ""),
    ("Cosumar", r"cosumar", "food", "MA", ""),
    ("Dari", r"\bdari\b(?!\s*(kitchen|restaurant))", "food", "MA", ""),
    ("Casablanca Beer", r"casablanca\s*(beer)?", "beverage", "MA", ""),
    ("Marjane", r"marjane", "retail", "MA", ""),
    ("Label'Vie", r"label'?\s*vie", "retail", "MA", ""),
    ("Acima", r"\bacima\b", "retail", "MA", ""),
    ("Bimo", r"\bbimo\b", "food", "MA", ""),
    # =============================== ТУНИС =================================
    ("Delice", r"d[eé]lice\s*(foods|holding|dairy)?", "food", "TN", ""),
    ("Vitalait", r"vitalait", "food", "TN", ""),
    ("Randa", r"\branda\b", "food", "TN", ""),
    ("Boga", r"\bboga\b", "beverage", "TN", ""),
    ("Celtia Beer", r"celtia", "beverage", "TN", ""),
    ("Poulina", r"poulina", "food", "TN", ""),
    # =============================== АЛЖИР =================================
    ("Cevital", r"cevital", "food", "DZ", ""),
    ("Benamor", r"benamor", "food", "DZ", ""),
    ("Ifri", r"\bifri\b", "beverage", "DZ", ""),
    ("Rouiba", r"rouiba", "beverage", "DZ", ""),
    ("Hamoud Boualem", r"hamoud\s*boualem", "beverage", "DZ", ""),
    ("Selecto", r"\bselecto\b", "beverage", "DZ", ""),
    # ==================== ПРОЧИЕ СТРАНЫ: FMCG ==============================
    ("Namibia Breweries", r"namibia\s*breweries", "beverage", "NA", ""),
    ("Windhoek Lager", r"windhoek\s*(lager|beer)?", "beverage", "NA", ""),
    ("Tafel Lager", r"tafel\s*(lager)?", "beverage", "NA", ""),
    ("Meatco", r"\bmeatco\b", "food", "NA", ""),
    ("Kgalagadi Breweries", r"kgalagadi\s*breweries", "beverage", "BW", ""),
    ("St Louis Lager", r"st\.?\s*louis\s*(lager|beer)", "beverage", "BW", ""),
    ("Delta Beverages", r"delta\s*beverages", "beverage", "ZW", ""),
    ("Dairibord", r"dairibord", "food", "ZW", ""),
    ("National Foods", r"national\s*foods\s*(zimbabwe)?", "food", "ZW", ""),
    ("Zambian Breweries", r"zambian\s*breweries", "beverage", "ZM", ""),
    ("Mosi Lager", r"mosi\s*(lager|beer)", "beverage", "ZM", ""),
    ("Zambeef", r"zambeef", "food", "ZM", ""),
    ("National Milling", r"national\s*milling", "food", "ZM", ""),
    ("Trade Kings", r"trade\s*kings", "food", "ZM", ""),
    ("Cervejas de Mocambique", r"cervejas\s*de\s*mo[cç]ambique", "beverage", "MZ", ""),
    ("2M Beer", r"\b2m\b\s*(beer|cerveja)?", "beverage", "MZ", ""),
    ("Laurentina", r"laurentina", "beverage", "MZ", ""),
    ("Manica", r"\bmanica\b", "beverage", "MZ", ""),
    ("Cuca Beer", r"\bcuca\b", "beverage", "AO", ""),
    ("N'Gola", r"n'?\s*gola", "beverage", "AO", ""),
    ("Refriango", r"refriango", "beverage", "AO", ""),
    ("Bralirwa", r"bralirwa", "beverage", "RW", ""),
    ("Primus Beer", r"primus\s*(beer|b[rè]re)?", "beverage", "RW", ""),
    ("Mutzig", r"\bmutzig\b", "beverage", "RW", ""),
    ("Bralima", r"bralima", "beverage", "CD", ""),
    ("Turbo King", r"turbo\s*king", "beverage", "CD", ""),
    ("SABC Cameroon", r"\bsabc\b\s*(cameroon|brasseries)?", "beverage", "CM", ""),
    ("Les Brasseries", r"les\s*brasseries", "beverage", "CM", ""),
    ("BB Lome", r"\bbb\b\s*lom[eé]", "beverage", "TG", ""),
    ("Awooyo", r"awooyo", "beverage", "TG", ""),
    ("Sobebra", r"sobebra", "beverage", "BJ", ""),
    ("Benin Boissons", r"b[eé]nin\s*boissons", "beverage", "BJ", ""),
    ("BRAKINA", r"brakina", "beverage", "BF", ""),
    ("Sodibo", r"sodibo", "beverage", "BF", ""),
    ("SOBRAGA", r"sobraga", "beverage", "GA", ""),
    ("Regab", r"r[eé]gab", "beverage", "GA", ""),
    ("THB Madagascar", r"\bthb\b\s*(madagascar)?", "beverage", "MG", ""),
    ("Three Horses Beer", r"three\s*horses\s*beer", "beverage", "MG", ""),
    ("Phoenix Beverages", r"phoenix\s*(beverages|beer)", "beverage", "MU", ""),
    ("Blue Marlin", r"blue\s*marlin", "beverage", "MU", ""),
    ("Eswatini Beverages", r"eswatini\s*beverages", "beverage", "SZ", ""),
    ("Sibebe", r"\bsibebe\b", "beverage", "SZ", ""),
    ("Maluti Mountain Brewery", r"maluti\s*(mountain)?", "beverage", "LS", ""),
    ("Banjul Breweries", r"banjul\s*breweries", "beverage", "GM", ""),
    ("Julbrew", r"julbrew", "beverage", "GM", ""),
    ("Sierra Leone Brewery", r"sierra\s*leone\s*brewery", "beverage", "SL", ""),
    ("Monrovia Breweries", r"monrovia\s*breweries", "beverage", "LR", ""),
    ("Gala Beer", r"gala\s*beer", "beverage", "TD", ""),
    # ============ УЛИЧНЫЙ СЛОЙ: банки, телеком, ритейл, авиа ================
    # Эти бренды в OFF почти не встречаются (OFF — только продукты питания),
    # но нужны для Commons-дампов и уличных вывесок.
    (
        "MTN",
        r"\bmtn\b(?!\s*(mountain|trail|hike|peak|summit))",
        "telecom",
        "ZA",
        "mountain|trail|hike|overlook|summit|\\bmtn\\.",
    ),
    ("Vodacom", r"vodacom", "telecom", "ZA", ""),
    ("Safaricom", r"safaricom", "telecom", "KE", ""),
    ("M-Pesa", r"m[\s\-_]?pesa", "fintech", "KE", ""),
    ("Telkom", r"\btelkom\b", "telecom", "ZA", ""),
    ("Cell C", r"cell\s*c\b", "telecom", "ZA", ""),
    ("Ethio Telecom", r"ethio\s*telecom|ethio\s*tele", "telecom", "ET", ""),
    ("Glo", r"\bglo\b(?!\s*(ssy|w|be))", "telecom", "NG", "glossy|glow"),
    ("9mobile", r"9\s*mobile", "telecom", "NG", ""),
    (
        "Airtel Africa",
        r"airtel\s*(africa|nigeria|kenya|uganda|tanzania|rwanda|zambia|"
        r"malawi|madagascar|niger|chad|gabon|congo)?",
        "telecom",
        "AF",
        "",
    ),
    (
        "Orange Africa",
        r"orange\s*(ci|c[oô]te|senegal|mali|burkina|niger|guinea|cameroun|"
        r"cameroon|rdc|congo|madagascar|maroc|egypte|tunisie|botswana|"
        r"liberia)",
        "telecom",
        "AF",
        "",
    ),
    ("Standard Bank", r"standard\s*bank", "bank", "ZA", ""),
    ("FNB", r"\bfnb\b|first\s*national\s*bank", "bank", "ZA", ""),
    ("Absa", r"\babsa\b", "bank", "ZA", ""),
    ("Nedbank", r"nedbank", "bank", "ZA", ""),
    ("Capitec", r"capitec", "bank", "ZA", ""),
    ("Investec", r"\binvestec\b", "bank", "ZA", ""),
    ("African Bank", r"african\s*bank", "bank", "ZA", ""),
    ("TymeBank", r"tyme\s*bank", "bank", "ZA", ""),
    ("Discovery Bank", r"discovery\s*bank", "bank", "ZA", ""),
    ("Old Mutual", r"old\s*mutual", "insurance", "ZA", ""),
    ("Sanlam", r"\bsanlam\b", "insurance", "ZA", ""),
    ("Liberty", r"liberty\s*(group|holdings)?", "insurance", "ZA", ""),
    ("Momentum", r"momentum\s*(group|metropolitan)?", "insurance", "ZA", ""),
    ("OUTsurance", r"out\s*surance", "insurance", "ZA", ""),
    ("Santam", r"\bsantam\b", "insurance", "ZA", ""),
    ("Hollard", r"hollard", "insurance", "ZA", ""),
    (
        "Discovery",
        r"\bdiscovery\b(?!\s*(bank|health|channel|education|card))",
        "insurance",
        "ZA",
        "",
    ),
    ("Equity Bank", r"equity\s*bank", "bank", "KE", ""),
    ("KCB", r"\bkcb\b|kenya\s*commercial\s*bank", "bank", "KE", ""),
    ("Co-operative Bank", r"co[\s\-]?operative\s*bank", "bank", "KE", ""),
    ("NCBA", r"\bncba\b", "bank", "KE", ""),
    ("I&M Bank", r"i\s*(&|and)\s*m\s*bank", "bank", "KE", ""),
    ("GTBank", r"gt\s*bank|guaranty\s*trust", "bank", "NG", ""),
    ("Access Bank", r"access\s*bank", "bank", "NG", ""),
    ("Zenith Bank", r"zenith\s*bank", "bank", "NG", ""),
    ("UBA", r"\buba\b|united\s*bank\s*for\s*africa", "bank", "NG", ""),
    ("FirstBank", r"first\s*bank", "bank", "NG", ""),
    ("Fidelity Bank", r"fidelity\s*bank", "bank", "NG", ""),
    ("Union Bank", r"union\s*bank", "bank", "NG", ""),
    ("Sterling Bank", r"sterling\s*bank", "bank", "NG", ""),
    ("Stanbic IBTC", r"stanbic\s*ibtc", "bank", "NG", ""),
    ("Ecobank", r"ecobank", "bank", "AF", ""),
    (
        "Commercial Bank of Ethiopia",
        r"commercial\s*bank\s*of\s*ethiopia|\bcbe\b",
        "bank",
        "ET",
        "",
    ),
    ("Awash Bank", r"awash\s*bank", "bank", "ET", ""),
    ("Dashen Bank", r"dashen\s*bank", "bank", "ET", ""),
    ("Bank of Abyssinia", r"bank\s*of\s*abyssinia|abyssinia\s*bank", "bank", "ET", ""),
    ("CRDB Bank", r"crdb\s*bank", "bank", "TZ", ""),
    ("NMB Bank", r"\bnmb\b\s*bank", "bank", "TZ", ""),
    (
        "National Bank of Egypt",
        r"national\s*bank\s*of\s*egypt|\bnbe\b",
        "bank",
        "EG",
        "",
    ),
    ("Banque Misr", r"banque\s*misr", "bank", "EG", ""),
    ("CIB Egypt", r"\bcib\b\s*(egypt)?", "bank", "EG", ""),
    ("Attijariwafa Bank", r"attijari\s*wafa", "bank", "MA", ""),
    ("Bank of Africa", r"bank\s*of\s*africa|\bbmce\b", "bank", "MA", ""),
    ("Maroc Telecom", r"maroc\s*telecom|itissalat", "telecom", "MA", ""),
    ("Royal Air Maroc", r"royal\s*air\s*maroc", "airline", "MA", ""),
    ("Ethiopian Airlines", r"ethiopian\s*airlines", "airline", "ET", ""),
    ("Kenya Airways", r"kenya\s*airways", "airline", "KE", ""),
    ("South African Airways", r"south\s*african\s*airways", "airline", "ZA", ""),
    ("EgyptAir", r"egypt\s*air", "airline", "EG", ""),
    ("Air Peace", r"air\s*peace", "airline", "NG", ""),
    ("Arik Air", r"arik\s*air", "airline", "NG", ""),
    ("Air Tanzania", r"air\s*tanzania", "airline", "TZ", ""),
    ("RwandAir", r"rwand\s*air", "airline", "RW", ""),
    ("Air Senegal", r"air\s*s[eé]n[eé]gal", "airline", "SN", ""),
    ("Air Cote d'Ivoire", r"air\s*c[oô]te\s*d'?\s*ivoire", "airline", "CI", ""),
    ("Air Algerie", r"air\s*alg[eé]rie", "airline", "DZ", ""),
    ("Tunisair", r"tunis\s*air", "airline", "TN", ""),
    ("Air Mauritius", r"air\s*mauritius", "airline", "MU", ""),
    ("TAAG Angola", r"\btaag\b", "airline", "AO", ""),
    ("LAM Mozambique", r"\blam\b\s*mozambique", "airline", "MZ", ""),
    ("Air Botswana", r"air\s*botswana", "airline", "BW", ""),
    ("Uganda Airlines", r"uganda\s*airlines", "airline", "UG", ""),
    ("Zambia Airways", r"zambia\s*airways", "airline", "ZM", ""),
    ("Air Zimbabwe", r"air\s*zimbabwe", "airline", "ZW", ""),
    ("Shoprite", r"shop\s*rite", "retail", "ZA", ""),
    ("Checkers", r"\bcheckers\b(?!\s*(hyper|sixty))", "retail", "ZA", ""),
    ("Pick n Pay", r"pick\s*n\s*pay", "retail", "ZA", ""),
    ("Woolworths", r"woolworths", "retail", "ZA", ""),
    (
        "Spar",
        r"\bspar\b(?!\s*(row|ring|tan|kle|bank))",
        "retail",
        "AF",
        "sparrow|spartan|sparkle",
    ),
    ("Massmart", r"massmart", "retail", "ZA", ""),
    ("Game Stores", r"\bgame\b\s*(stores|discounters)?", "retail", "ZA", ""),
    ("Makro", r"\bmakro\b", "retail", "ZA", ""),
    ("Clicks", r"\bclicks\b(?!\s*(and|&))", "pharmacy", "ZA", ""),
    ("Dis-Chem", r"dis\s*-?\s*chem", "pharmacy", "ZA", ""),
    ("Mr Price", r"mr\.?\s*price", "fashion", "ZA", ""),
    ("Foschini", r"foschini", "fashion", "ZA", ""),
    ("Edgars", r"\bedgars\b", "fashion", "ZA", ""),
    ("Ackermans", r"ackermans", "fashion", "ZA", ""),
    ("PEP", r"\bpep\b(?!\s*(per|talk|si))", "fashion", "ZA", ""),
    ("Truworths", r"truworths", "fashion", "ZA", ""),
    ("Cape Union Mart", r"cape\s*union\s*mart", "retail", "ZA", ""),
    ("Food Lover's Market", r"food\s*lover'?s", "retail", "ZA", ""),
    ("Boxer", r"\bboxer\b\s*(stores|supermarkets)?", "retail", "ZA", ""),
    ("Choppies", r"choppies", "retail", "BW", ""),
    ("Melcom", r"melcom", "retail", "GH", ""),
    ("Naivas", r"naivas", "retail", "KE", ""),
    ("Quick Mart", r"quick\s*mart", "retail", "KE", ""),
    ("Chandarana", r"chandarana", "retail", "KE", ""),
    ("Jumia", r"jumia", "ecommerce", "AF", ""),
    ("Kilimall", r"kilimall", "ecommerce", "KE", ""),
    ("Konga", r"\bkonga\b", "ecommerce", "NG", ""),
    ("Takealot", r"takealot", "ecommerce", "ZA", ""),
    ("MultiChoice", r"multi\s*choice", "media", "ZA", ""),
    ("DStv", r"\bdstv\b", "media", "ZA", ""),
    ("Showmax", r"showmax", "media", "ZA", ""),
    ("KykNET", r"kyk\s*net", "media", "ZA", ""),
    ("Huisgenoot", r"huisgenoot", "media", "ZA", ""),
    ("Rapport", r"\brapport\b(?!\s*(eur|age))", "media", "ZA", ""),
    ("Netwerk24", r"netwerk\s*24", "media", "ZA", ""),
    ("SABC", r"\bsabc\b(?!\s*(cameroon|brasseries))", "media", "ZA", ""),
    ("Nation Media Group", r"nation\s*media", "media", "KE", ""),
    ("Daily Nation", r"daily\s*nation", "media", "KE", ""),
    ("Punch Nigeria", r"\bpunch\b\s*(newspaper|nigeria)?", "media", "NG", ""),
    ("Vanguard Nigeria", r"\bvanguard\b\s*(ng|nigeria|newspaper)?", "media", "NG", ""),
    ("ThisDay", r"this\s*day\s*(live|newspaper)?", "media", "NG", ""),
    ("Al-Ahram", r"al\s*-?\s*ahram", "media", "EG", ""),
    ("Al-Masry Al-Youm", r"al\s*-?\s*masry", "media", "EG", ""),
    ("Youm7", r"youm\s*7", "media", "EG", ""),
    ("Hespress", r"hespress", "media", "MA", ""),
    ("Le Matin", r"le\s*matin", "media", "MA", ""),
    ("L'Economiste", r"l'?\s*[eé]conomiste", "media", "MA", ""),
    ("El Watan", r"el\s*watan", "media", "DZ", ""),
    ("Echorouk", r"echorouk", "media", "DZ", ""),
    ("Ennahar", r"ennahar", "media", "DZ", ""),
    ("La Presse Tunisie", r"la\s*presse\s*(tunisie|de\s*tunisie)?", "media", "TN", ""),
    ("Mosaique FM", r"mosa[iï]que\s*fm", "media", "TN", ""),
    ("Fraternite Matin", r"fraternit[eé]\s*matin", "media", "CI", ""),
    ("Le Soleil Senegal", r"le\s*soleil\s*(s[eé]n[eé]gal)?", "media", "SN", ""),
    ("New Vision Uganda", r"new\s*vision\s*(uganda)?", "media", "UG", ""),
    ("Daily Monitor", r"daily\s*monitor", "media", "UG", ""),
    ("The Namibian", r"the\s*namibian", "media", "NA", ""),
    ("Mmegi", r"\bmmegi\b", "media", "BW", ""),
    ("The Herald Zimbabwe", r"the\s*herald\s*(zimbabwe)?", "media", "ZW", ""),
    ("Zambia Daily Mail", r"zambia\s*daily\s*mail", "media", "ZM", ""),
    ("Jornal de Angola", r"jornal\s*de\s*angola", "media", "AO", ""),
    ("Naspers", r"naspers", "media", "ZA", ""),
    ("Sasol", r"sasol", "energy", "ZA", ""),
    ("Engen", r"\bengen\b", "energy", "ZA", ""),
    ("Oando", r"oando", "energy", "NG", ""),
    ("Seplat", r"seplat", "energy", "NG", ""),
    ("Sonatrach", r"sonatrach", "energy", "DZ", ""),
    ("Sonangol", r"sonangol", "energy", "AO", ""),
    ("NNPC", r"\bnnpc\b", "energy", "NG", ""),
    ("Eskom", r"\beskom\b", "energy", "ZA", ""),
    ("KPLC", r"\bkplc\b|kenya\s*power", "energy", "KE", ""),
    ("ZESA", r"\bzesa\b", "energy", "ZW", ""),
    ("Dangote Cement", r"dangote\s*cement", "construction", "NG", ""),
    ("BUA Cement", r"\bbua\b\s*cement", "construction", "NG", ""),
    ("Lafarge Africa", r"lafarge\s*(africa)?", "construction", "AF", ""),
    ("Suez Cement", r"suez\s*cement", "construction", "EG", ""),
    ("Ciments du Maroc", r"ciments?\s*du\s*maroc", "construction", "MA", ""),
    ("PPC Cement", r"\bppc\b\s*(cement|ltd)?", "construction", "ZA", ""),
    ("Sephaku", r"sephaku", "construction", "ZA", ""),
    ("AfriSam", r"afrisam", "construction", "ZA", ""),
    ("Veldskoen", r"\bveldskoen\b", "fashion", "ZA", ""),
    ("Boerboel Wear", r"boerboel", "fashion", "ZA", ""),
    ("MaXhosa Africa", r"ma\s*xhosa", "fashion", "ZA", ""),
    ("Lukhanyo Mdingi", r"lukhanyo\s*mdingi", "fashion", "ZA", ""),
    ("Qhubeka", r"qhubeka", "nonprofit", "ZA", ""),
    ("Spoornet", r"spoornet", "transport", "ZA", ""),
    ("uShaka Marine World", r"u\s*shaka", "tourism", "ZA", ""),
    ("Iziko Museums", r"\biziko\b", "tourism", "ZA", ""),
]


# ---------------------------------------------------------------------------
# Импорт реальных брендов из brand_filters.py (уличный пайплайн).
# ---------------------------------------------------------------------------

# Синтетические слова-заполнители из brand_filters.py: не бренды, а тестовые
# строки для OCR-пайплайна. В каталог не попадают.
_SYNTHETIC = {
    "lekker",
    "ubuntu",
    "indaba",
    "vuma",
    "jabu",
    "zululand",
    "bheka",
    "khuluma",
    "ndalo",
    "khaya",
    "ithemba",
    "uxolo",
    "buntu",
    "xanadu",
    "ncinci",
    "sisonke",
    "masakhane",
    "phambili",
    "camagu",
    "kwelanga",
    "naledi",
    "gxotha",
    "qaphela",
    "xola",
    "chuma",
    "nkosi",
    "amasi",
    "imbizo",
    "isibindi",
    "siyaya",
    "kwa zulu",
    "inyathi",
    "thula thula",
    "ifele",
    "bayede",
    "kwagga",
    "springbok",
    "braai boy",
    "weg",
    "saa",
    "biltong makers",
}

_INDUSTRY_BY_HINT = {
    "telecom": "telecom",
    "bank": "bank",
    "airline": "airline",
    "retail": "retail",
    "media": "media",
    "energy": "energy",
}


def _load_from_brand_filters() -> list[tuple[str, str, str, str, str]]:
    """Реальные бренды из tools/brands/brand_filters.py."""
    if bf is None:
        print(
            f"[warn] brand_filters.py не импортирован: {_BRAND_FILTERS_ERR}",
            file=sys.stderr,
        )
        return []

    out: list[tuple[str, str, str, str, str]] = []

    for name, spec in bf.BRANDS.items():
        if name.strip().lower() in _SYNTHETIC:
            continue

        aliases = (spec.get("match") or "").strip()

        if not aliases:
            continue

        deny = (spec.get("deny") or "").strip()
        country = _country_code(spec.get("country", ""))
        out.append((name, aliases, _industry_guess(name, aliases), country, deny))

    return out


_COUNTRY_TO_ISO = {
    "south africa": "ZA",
    "kenya": "KE",
    "nigeria": "NG",
    "ghana": "GH",
    "ethiopia": "ET",
    "egypt": "EG",
    "morocco": "MA",
    "tanzania": "TZ",
    "tunisia": "TN",
    "algeria": "DZ",
    "namibia": "NA",
    "botswana": "BW",
    "zimbabwe": "ZW",
    "zambia": "ZM",
    "mozambique": "MZ",
    "angola": "AO",
    "rwanda": "RW",
    "uganda": "UG",
    "senegal": "SN",
    "cameroon": "CM",
    "togo": "TG",
    "benin": "BJ",
    "mali": "ML",
    "burkina faso": "BF",
    "niger": "NE",
    "gabon": "GA",
    "madagascar": "MG",
    "mauritius": "MU",
    "eswatini": "SZ",
    "lesotho": "LS",
    "gambia": "GM",
    "guinea": "GN",
    "sierra leone": "SL",
    "liberia": "LR",
    "sudan": "SD",
    "somalia": "SO",
    "djibouti": "DJ",
    "eritrea": "ER",
    "chad": "TD",
    "congo": "CG",
    "democratic republic of the congo": "CD",
    "ivory coast": "CI",
    "cote d'ivoire": "CI",
}


def _country_code(value: str) -> str:
    key = (value or "").strip().lower()
    return _COUNTRY_TO_ISO.get(key, "AF")


def _industry_guess(name: str, aliases: str) -> str:
    blob = f"{name} {aliases}".lower()

    for hint, industry in _INDUSTRY_BY_HINT.items():
        if hint in blob:
            return industry

    return "brand"


# ---------------------------------------------------------------------------
# Сборка и валидация
# ---------------------------------------------------------------------------

_DENY_NAN = re.compile(r"^(nan|none|null|)$", re.IGNORECASE)


def _norm_key(brand: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", brand.lower())


def _clean_deny(deny: str) -> str:
    """Отсечь артефакты pandas: пустые ячейки читаются как 'nan'."""
    deny = (deny or "").strip()

    if _DENY_NAN.match(deny):
        return ""

    return deny


def build(dry_run: bool = False) -> int:
    rows: list[dict[str, str]] = []
    seen: dict[str, str] = {}
    problems: list[str] = []

    def add(
        brand: str, aliases: str, industry: str, country: str, deny: str, source: str
    ) -> None:
        brand = (brand or "").strip()
        aliases = (aliases or "").strip()

        if not brand or not aliases:
            return

        key = _norm_key(brand)

        if not key:
            return

        if key in seen:
            return  # дубликат: первый источник (курируемый список) главнее

        deny = _clean_deny(deny)

        try:
            re.compile(aliases)
        except re.error as exc:
            problems.append(f"{brand}: aliases_regex не компилируется ({exc})")
            return

        if deny:
            try:
                re.compile(deny)
            except re.error as exc:
                problems.append(f"{brand}: deny_regex не компилируется ({exc})")
                return

        seen[key] = source
        rows.append(
            {
                "brand": brand,
                "aliases_regex": aliases,
                "industry": industry or "brand",
                "country": (country or "AF").upper(),
                "deny_regex": deny,
                "search_hint": f"intitle:{brand}",
            }
        )

    # 1) курируемый список — приоритет
    for item in CATALOG:
        add(*item, source="curated")

    # 2) brand_filters.py
    for item in _load_from_brand_filters():
        add(*item, source="brand_filters")

    # 3) пример из репозитория (если есть)
    if EXAMPLE_CSV.exists():
        with EXAMPLE_CSV.open(encoding="utf-8", newline="") as fh:
            for rec in csv.DictReader(fh):
                add(
                    rec.get("brand", ""),
                    rec.get("aliases_regex", ""),
                    rec.get("industry", ""),
                    rec.get("country", ""),
                    rec.get("deny_regex", ""),
                    source="example",
                )

    by_country: dict[str, int] = {}
    by_industry: dict[str, int] = {}

    for row in rows:
        by_country[row["country"]] = by_country.get(row["country"], 0) + 1
        by_industry[row["industry"]] = by_industry.get(row["industry"], 0) + 1

    print(f"Брендов в каталоге: {len(rows)}")
    print(
        "По странам: "
        + ", ".join(
            f"{k}={v}" for k, v in sorted(by_country.items(), key=lambda x: -x[1])
        )
    )
    print(
        "По отраслям: "
        + ", ".join(
            f"{k}={v}" for k, v in sorted(by_industry.items(), key=lambda x: -x[1])
        )
    )

    if problems:
        print(f"[warn] проблемных записей: {len(problems)}")

        for p in problems:
            print("  -", p)

    if dry_run:
        print("[dry-run] файл не записан")
        return len(rows)

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)

    with OUT_CSV.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "brand",
                "aliases_regex",
                "industry",
                "country",
                "deny_regex",
                "search_hint",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"Записано: {OUT_CSV}")

    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run", action="store_true", help="показать результат, без записи CSV"
    )
    args = parser.parse_args()
    build(dry_run=args.dry_run)


if __name__ == "__main__":
    main()
