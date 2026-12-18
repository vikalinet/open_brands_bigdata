#!/usr/bin/env python3
"""Каталог африканских брендов: правила поиска, отсева мусора и OCR-проверки.

Только африканские компании (не Total/Shell/Carrefour/Uber и прочие
международные сети, работающие в Африке).

Поля:
  country  — подсказка для поиска, отсекает одноимённые сети других стран;
  match    — обязательное совпадение в названии/описании файла;
  deny     — известные ложные срабатывания (омонимы, чужие компании);
  ocr      — как название выглядит на вывеске; по нему проверяется сама картинка;
  ocr_case — True для коротких/неоднозначных имён (GAME, SPUR, UBA), чтобы
             не ловить обычные слова;
  context  — обязательные слова для омонимов (Engen = немецкий город).
"""

import os

BRANDS = {
    # ---------- телеком ----------
    "MTN": {
        "country": "South Africa",
        "match": r"\bMTN\b",
        "deny": (
            r"mountain|\bmtn\.|\bdiv\b|\binf\b|trail|hike|overlook|flax|" r"peak|summit"
        ),
        "ocr": r"\bMTN\b",
        "ocr_case": True,
    },
    "Vodacom": {
        "country": "South Africa",
        "match": r"vodacom",
        "deny": r"",
        "ocr": r"vodacom",
    },
    "Safaricom": {
        "country": "Kenya",
        "match": r"safaricom",
        "deny": r"",
        "ocr": r"safaricom",
    },
    "M-Pesa": {
        "country": "Kenya",
        "match": r"m[\s\-_]?pesa",
        "deny": r"",
        "ocr": r"m[\s\-]?pesa",
    },
    "Telkom": {
        "country": "South Africa",
        "match": r"\btelkom\b",
        "deny": r"telkomsel|telkom austria|pt telkom|uwaga|teletra|"
        r"polsk|poland|indonesia",
        "ocr": r"telkom",
    },
    "Cell C": {
        "country": "South Africa",
        "match": r"cell\s?c\b",
        "deny": r"",
        "ocr": r"cell\s?c",
    },
    "Ethio Telecom": {
        "country": "Ethiopia",
        "match": r"ethio\s?telecom|ethio\s?tele",
        "deny": r"",
        "ocr": r"ethio\s?tele",
    },
    "Glo": {
        "country": "Nigeria",
        "match": r"\bglo\b",
        "deny": r"glow|gloss|global",
        "ocr": r"\bGLO\b",
        "ocr_case": True,
    },
    "9mobile": {
        "country": "Nigeria",
        "match": r"9\s?mobile",
        "deny": r"",
        "ocr": r"9\s?mobile",
    },
    # ---------- банки ----------
    "Standard Bank": {
        "country": "South Africa",
        "match": r"standard\s*bank",
        "deny": r"standard\s*chartered",
        "ocr": r"standard\s?bank",
    },
    "FNB": {
        "country": "South Africa",
        "match": r"\bfnb\b|first\s*national\s*bank",
        "deny": r"aircraft|fokker|airlines|aviation|[a-z0-9]{2}-fnb|1st\s*natl|"
        r"michigan|actinia|algae|ulva|boops|anemona|padina|pittsburgh|"
        r"charlotte|west main|dinosaur|harrisburg|fiat|pegas|patinerama|"
        r"footprint|norse|financial\s*center|garfield|democrat|"
        r"folkeaksjonen|til mer bompenger|rock|stone|mineral|lichen",
        "ocr": r"\bfnb\b|first\s?national|eerste\s?nasionale",
        "context": r"bank|branch|building|stadium|tower|\batm\b|logo|"
        r"headquarters|financial|south africa|johannesburg|"
        r"pretoria|cape town|durban|soweto",
    },
    "Absa": {
        "country": "South Africa",
        "match": r"\babsa\b",
        "deny": r"",
        "ocr": r"\babsa\b",
    },
    "Nedbank": {
        "country": "South Africa",
        "match": r"nedbank",
        "deny": r"",
        "ocr": r"nedbank",
    },
    "Capitec": {
        "country": "South Africa",
        "match": r"capitec",
        "deny": r"",
        "ocr": r"capitec",
    },
    "Old Mutual": {
        "country": "South Africa",
        "match": r"old\s*mutual",
        "deny": r"",
        "ocr": r"old\s?mutual",
    },
    "Equity Bank": {
        "country": "Kenya",
        "match": r"equity\s*bank",
        "deny": r"home\s*equity|equity\s*release",
        "ocr": r"equity",
    },
    "KCB": {
        "country": "Kenya",
        "match": r"\bkcb\b|kenya commercial bank",
        "deny": r"",
        "ocr": r"\bKCB\b|kenya commercial",
        "ocr_case": True,
    },
    "Co-operative Bank": {
        "country": "Kenya",
        "match": r"co[\s\-]?operative\s*bank",
        "deny": r"",
        "ocr": r"co[\s\-]?op\w*\s?bank",
    },
    "GTBank": {
        "country": "Nigeria",
        "match": r"gt\s?bank|guaranty\s*trust",
        "deny": r"headshot|portrait|passport",
        "ocr": r"gt\s?bank|guaranty\s?trust",
    },
    "Access Bank": {
        "country": "Nigeria",
        "match": r"access\s*bank",
        "deny": r"",
        "ocr": r"access\s?bank",
    },
    "Zenith Bank": {
        "country": "Nigeria",
        "match": r"zenith\s*bank",
        "deny": r"",
        "ocr": r"zenith",
    },
    "UBA": {
        "country": "Nigeria",
        "match": r"\buba\b|united bank for africa",
        "deny": r"",
        # OCR склеивает слова: на вывесках читается как UBACards, UBAN
        "ocr": r"\bUBA|united bank for africa",
        "ocr_case": True,
    },
    "FirstBank": {
        "country": "Nigeria",
        "match": r"first\s?bank",
        "deny": r"first\s*national|1st",
        "ocr": r"first\s?bank",
    },
    "Ecobank": {
        "country": "Togo",
        "match": r"ecobank",
        "deny": r"",
        "ocr": r"eco\s?bank",
    },
    # ---------- ритейл ----------
    "Shoprite": {
        "country": "South Africa",
        "match": r"shop\s?rite",
        "deny": r"new jersey|\bnj\b|ewing|piscataway|rochelle|woolwich|"
        r"pennsylvania|connecticut|delaware|geograph",
        "ocr": r"shop\s?rite",
    },
    "Checkers": {
        "country": "South Africa",
        "match": r"\bcheckers\b",
        "deny": r"drive[\s\-]?in|chinese|draughts|chess|gameboard|hockey|\bahl\b|"
        r"charlotte|marquardt|rask|pooch|montgomery|betting|sayre|"
        r"museum of moscow|1919|rnzaf|red checkers|flying",
        "ocr": r"checkers",
    },
    "Pick n Pay": {
        "country": "South Africa",
        "match": r"pick\s?n\s?pay",
        "deny": r"",
        "ocr": r"pick\s?n\s?pay|\bpnp\b",
    },
    "Woolworths": {
        "country": "South Africa",
        "match": r"woolworths",
        "deny": r"australia|new zealand|\bnz\b",
        "ocr": r"woolworths",
        "context": r"woolworths",
    },
    "Massmart": {
        "country": "South Africa",
        "match": r"massmart",
        "deny": r"",
        "ocr": r"massmart",
    },
    "Game": {
        "country": "South Africa",
        "match": r"\bgame\b",
        "deny": r"video|board game|football|soccer|rugby|cricket|hunting|"
        r"game reserve|game drive|olympic|match",
        "ocr": r"\bGAME\b",
        "ocr_case": True,
        "context": r"store|shop|mall|retail|building|logo|centre|center",
    },
    "Makro": {
        "country": "South Africa",
        "match": r"\bmakro\b",
        "deny": r"",
        "ocr": r"makro",
    },
    "Clicks": {
        "country": "South Africa",
        "match": r"\bclicks\b",
        "deny": r"mouse|click|photograph",
        "ocr": r"\bCLICKS\b",
        "ocr_case": True,
        "context": r"store|shop|mall|pharmacy|retail|building|logo|centre|center",
    },
    "Choppies": {
        "country": "Botswana",
        "match": r"choppies",
        "deny": r"",
        "ocr": r"choppies",
    },
    "Melcom": {"country": "Ghana", "match": r"melcom", "deny": r"", "ocr": r"melcom"},
    # ---------- еда ----------
    "Nando's": {
        "country": "South Africa",
        "match": r"\bnando'?s\b",
        "deny": r"\.ogg|nl-nando",
        "ocr": r"nando",
    },
    "Steers": {
        "country": "South Africa",
        "match": r"\bsteers\b",
        "deny": r"",
        "ocr": r"steers",
    },
    "Spur": {
        "country": "South Africa",
        "match": r"\bspur\b",
        "deny": r"spur line|railway|mountain|spurgeon",
        "ocr": r"\bSPUR\b",
        "ocr_case": True,
        "context": r"restaurant|steak|ranch|mall|logo|building",
    },
    "Ocean Basket": {
        "country": "South Africa",
        "match": r"ocean\s*basket",
        "deny": r"",
        "ocr": r"ocean\s?basket",
    },
    "Chicken Republic": {
        "country": "Nigeria",
        "match": r"chicken\s*republic",
        "deny": r"",
        "ocr": r"chicken\s?republic",
    },
    "Java House": {
        "country": "Kenya",
        "match": r"java\s*house",
        "deny": r"java island|programming|javascript",
        "ocr": r"java\s?house",
    },
    # ---------- топливо, промышленность ----------
    "Engen": {
        "country": "South Africa",
        "match": r"\bengen\b",
        "deny": r"baden|konstanz|hauptstra|mariä|stadtpark|sporngasse|"
        r"peterstra|lupfenstra|breitestra|notgeld|wappen|schoren|"
        r"autobahn|viadukt|staatsarchiv|kirche",
        "ocr": r"\bengen\b",
        "context": r"petrol|filling|forecourt|\bpump\b|fuel|garage|\bgas\b|station|oil",
    },
    "Sasol": {
        "country": "South Africa",
        "match": r"sasol",
        "deny": r"tigers|commando|flying|delfin|emblem|whistleblower|\bsadf\b",
        "ocr": r"sasol",
    },
    "Oando": {"country": "Nigeria", "match": r"oando", "deny": r"", "ocr": r"oando"},
    "Dangote": {
        "country": "Nigeria",
        "match": r"dangote",
        "deny": r"",
        "ocr": r"dangote",
    },
    # ---------- авиакомпании ----------
    "Ethiopian Airlines": {
        "country": "Ethiopia",
        "match": r"ethiopian\s*airlines",
        "deny": r"",
        "ocr": r"ethiopian",
    },
    "Kenya Airways": {
        "country": "Kenya",
        "match": r"kenya\s*airways",
        "deny": r"",
        "ocr": r"kenya\s?airways",
    },
    "South African Airways": {
        "country": "South Africa",
        "match": r"south\s*african\s*airways|\bsaa\b",
        "deny": r"",
        "ocr": r"south\s*african\s*airways",
    },
    # ---------- медиа и e-commerce ----------
    "MultiChoice": {
        "country": "South Africa",
        "match": r"multi\s?choice",
        "deny": r"",
        "ocr": r"multi\s?choice",
    },
    "DStv": {
        "country": "South Africa",
        "match": r"\bdstv\b",
        "deny": r"",
        "ocr": r"\bdstv\b",
    },
    "Jumia": {"country": "Nigeria", "match": r"jumia", "deny": r"", "ocr": r"jumia"},
    # ---------- новые af / zu / xh (названия) ----------
    # Afrikaans
    "Veldskoen": {
        "country": "South Africa",
        "match": r"\bveldskoen\b",
        "deny": r"",
        "ocr": r"veldskoen",
    },
    "Boerboel Wear": {
        "country": "South Africa",
        "match": r"boerboel",
        "deny": r"\bdog\b|puppy|breed|kennel|canine|puppies",
        "ocr": r"boerboel",
        "context": r"wear|apparel|clothing|brand|logo|shirt|cap|outdoor|shop|store",
    },
    "Klipdrift": {
        "country": "South Africa",
        "match": r"klipdrift",
        "deny": r"",
        "ocr": r"klipdrift",
    },
    "Nederburg": {
        "country": "South Africa",
        "match": r"nederburg",
        "deny": r"",
        "ocr": r"nederburg",
    },
    "Meerlust": {
        "country": "South Africa",
        "match": r"meerlust",
        "deny": r"",
        "ocr": r"meerlust",
    },
    "Klein Constantia": {
        "country": "South Africa",
        "match": r"klein\s*constantia",
        "deny": r"",
        "ocr": r"klein\s*constantia",
    },
    "Spoornet": {
        "country": "South Africa",
        "match": r"spoornet",
        "deny": r"",
        "ocr": r"spoornet",
    },
    "KykNET": {
        "country": "South Africa",
        "match": r"kyk\s*net",
        "deny": r"",
        "ocr": r"kyk\s*net",
    },
    "Weg!": {
        "country": "South Africa",
        "match": r"\bweg\b",
        "deny": r"\broad\b|street|german|autobahn|motorway|highway",
        "ocr": r"\bweg\b",
        "context": r"magazine|tydskrif|travel|reis|cover|logo|publisher|media",
    },
    "Huisgenoot": {
        "country": "South Africa",
        "match": r"huisgenoot",
        "deny": r"",
        "ocr": r"huisgenoot",
    },
    "Rapport": {
        "country": "South Africa",
        "match": r"\brapport\b",
        "deny": r"relationship|police|accident|report card",
        "ocr": r"rapport",
        "context": r"newspaper|koerant|news|headline|logo|media|publisher",
    },
    "Netwerk24": {
        "country": "South Africa",
        "match": r"netwerk\s*24",
        "deny": r"",
        "ocr": r"netwerk\s*24",
    },
    "Biltong Makers": {
        "country": "South Africa",
        "match": r"biltong",
        "deny": r"recipe|homemade|drying|dried meat",
        "ocr": r"biltong",
        "context": r"brand|maker|shop|store|snack|packaging|logo|product",
    },
    "Ouma Rusks": {
        "country": "South Africa",
        "match": r"\bouma\b",
        "deny": r"grandmother|oma\b|elderly",
        "ocr": r"ouma",
        "context": r"rusk|food|bakery|brand|packaging|logo|biscuit",
    },
    "Koo": {
        "country": "South Africa",
        "match": r"\bkoo\b",
        "deny": r"cook|kooiker",
        "ocr": r"\bkoo\b",
        "context": r"food|can|bean|brand|logo|shop|store|product|packaging",
    },
    "Bokomo": {
        "country": "South Africa",
        "match": r"bokomo",
        "deny": r"",
        "ocr": r"bokomo",
    },
    "Tafel Lager": {
        "country": "Namibia",
        "match": r"tafel",
        "deny": r"tafelberg|table|dining|furniture",
        "ocr": r"tafel",
        "context": r"lager|beer|beverage|brand|logo|brewery|bottle",
    },
    "Windhoek Lager": {
        "country": "Namibia",
        "match": r"windhoek",
        "deny": r"city|street|church|airport|station|cathedral",
        "ocr": r"windhoek",
        "context": r"lager|beer|beverage|brand|logo|brewery|bottle",
    },
    "Springbok": {
        "country": "South Africa",
        "match": r"\bspringbok\b",
        "deny": r"antelope|animal|herd|wildlife|kruger|park|nature",
        "ocr": r"springbok",
        "context": r"jersey|shirt|sports|rugby|brand|logo|apparel|store|shop",
    },
    "Lekker": {
        "country": "South Africa",
        "match": r"\blekker\b",
        "deny": r"\bnice\b|\btasty\b|\bgood\b",
        "ocr": r"lekker",
        "context": r"brand|food|snack|shop|store|logo|packaging|restaurant|bakery|cafe",
    },
    "BraaiBoy": {
        "country": "South Africa",
        "match": r"braai\s*boy",
        "deny": r"",
        "ocr": r"braai\s*boy",
    },
    "Boschendal": {
        "country": "South Africa",
        "match": r"boschendal",
        "deny": r"",
        "ocr": r"boschendal",
    },
    "Vergelegen": {
        "country": "South Africa",
        "match": r"vergelegen",
        "deny": r"",
        "ocr": r"vergelegen",
    },
    "Kwagga": {
        "country": "South Africa",
        "match": r"\bkwagga\b",
        "deny": r"quagga|zebra|animal|extinct|herd",
        "ocr": r"kwagga",
        "context": r"brand|sports|gear|clothing|logo|shop|store|apparel",
    },
    # Zulu
    "Ubuntu": {
        "country": "South Africa",
        "match": r"\bubuntu\b",
        "deny": r"philosophy|people|community|person|humanity|village|surname|"
        r"screenshot|screen shot|desktop|wallpaper|presentation|slide|"
        r"wikiversity|wikiversité|cours|course|tutorial",
        "ocr": r"ubuntu",
        "context": (
            r"linux|canonical|software|operating system|computer|desktop|"
            r"server|tech|logo"
        ),
    },
    "Bayede!": {
        "country": "South Africa",
        "match": r"bayede",
        "deny": r"",
        "ocr": r"bayede",
        "context": r"wine|beverage|craft|luxury|logo|brand|royal|zulu",
    },
    "iFele": {
        "country": "South Africa",
        "match": r"\bifele\b",
        "deny": r"skin|animal|hide",
        "ocr": r"ifele",
        "context": r"fashion|footwear|shoe|leather|brand|logo|shop",
    },
    "uShaka Marine World": {
        "country": "South Africa",
        "match": r"u\s*shaka",
        "deny": r"king shaka|airport|warrior|statue|zulu",
        "ocr": r"shaka",
        "context": r"marine|world|aquarium|durban|tourism|park|logo|entertainment",
    },
    "Inyathi": {
        "country": "South Africa",
        "match": r"inyathi",
        "deny": r"buffalo|animal|herd|wildlife",
        "ocr": r"inyathi",
        "context": r"automotive|offroad|gear|vehicle|brand|logo|4x4|safari",
    },
    "Thula Thula": {
        "country": "South Africa",
        "match": r"thula\s*thula",
        "deny": r"",
        "ocr": r"thula\s*thula",
        "context": r"lodge|safari|game reserve|hospitality|hotel|eco|tourism|logo",
    },
    "Imbizo": {
        "country": "South Africa",
        "match": r"imbizo",
        "deny": r"wikimedia|wikipedia|political|politics|anc|rally|protest|"
        r"traditional|king|royal",
        "ocr": r"imbizo",
        "context": (
            r"conference|event|gathering|hospitality|restaurant|hotel|"
            r"tourism|logo|wine"
        ),
    },
    "Iziko": {
        "country": "South Africa",
        "match": r"iziko",
        "deny": r"",
        "ocr": r"iziko",
        "context": r"museum|gallery|heritage|cape town|culture|logo|building",
    },
    "Siyaya": {
        "country": "South Africa",
        "match": r"siyaya",
        "deny": r"",
        "ocr": r"siyaya",
        "context": r"media|education|transport|brand|logo|school|bus|taxi",
    },
    "Mzansi Magic": {
        "country": "South Africa",
        "match": r"mzan[sz]i\s*magic",
        "deny": r"",
        "ocr": r"mzan[sz]i\s*magic",
        "context": r"tv|television|channel|dstv|media|logo|show",
    },
    "KwaZulu": {
        "country": "South Africa",
        "match": r"kwa\s*zulu",
        "deny": r"zulu people|warrior|dance|battle|history",
        "ocr": r"kwa\s*zulu",
        "context": r"tourism|brand|logo|province|region|hotel|sign",
    },
    "Isibindi": {
        "country": "South Africa",
        "match": r"isibindi",
        "deny": r"",
        "ocr": r"isibindi",
        "context": r"tourism|foundation|conservation|brand|logo|hotel|safari",
    },
    "Nkosi": {
        "country": "South Africa",
        "match": r"\bnkosi\b",
        "deny": r"\bgod\b|lord|king|chief|church|surname",
        "ocr": r"nkosi",
        "context": r"apparel|lifestyle|clothing|brand|logo|fashion|shop",
    },
    "Amasi": {
        "country": "South Africa",
        "match": r"\bamasi\b",
        "deny": r"",
        "ocr": r"amasi",
        "context": r"milk|dairy|yogurt|food|brand|packaging|logo|product",
    },
    "Indaba": {
        "country": "South Africa",
        "match": r"\bindaba\b",
        "deny": (
            r"wikimedia|wikipedia|wiki indaba|wikimania|political|politics|"
            r"anc|rally|protest"
        ),
        "ocr": r"indaba",
        "context": r"conference|event|wine|hospitality|hotel|tourism|media|logo|expo",
    },
    "Vuma": {
        "country": "South Africa",
        "match": r"\bvuma\b",
        "deny": r"agree|song|music",
        "ocr": r"vuma",
        "context": r"fiber|internet|telecom|network|logo|isp|broadband",
    },
    "Jabu": {
        "country": "South Africa",
        "match": r"\bjabu\b",
        "deny": r"person|singer|actor|surname",
        "ocr": r"jabu",
        "context": r"snack|food|brand|shop|store|logo|packaging",
    },
    "Zululand": {
        "country": "South Africa",
        "match": r"zululand",
        "deny": r"map|landscape|hills|nature|park|battle",
        "ocr": r"zululand",
        "context": r"tourism|beverage|brand|logo|hotel|region|chamber|business",
    },
    "Bheka": {
        "country": "South Africa",
        "match": r"bheka",
        "deny": r"look|see|observe",
        "ocr": r"bheka",
        "context": r"security|camera|tech|surveillance|logo|brand",
    },
    "Khuluma": {
        "country": "South Africa",
        "match": r"khuluma",
        "deny": r"",
        "ocr": r"khuluma",
        "context": r"telecom|communication|network|logo|brand|radio",
    },
    # Xhosa
    "MaXhosa Africa": {
        "country": "South Africa",
        "match": r"ma\s*xhosa",
        "deny": r"",
        "ocr": r"maxhosa",
        "context": r"fashion|knitwear|brand|logo|designer|clothing",
    },
    "Lukhanyo Mdingi": {
        "country": "South Africa",
        "match": r"lukhanyo\s*mdingi",
        "deny": r"",
        "ocr": r"lukhanyo",
        "context": r"fashion|designer|brand|logo|clothing",
    },
    "Qhubeka": {
        "country": "South Africa",
        "match": r"qhubeka",
        "deny": r"",
        "ocr": r"qhubeka",
        "context": r"bicycle|bike|mobility|ngo|charity|logo|brand",
    },
    "Ndalo Media": {
        "country": "South Africa",
        "match": r"ndalo",
        "deny": r"",
        "ocr": r"ndalo",
        "context": r"media|publishing|magazine|brand|logo|book",
    },
    "Khaya": {
        "country": "South Africa",
        "match": r"\bkhaya\b",
        "deny": r"village|surname|person|tree",
        "ocr": r"khaya",
        "context": r"home|house|real estate|property|modular|brand|logo|construction",
    },
    "Ithemba": {
        "country": "South Africa",
        "match": r"ithemba",
        "deny": r"",
        "ocr": r"ithemba",
        "context": r"health|healthcare|lab|laboratory|clinic|ngo|logo|brand",
    },
    "Uxolo": {
        "country": "South Africa",
        "match": r"\buxolo\b",
        "deny": r"",
        "ocr": r"uxolo",
        "context": r"spa|wellness|cosmetic|beauty|brand|logo|peace",
    },
    "Buntu": {
        "country": "South Africa",
        "match": r"\bbuntu\b",
        "deny": r"linux|software|computer|operating system",
        "ocr": r"buntu",
        "context": r"cosmetic|skincare|beauty|brand|logo|skin",
    },
    "Xanadu": {
        "country": "South Africa",
        "match": r"xanadu",
        "deny": r"movie|film|coleridge|poem|palace|place|citizen kane",
        "ocr": r"xanadu",
        "context": r"craft|handicraft|retail|shop|store|brand|logo|south africa|xhosa",
    },
    "Ncinci": {
        "country": "South Africa",
        "match": r"ncinci",
        "deny": r"",
        "ocr": r"ncinci",
        "context": r"kids|children|apparel|clothing|brand|logo|shop",
    },
    "Sisonke": {
        "country": "South Africa",
        "match": r"sisonke",
        "deny": r"",
        "ocr": r"sisonke",
        "context": r"finance|cooperative|bank|investment|logo|brand",
    },
    "Masakhane": {
        "country": "South Africa",
        "match": r"masakhane",
        "deny": r"",
        "ocr": r"masakhane",
        "context": r"construction|community|build|housing|logo|brand",
    },
    "Phambili": {
        "country": "South Africa",
        "match": r"phambili",
        "deny": r"",
        "ocr": r"phambili",
        "context": r"logistics|consulting|transport|brand|logo|forward",
    },
    "Camagu": {
        "country": "South Africa",
        "match": r"camagu",
        "deny": r"",
        "ocr": r"camagu",
        "context": r"wellness|cultural|brand|logo|spa|heritage",
    },
    "Kwelanga": {
        "country": "South Africa",
        "match": r"kwelanga",
        "deny": r"",
        "ocr": r"kwelanga",
        "context": r"solar|energy|tech|logo|panel|power",
    },
    "Naledi": {
        "country": "South Africa",
        "match": r"\bnaledi\b",
        "deny": r"person|woman|man|actress|singer|surname",
        "ocr": r"naledi",
        "context": r"publishing|hospitality|hotel|book|magazine|brand|logo",
    },
    "Gxotha": {
        "country": "South Africa",
        "match": r"gxotha",
        "deny": r"",
        "ocr": r"gxotha",
        "context": r"pest|control|agriculture|logo|brand|exterminat",
    },
    "Qaphela": {
        "country": "South Africa",
        "match": r"qaphela",
        "deny": r"",
        "ocr": r"qaphela",
        "context": r"security|safety|gear|logo|brand|ppe",
    },
    "Xola": {
        "country": "South Africa",
        "match": r"\bxola\b",
        "deny": r"person|name|singer|surname",
        "ocr": r"xola",
        "context": r"hotel|retreat|lodge|hospitality|brand|logo|spa",
    },
    "Chuma": {
        "country": "South Africa",
        "match": r"\bchuma\b",
        "deny": r"person|name|surname",
        "ocr": r"chuma",
        "context": r"finance|investment|capital|brand|logo|fund",
    },
}

LANGUAGE_NAMES = {"af": "Afrikaans", "zu": "Zulu", "xh": "Xhosa", "st": "Sesotho"}

BRAND_LANGUAGE_CODES = {
    "af": (
        "Veldskoen",
        "Boerboel Wear",
        "Klipdrift",
        "Nederburg",
        "Meerlust",
        "Klein Constantia",
        "Spoornet",
        "KykNET",
        "Weg!",
        "Huisgenoot",
        "Rapport",
        "Netwerk24",
        "Biltong Makers",
        "Ouma Rusks",
        "Koo",
        "Bokomo",
        "Tafel Lager",
        "Windhoek Lager",
        "Springbok",
        "Lekker",
        "BraaiBoy",
        "Boschendal",
        "Vergelegen",
        "Kwagga",
    ),
    "zu": (
        "Ubuntu",
        "Bayede!",
        "iFele",
        "uShaka Marine World",
        "Inyathi",
        "Thula Thula",
        "Imbizo",
        "Iziko",
        "Siyaya",
        "Mzansi Magic",
        "KwaZulu",
        "Isibindi",
        "Nkosi",
        "Amasi",
        "Indaba",
        "Vuma",
        "Jabu",
        "Zululand",
        "Bheka",
        "Khuluma",
    ),
    "xh": (
        "MaXhosa Africa",
        "Lukhanyo Mdingi",
        "Qhubeka",
        "Ndalo Media",
        "Khaya",
        "Ithemba",
        "Uxolo",
        "Buntu",
        "Xanadu",
        "Ncinci",
        "Sisonke",
        "Masakhane",
        "Phambili",
        "Camagu",
        "Kwelanga",
        "Gxotha",
        "Qaphela",
        "Xola",
        "Chuma",
    ),
    "st": ("Naledi",),
}

BRAND_LANGUAGES = {
    brand: (code, LANGUAGE_NAMES[code])
    for code, brands in BRAND_LANGUAGE_CODES.items()
    for brand in brands
}

# Мусор, не зависящий от бренда: карты, схемы, газетные вырезки, банкноты,
# чеки, марки, постеры, векторные логотипы. Для датасета фотографий бесполезно.
GLOBAL_DENY = (
    r"\.svg|map of|\bmap\b|floor ?plan|site ?plan|diagram|newspaper|clipping|"
    r"banknote|cheque|check\b|coin\b|stamp\b|poster|screenshot|"
    r"slide|presentation|powerpoint|keynote|screen ?shot|wallpaper|vector|"
    r"clipart|clip art|mockup|render|illustration|drawing|book cover|"
    r"magazine cover|leaflet|brochure|wiki indaba|wikimania|"
    r"coat of arms|wappen"
)


def dataset_dir(root=None):
    """Каталог с датасетом: сначала OCR-версия, затем обычная.

    Используется как дефолт в легаси-инструментах (notes/legacy_tools),
    чтобы скрипты работали и в проекте, и в распакованном архиве.
    """
    root = root or os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    )
    for name in ("african_brands_ocr", "african_brands"):
        path = os.path.join(root, "data", name)
        if os.path.isdir(path):
            return path
    return os.path.join(root, "data", "african_brands_ocr")


def is_relevant(brand, text, raw=None):
    """text — нормализованный (lower) title + описание + категории."""
    import re

    if re.search(GLOBAL_DENY, text):
        return False

    rule = BRANDS.get(brand)
    if not rule:
        return True

    match, deny = rule["match"], rule.get("deny", "")
    target = raw if (rule.get("ocr_case") and raw) else text
    flags = 0 if rule.get("ocr_case") else re.IGNORECASE

    if not re.search(match, target, flags):
        return False
    if deny and re.search(deny, text):
        return False
    ctx = rule.get("context")
    if ctx and not re.search(ctx, text):
        return False
    return True


def ocr_matches(brand, ocr_text):
    """True, если распознанный на картинке текст содержит название бренда."""
    import re

    rule = BRANDS.get(brand)
    if not rule:
        return False
    pattern = rule.get("ocr")
    if not pattern:
        return False
    flags = 0 if rule.get("ocr_case") else re.IGNORECASE
    return bool(re.search(pattern, ocr_text or "", flags))
