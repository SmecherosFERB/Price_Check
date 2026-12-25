"""Titles seen in real stores and ads, with the answer a person would give."""
import pytest

import db
import stores
from app import sh_reject_reason
from matching import correct_query, parse_price, reject_reason

OK = [
    ("televizor lg oled 55", "Televizor LG OLED55B6ELC 55inch 138cm OLED 4K 120Hz Negru"),
    ("televizor lg oled 55", "LG 55EG910V - Televizor OLED 3D curbat 139 cm, Full HD"),
    ("televizor lg oled 55", "Televizor LG OLED, 139 cm"),
    ("samsung galaxy s24 256gb", "Samsung S24 5G 256 GB Yelow Titanium"),
    ("samsung 990 pro 1tb", "SAMSUNG 1TB 990 PRO M.2 PCIe M.2 2280 MZ-V9P1T0BW"),
    ("samsung 990 pro 1tb", "SSD 990 PRO 1TB PCI Express 4.0 x4 M.2 2280"),
    ("airpods pro 2", "Casti Apple Airpods 2 Pro sigilate"),
    ("galaxy watch 7", "Samsung Galaxy Watch 7, 44 mm, GPS, Silver aluminum case, Silver strap"),
    ("xiaomi 14t pro", "Vând Xiaomi 14T Pro 512GB – Titan Black + 5 Huse"),
    ("macbook air m3", "MacBook Air 13, M3 + Husa protectie"),
    ("iphone 13", "Iphone 13, cutie, accesorii"),
    ("aspirator robot", "Robot de Aspirare Xiaomi Vacuum 5 Pro EU 20000Pa Statie Automata Alb"),
    ("msi b650 tomahawk", "Placa de baza MSI B650 Tomahawk WiFi"),
    ("rtx 4060", "Placa video Gigabyte GeForce RTX 4060 EAGLE OC 8GB"),
    ("rtx 4060", "RTX 4060 testata pe PC, impecabila"),
    ("corsair ddr5 32gb", "Memorie laptop Corsair Vengeance DDR5 32GB"),
    ("laptop rtx 4060", "Laptop Asus TUF A15 RTX 4060 16GB RAM 512GB SSD"),
]
NOT_OK = [
    ("canon eos r50", "Canon EOS R50V Aparat Foto Mirrorless 24MP Body", "other model"),
    ("frigider samsung", "Frigider Samus SW064E, mic, cu 1 usa", "other model"),
    ("frigider samsung", "Placă frigider Samsung", "accessory"),
    ("televizor lg oled 55", "Televizor LG OLED65C41LA 65inch", "other model"),
    ("iphone 13", "Placa de baza iphone 13", "accessory"),
    ("iphone 13", "Cutie de iphone 13", "accessory"),
    ("ps5 slim", "PS5 Slim Disc Horizontal Stand High & Low", "accessory"),
    ("ps5 slim", "Ventilator PS5 slim", "accessory"),
    ("macbook air m3", 'Spigen Thin Fit, crystal clear - Macbook Air 15" M3/M2', "accessory"),
    ("garmin fenix 7", "Garmin QuickFit 22 Curea Smartwatch Fenix 7 Silicon Flame Red", "accessory"),
    ("rtx 4060", 'Gigabyte G5 Laptop 15.6" i5-12500H GeForce RTX 4060 16GB RAM 512GB SSD', "computer that contains it"),
    ("samsung 990 pro 1tb", "PC Gaming RTX 5080 32 GB si 1 TB SSD Samsung 990 pro", "computer that contains it"),
]


@pytest.mark.parametrize("query,title", OK)
def test_real_product_is_kept(query, title):
    assert reject_reason(title, query, False) is None


@pytest.mark.parametrize("query,title,reason", NOT_OK)
def test_something_else_is_left_out(query, title, reason):
    assert reject_reason(title, query, False) == reason


def test_copies_are_not_the_product():
    assert sh_reject_reason("Casti over ear Sony WH-1000XM5 nu sunt originale") == "not original"
    assert sh_reject_reason("Casti Sony WH-1000XM5 originale") is None


# ---------- Dedeman: the decimals are in a separate element and only discounts are marked "finalPrice" ----------

CARD = """<div class="item product product-item"><div class="product-item-info">
<a class="product-item-link" href="/ro/p/{n}">Televizor {n}</a><div class="price-box">{price}</div>
<span class="text-availability">Disponibil online</span></div></div>"""
FULL = """<span class="final-price"><span data-price-amount="2049.00" data-price-type="oldPrice">
<span class="price">2049.<span>00</span> <span>lei</span></span></span></span>"""
SALE = """<span class="old-price"><span data-price-amount="2699.00" data-price-type="oldPrice">2699.</span></span>
<span class="special-price"><span data-price-amount="2299.01" data-price-type="finalPrice">2299.</span></span>"""


def test_dedeman_prices():
    html = ('<li class="product-item"><a class="product-name"></a></li>'
            + CARD.format(n=1, price=FULL) + CARD.format(n=2, price=SALE))
    items = stores.parse_store("magento", html, "https://www.dedeman.ro/")
    assert [(i["price"], i["old_price"]) for i in items] == [(2049.0, None), (2299.01, 2699.0)]


def test_price_with_decimals_apart():
    assert parse_price("2049. 00 lei") == 2049.0
    assert parse_price("2299. 01 lei /bucată") == 2299.01


def test_wrong_dedeman_history_is_removed_once():
    url = "https://www.dedeman.ro/x"
    row = [{"title": "TV", "price": 90, "store": "Dedeman", "url": url}]
    db.set_value("fixed_dedeman_prices", False)
    db.record_prices(row)
    db.forget_wrong_prices()
    assert not db.q("SELECT 1 FROM prices WHERE url=?", (url,))
    db.record_prices(row)  # later prices stay
    db.forget_wrong_prices()
    assert db.q("SELECT 1 FROM prices WHERE url=?", (url,))


@pytest.mark.parametrize("query,title,ok", [
    # another brand, when the only number in the search is a size
    ("masina de spalat lg 9kg", "Masina de spalat rufe frontala Samus WSNDI-9141, 9 kg, 1400 rpm", False),
    ("masina de spalat lg 9kg", "Masina de Spalat Rufe Frontala LG F2X50S9TLB 9KG 1200RPM", True),
    # "with a battery" describes the drill
    ("bormasina bosch", "Bormașină cu acumulator Bosch, 12V", True),
    ("bormasina bosch", "Bormașină pe acumulator Bosch EasyDrill 18V-40", True),
    ("bormasina bosch", "Acumulatori ( baterii ) bormasina filetanta BOSCH", False),
    ("bormasina bosch", "Bormasina de jucarie Theo Klein Bosch, verde si negru", False),
    # games and parts for a console
    ("nintendo switch 2", "Street fighter 6 Nintendo switch 2", False),
    ("nintendo switch 2", "Resident Evil Requiem – Nintendo Switch 2", False),
    ("nintendo switch 2", "Camera Nintendo Switch 2", False),
    ("nintendo switch 2", "Vand urgent consola Nintendo Switch 2", True),
    ("nintendo switch 2", "Consola NINTENDO Switch 2, Joy-Con + Mario Kart World , sigilat", True),
    ("zelda nintendo switch", "The Legend of Zelda Ocarina of Time Nintendo Switch 2", True),
    ("ps5", "God of War Ragnarok PlayStation 5", False),
    ("ps5", "Consola Sony PlayStation 5 Slim", True),  # the PS5 sold today
    ("ps5 slim", "Consola Sony PlayStation 5 Slim 1TB", True),
    # tablets: the size can be anywhere
    ("ipad air 11", "Apple iPad Air M4 Tableta 11\" Wi-Fi 128GB Starlight", True),
    ("ipad air 11", "Apple iPad Air M4 Tableta 13\" Wi-Fi 128GB Starlight", False),
    ("ipad air 11", "iPad Air M4, 11\", 128GB, Wi-Fi, Violet", True),
    ("macbook air 13", "Laptop Apple MacBook Air M3 13.6\" 8GB 256GB", True),
    ("macbook air 13", "Laptop Apple MacBook Air M3 15.3\" 8GB 256GB", False),
    ("macbook pro 14", "Apple MacBook Pro 14 M4 Pro 24GB 512GB", True),
    ("macbook pro 14", "Apple MacBook Pro 16-inch M4 Pro 24GB 512GB", False),
    ("ipad air 11", "Magic Keyboard Apple iPad Air 11-inch M3", False),
    ("tableta samsung tab s9", "Creion Stylus Samsung Galaxy Tab S9 Bluetooth Bej", False),
    ("tastatura logitech", "Tastatura Logitech MX Keys", True),
    ("kindle paperwhite", "Ebook Reader amazon kindle paperwhite 12 gen 7” husa orginala inclusa 16gb", True),
    # what comes with something else, or is wanted in exchange
    ("mouse logitech mx master 3s", "Laptop Xiaomi REDMI Book 16 + Mouse Logitech MX Master 3S", False),
    ("ryzen 7 7800x3d", "Ryzen 7 7700x schimb cu ryzen 7 7800x3d sau 9800x3d", False),
    ("ryzen 7 7800x3d", "Schimb/Vand AMD Ryzen 7 7800X3D + Diferenta", True),
    ("aspirator vertical dyson v15", "Perie cu peri aspri pentru aspiratoarele verticale V7, V8, V11, V15 Dyson", False),
    ("laptop gaming asus rog g16", "Laptop pentru gaming ASUS ROG G16 G614", True),
    ("samsung galaxy tab a9", "Tableta pentru copii Samsung Galaxy Tab A9", True),
    ("samsung galaxy tab a9", "Husa pentru copii Samsung Galaxy Tab A9", False),
    ("aspirator dyson v15", "Aspirator vertical Dyson V15 Detect Submarine", True),
    ("kindle paperwhite 12", "eBook reader Amazon Kindle Paperwhite 2024 (12th Gen) 16GB", True),
    ("kindle paperwhite 12", "eBook reader Amazon Kindle Paperwhite 2021 (11th Gen) 8GB", False),
    ("samsung tv 2024", "Televizor Samsung QE55 2024", True),
    ("rtx 5070 ti", "Nvidia RTX 5070Ti", True),
    ("rtx 5070ti", "Placa video ASUS TUF Gaming GeForce RTX™ 5070 Ti White OC", True),
    ("rtx 4060", "rtx 4060ti 8gb impecabila", False),
    ("rtx 5070", "Placa video RTX™ 5070Ti", False),
    ("rx 7800 xt", "Sapphire Radeon RX 7800XT 16GB", True),
    ("ryzen 7 7800x3d", "Procesor AMD Ryzen™ 7 7800X3D, 104MB", True),
    ("ryzen 7 7800x3d", "Procesor Amd Ryzen 7800x3D", True),
    ("ryzen 7 7800x3d", "Procesor Amd Ryzen 7 9800x3D", False),
    ("casti sony wh-1000xm5", "Casti Sony WH-1000XM5SA / OverEar / Black", True),
    ("casti sony wh-1000xm5", "Casti Sony WH-1000XM4B", False),
    ("iphone 16 pro max 256gb", "Iphone 16 Pro Max 256GB•Bateria 90%•Amanet", True),
    ("redmi note 14 pro", "Vand Sau Schimb Redmi Note 14 PRO 5G Black 256Gb", True),
    ("iphone 13", "Vand sau schimb iphone 13 pro 128 gb", False),
    ("ryzen 7 7800x3d", "Ryzen 7 7700x schimb cu ryzen 7 7800x3d", False),
    ("airpods pro 2", "AirPods Pro gen. 2", True),
    ("airpods pro 2", "Casti AirpodsPro 2 NOI", True),
    ("airpods pro 2", "2 bucati Airpods Pro 3 ANC", False),
    ("ipad air 11", "IPadAir 11 M3 128Gb", True),
    ("gopro hero 13", "GO PRO 13 Hero Black nou", True),
    ("xbox series x", "Amanet F28: Consola Xbox Series X 1TB", True),
    ("xbox series x", "X box Series X 1TB", True),
    ("aer conditionat 12000 btu", "Aer Conditionat Gree Bora A4 12000BTU, Inverter", True),
    ("aer conditionat 12000 btu", "Montaj aer condiționat 9000-12000 btu, igienizare", False),
    ("redmi note 14 pro", "Redmi Note 14 Pro IMPECABIL 7 HUSE", True),
    ("redmi note 14 pro", "Redmi Note 14 Pro husa silicon", False),
    ("huse iphone 15", "Husa Spigen Liquid Air pentru iPhone 15 Negru", True),
    ("husa iphone 15", "Spigen Husa iPhone 15 transparenta", True),
    ("husa iphone 15", "Folie sticla iPhone 15", False),
    ("husa iphone 15", "Husa iPhone 15 Pro Max", False),
    ("husa iphone 15", "Huse IPhone 15PROMAX. Toate", False),
    ("husa iphone 15", "Apple iPhone 15 128GB negru + husa", False),
    ("incarcator samsung 45w", "Adaptor încărcător original Samsung 45W NOU", True),
    ("incarcator samsung 45w", "Set Incarcator retea Super Fast Charge SAMSUNG USB-C 45W", True),
    ("incarcator samsung 45w", "Cablu USB-C Samsung 45W", False),
    ("baterie externa 20000mah", "Acumulator extern Tellur | Baterie externa | 20000 mAh", True),
    ("baterie externa 20000mah", "Suport baterie externa 20000mAh", False),
    ("ps5 dualsense", "Controller Wireless Sony DualSense pentru PS5 Gri Camuflaj", True),
    ("ps5 dualsense", "Vand controller PS5 Dualsense alb", True),
    ("ps5 dualsense", "Husa controller PS5 DualSense", False),
    ("volan logitech g29", "Stand dedicat pentru Volan Logitech G29 Driving Force", False),
    ("carcasa pc", "Carcasa PC Montech X3 Glass ATX Midi-Tower RGB Tempered Glass Alb", True),
    ("cablu usb c", "Incarcator de retea 20 W cu cablu USB-C, Baseus", False),
    ("iphone 15 128gb negru", "iPhone 15, negru, memorie 128Gb, baterie 88%,iOS 27, husa, frumos", True),
    ("memorie ram ddr5 32gb", "Kit Memorie RAM Kingston FURY Beast 32GB (2x16GB) DDR5 5600MHz", True),
    ("placa de baza b650", "Placa de baza Gigabyte B650M D3HP AM5", True),
    ("placa de baza b650", "Placa de baza Gigabyte B850M", False),
    ("sursa 850w", "Sursa MSI MAG A850w", True),
    ("macbook air m2", "MacBook Air13 M2", True),
    ("macbook air m2", "Macbook Air A1466 2017, SSD M2 128gb, RAM 8gb", False),
    ("macbook air m2", "Hub Satechi Slim MacBook Air M2 Gri", False),
    ("nintendo switch oled", "Nou! Consolă Nintendo Switch OLED Modată, Jocuri Mario, Zelda, Card 512GB", True),
    ("cuptor cu microunde", "Cuptor Microunde Gorenje MO20A3B 20L 800W", True),
    ("uscator de rufe", "Uscator De Rufe Candy RapidO 9Kg Clasa A++ Wi-Fi Easy Case Gri", True),
    ("termostat inteligent", "Termostat inteligent pentru calorifer Meross MTS150", True),
    ("bormasina cu acumulator", "Bormasina Bosch cu acumulator 18V", True),
    ("bormasina cu acumulator", "Acumulator bormasina Bosch 18V", False),
    ("nintendo switch 2", "Joc consola Hades II - Nintendo Switch 2 Edition (Switch 2)", False),
    ("cuptor cu microunde", "Solutie curatare frigider si cuptor microunde Sano, 750 ml", False),
    ("husa iphone 15", "Husa WALLY - Apple iPhone 15 Pro Max [IPHONE 15 CASES]", False),
    ("cuptor cu microunde", "mobila , frigider , televizor , cuptor cu microunde", False),
    ("cuptor cu microunde", "Air Fryer Star-Light + Cuptor microunde — folosite", False),
    ("masina de spalat", "Masina de spalat rufe cu uscator Samsung 9/6 kg", True),
    ("uscator de rufe", "Masina de spalat rufe cu uscator Samsung 9/6 kg", False),
    ("laptop lenovo rtx 4060", "Lenovo Legion T5 26IRX9 Sistem Gaming Intel Core i7 GeForce RTX 4060", False),
    ("laptop lenovo rtx 4060", "Lenovo LOQ 15IRH8 Laptop Gaming Intel Core i5 GeForce RTX 4060", True),
    ("google pixel 8", "Vand telefon GooglePixel 8", True),
    ("apple watch series 9", "Apple iWatch series 9 41 mm M/L Silver Storm Blue", True),
    ("apple watch series 9", "Apple Watch Series 9 (GPS) 45mm Case | Aluminium", True),
    ("apple watch series 9", "Apple Watch Series 9 45mm Case", False),
    ("huawei watch gt 4", "Smartwatch Huawei GT4", True),
    ("huawei watch gt 4", "Smartwatch Huawei Watch GT 2, 46mm", False),
    ("sony a7 iii", "Sony A7iii 10k cadre", True),
    ("sony a7 iii", "Sony A7III/28-70mm Pachet cu geanta", True),
    ("sony a7 ii", "Sony A7iii 10k cadre", False),
    ("sony a7 iii", "Sony A7R III Body", False),
    ("router tp-link ax3000", "Router 5G TpLink Aginet NX510v , AX3000 , NOU SIGILAT", True),
    ("router tp-link ax3000", "Set Routere Mesh Wireless TP-Link Archer Air R5 AX3000 Dual Wi-Fi 6", True),
    ("dyson v15", "Jaluzele verticale, Lariana, Van Gogh V15, poliester, semiopac, maro inchis", False),
    ("dyson v15", "Teava,tub aspirator dyson v7-v15,gen 5,originale", False),
    ("dyson v15", "Condensatori reparatie aspiratoare Dyson V12/V15", False),
    ("dyson v15", "Cap Dyson cu perie conica pentru V8 / V10 / V11 / V15 / Outsize", False),
    ("dyson v15", "Vand curat repar aspiratoare baterii dyson v6,,7,8,10,11,12 v15 etc", False),
    ("dyson v15", "Aspirator Dyson V15 Detect Absolute cu perie laser", True),
    ("samsung s24", "Telefon Galaxy S24 256GB", True),
    ("casti gaming hyperx cloud 3", "Casti gaming HyperX Cloud III [#34927#]", True),
    ("casti gaming hyperx cloud iii", "Casti gaming HyperX cloud 3", True),
    ("casti gaming hyperx cloud 3", "Casti gaming HyperX Cloud II Black-Red", False),
    ("casti gaming hyperx cloud 2", "Casti gaming HyperX Cloud III", False),
    ("ups apc 700va", "UPS APC Easy UPS BVX 700VA, 360W, Tower", True),
    ("ups apc 700va", "UPS APC BX700U-GR, 700 VA, 390 W, Line-interactive", True),
    ("ups apc 700va", "UPS Apc BX1400U-GR, 700W, iesiri schuko", False),
    ("fier de calcat philips", "Fier Calcat Philips Azur 2800W Debit Abur 50g/min", True),
    ("xiaomi mi band 9", "Xiaomi Smart Band 9", True),
    ("xiaomi mi band 9", "Ceas Xiaomi smart Band 9", True),
    ("xiaomi mi band 9", "Smartwatch Xiaomi Band 9 Pro - Complet", False),
    ("xiaomi mi band 9", "Bratara Fitness Xiaomi Smart Band 9 Active Roz", False),
    ("xiaomi mi band 9", "XIAOMI Bratara Miband 2 Cu Display OLED", False),
    ("xiaomi band 9 active", "Bratara Fitness Xiaomi Smart Band 9 Active Roz", True),
    ("xiaomi mi band 9", "Curea silicon Xiaomi Mi Band 9", False),
    ("epilator braun", "Epilator IPL Braun Skin i·expert Pro7 PL7147 2 Capete", True),
    ("masina de cusut singer", "Masina de Cusut Singer Cover Stitch 14T970C Alb", True),
    ("macbook pro 16 m3 pro", "MacBook Pro 16\" M3 Pro – 18GB RAM, 512GB SSD + CADOU - Husa BURGA", True),
    ("macbook pro 16 m3", "MacBook Pro 16\" M3 Pro – 18GB RAM, 512GB SSD + CADOU - Husa BURGA", False),
    ("macbook pro m5", "MacBook Pro 14 Apple M5, 10 nuclee", True),
    ("macbook pro m5", "MacBook M5 Pro 14 ca nou", True),
    ("samsung galaxy s23 ultra", "Samsung Galaxy S23 Ultra - 3mk ARC+", False),
    ("raspberry pi 5", "Kit Raspberry Pi 5 cu adaptor PCIe M.2 NVMe", True),
    ("raspberry pi 5", "Placa expansiune GeeekPi PD Raspberry Pi 5 8GB 4GB,switch always-on", False),
    ("raspberry pi 5", "Okdo Official Black Raspberry Pi 5.1A / 3A PSU, Power Supply (Black)", False),
    ("aer conditionat gree 12000 btu", "Pachet Aer Conditionat Multisplit Gree Inverter 1 Unitate Externa 18000BTU si 2 Unitati Interioare 12000BTU", False),
    ("uscator de rufe", "Uscator rufe tip suport, pliabil, Leifheit Pegasus 180 Classic", False),
    ("uscator de rufe", "Uscator rufe Bosch 8 kg pompa de caldura", True),
    ("masina de spalat vase beko", "Pompa recirculare masina spalat vase Beko", False),
    ("robot de bucatarie bosch", "Pinion ORIGINAL masina tocat carne robot bucatarie Bosch", False),
    ("canon 5d mark iii", "Canon EOS 5D Mark III body", True),
    ("canon 5d mark iii", "Canon EOS 5D Mark II body", False),
    ("ps vr2", "Sony PlayStation VR2 pentru PS5 - stare impecabila", True),
    ("ps vr2", "Casca Ochelari VR PlayStation PSVR2 Nou, Sigilat", True),
    ("ps vr2", "PlayStation VR (CUH-ZVR2) + 2x Move", False),
    ("friteuza ninja dual zone", "Friteuza cu aer cald Ninja Foodi DualZone AF400, 9.5l", True),
    ("boiler ariston 80l", "Boiler Ariston 80 litri", True),
    ("boiler ariston 80l", "Boiler Ariston 100 litri", False),
    ("periuta electrica oral b io", "Periuta electrica Oral-B iO9", True),
    ("iphone 16e", "Vand urgent iPhone 16e de 128 Gb aspect 9 10 aproape nou tinut in husa si folie", True),
    ("macbook air 15 m4", "Topcase A3241 Macbook Air 15 M4 gold tastatura", False),
    ("insta360 x4", "Sistem prindere auto masina pt camera actiune Insta360 X5 X4 X3 Gopro", False),
    ("insta360 x4", "Selfie stick invizibil 2 Metri Insta360 X5 X4 X3 X2 bat telescopic", False),
    ("insta360 x4", "Insta360 X4 + selfie stick", True),
    ("nintendo switch lite", "Consola jocuri NINTENDO Nintendo Switch Lite Pink , sigilata", True),
    ("nintendo switch lite", "Nintendo Switch Lite Modat card 256gb", True),
    ("ps vr2", "Charging Station Dock pt. Controller PlayStation VR2 Sense Nou Sigilat", False),
    ("bicicleta electrica", "Roata bicicleta electrica", False),
    ("bicicleta electrica", "Motor bicicleta electrica Bosch si Baterii", False),
    ("bicicleta electrica", "Bicicleta electrica Corratec cu motor si baterie bosch", True),
    ("fujifilm x-t5", "Bec filament sau LED T3 T4 T5 W2 x 4.6d cu dioda", False),
    ("canon r50", "EOS R50 body", True),
    ("insta360 x4", "Insta360 Selfie Stick extensibil pentru X3, X4, ONE RS/X2/R/X", False),
    ("samsung galaxy s25 ultra", "Samsung Galaxy S25 Ultra camera selfie 12MP", True),
    ("gta 5 ps4", "Sony PS4 Slim, SSD 256 GB + HDD extern 1 TB, 2 manete si GTA V", False),
    ("gta 5 ps4", "Joc GTA V PS4", True),
    ("gta 5 ps4", "GTA 5 ps4 stare buna.", True),
    ("ps4 slim", "Sony PS4 Slim, HDD 1 TB, 2 manete si GTA V", True),
    ("monitor 32 4k", "Monitor Gaming Gigabyte M32U, 4k, 144hz", True),
    ("monitor 32 4k", "Monitor AORUS Gaming Monitor UHD 4K 31.5 inch", True),
    ("monitor 32 4k", "Monitor Samsung 28\" 4K", False),
    ("proiector full hd", "Benq MH560C Videoproiector 3800 ANSI Lumen Full HD Alb", True),
    ("videoproiector full hd", "Proiector BenQ, FullHD, 3800 AL, 2xHDMI", True),
    ("folie iphone 16", "Folie Protectie ESR Camera Spate Apple iPhone 17 / 16 Plus / 16 Sticla Securizata", True),
    ("folie iphone 16", "Folie Protectie ESR Apple iPhone 17 Pro Max / 17 Pro / 16 Pro Max / 16 Pro Sticla", False),
    ("iphone 16", "Apple iPhone 17 / 16 Plus / 16", False),
    ("toner brother tn-2411", "Cartus toner compatibil Brother TN-2411 Negru (TN2411), 1.200 pagini", True),
    ("toner brother tn-2411", "Activejet ATB-2411N toner for Brother TN-2411", True),
    ("purificator aer xiaomi", "Purificator de aer Xiaomi Smart Air Purifier 4 Pro, Filtru HEPA, acoperire 60 mp", True),
    ("purificator aer xiaomi", "Filtru standard pentru purificator aer Xiaomi Mi Air 2s", False),
    ("convector electric", "Convector electric pentru podea/perete ELITE CH-0406, 2000W", True),
    ("monitor 32 4k", "PC Gaming Ryzen 9 | 32GB DDR5 | Monitor LG 27\" 4K", False),
    ("televizor 55", "Televizor Philips diagonala 55cm fara suport", False),
    ("gta 5 ps4", "306 Jocuri PS4 / PlayStation 4 Pro Modat GTA 5 Fifa", False),
    ("laptop gaming", "Memorie Laptop Gaming Patriot 8Gb DDR4 2133Mhz CL15", False),
    ("laptop gaming", "Laptop Gaming Lenovo LOQ memorie 16GB SSD 512GB", True),
    ("televizor 55", "Televizor LED LG 22LS5400 12V 22 Inch 55 cm", False),
    ("televizor 55", "Televizor Samsung 138 cm 4K", True),
    ("mouse wireless", "Receiver mouse wireless", False),
    ("dezumidificator", "Dezumidificator industrial de inchiriat pentru uscare", False),
    ("acumulator bosch 18v", "Adaptor acumulator scule electrice de la Einhell 18/20V la Bosch Li-Ion 18V", False),
    ("acumulator bosch 18v", "Acumulator Bosch 18 V 2Ah", True),
    ("microfon rode", "Rode Interview Micro Adaptor Microfon Wireless Micro Negru", False),
    ("microfon rode", "Microfon RODE RM2 rigid microphone holder", False),
    ("purificator aer xiaomi", "Xiaomi Mi Purificator de aer Filtru antibacterian", False),
    ("tableta copii", "Tableta Grafica pentru Copii Denver 10.5Inch", False),
    ("tableta copii", "Tableta pentru copii Lenovo Tab M8", True),
    ("incarcator samsung 45w", "Adaptor incarcator priza Samsung 45W", True),
    ("hota bosch", "Maner Hota Telescopica Bosch DSZ4686", False),
    ("xbox series x", "Microsoft Official Xbox Series X/S - Wireless Controller - Mineral Camo SE (US/LATAM)", False),
    ("xbox series x", "Consola Xbox Series X 1TB cu wireless controller", True),
    ("aer conditionat 12000 btu", "Aer conditionat Unitate interna fujitsu 12000 btu", False),
    ("casti bose quietcomfort ultra", "Casti Bose QuietComfort Ultra Earbuds", False),
    ("casti bose quietcomfort ultra", "Casti Bose QuietComfort Ultra Headphones", True),
    ("playstation portal", "Casti Sony PlayStation PULSE Explore Wireless PS5 / PS5 Pro / Portal", False),
    ("steam deck oled", "Monitor portabil touchscreen display OLED 10.5 inch Raspberry Pi SBC Gaming Steam Deck", False),
    ("dyson airwrap", "Difuzor Dyson Airwrap", False),
    ("philips oneblade", "Lame Philips OneBlade Noi Originale / Rezerve One Blade", False),
    ("philips oneblade", "Aparat de ras Philips OneBlade Pro 360 cu 2 lame", True),
    ("bambu lab a1", "Bambu Lab AMS lite Compatibil cu A1 mini, A1 si A2L", False),
    ("airtag", "Mobile Origin AirTag Strap, blue", False),
    ("ryzen 5 5600", "Vand Ryzen 5 5600G", False),
    ("ryzen 5 5600g", "Vand Ryzen 5 5600G", True),
    ("nintendo switch oled", "Joycon Nintendo Switch V1,V2,Oled", False),
    ("gopro hero 13", "GoPro Hero 13 Accessories Bundle, incarcator gopro, 4 baterii Enduro", False),
    ("playstation portal", "Gamepad Sony PlayStation Portal Remote Player, Streaming Client (Black)", True),
    ("bose quietcomfort", "Casti Bluetooth Bose QuietComfort Earbuds Roz", True),
    ("motorola edge 50", "Motorola edge 50 fusion", False),
    ("motorola edge 50 fusion", "Motorola edge 50 fusion", True),
    ("xbox series x", "Xbox one s 1 maneta noua de series x", False),
    ("xbox series x", "Xbox Series X compatibil jocuri Xbox One", True),
    ("bose quietcomfort", "Bose QuietComfort 35 Pads", False),
    ("masina de spalat vase beko", "Furtun Aquastop Beko Masina de spalat vase incorporabila Beko DIN28430", False),
    ("masina de spalat vase beko", "Masina de spalat vase Beko cu furtun Aquastop", True),
    ("masina de spalat vase beko", "Masina spalat vase Beko DFN28321W (piese)", False),
    ("espressor delonghi magnifica", "modul comanda cu masca espressor delonghi magnifica", False),
    ("lego technic", "LEGO Technic Buldoexcavator 42197 (104 piese)", True),
    ("ventilator turn", "Ventilator turn Rohnson 90 cm", True),
    ("trotineta electrica xiaomi", "Trotineta electrica ECD Germany City Explorer (stil Xiaomi)", False),
    ("redmi buds 6", "Casti Xiaomi Redmi Buds 6 Play Alb", False),
    ("redmi buds 6 play", "Casti Xiaomi Redmi Buds 6 Play Alb", True),
    ("jabra elite 8", "Casti audio In-Ear Jabra Elite 8 Active, True Wireless, Dark Grey", True),
    ("nikon z50 ii", "Nikon Z6 II (body) –la cutie, 108.624 cadre, optional obiective z 50 1.4, 24 1.8.", False),
    ("sennheiser momentum 4", "sennheiser momentum 4 earbuds navy blue", False),
    ("sennheiser momentum 4", "Casti Sennheiser Momentum 4 Wireless Sigilate", True),
    ("tamron 28-75", "Nikon D610 + obiectiv Tamron 28-75mm f/2.8", False),
    ("tamron 28-75", "Tamron 28-75mm F2.8 Di III VXD G2 pentru Nikon Z", True),
    ("drujba stihl", "Lant si arc amortizor drujba Stihl", False),
    ("drujba stihl", "Motofierastrau / Drujba pe benzina STIHL MS 231", True),
    ("statie radio baofeng", "Stație de încărcare USB pentru statii radio Baofeng BF-888S", False),
    ("acer nitro 5", "Zasilacz 19.5V 9.23A 180W do Acer Predator Helios 300, Nitro 5, 7", False),
    ("congelator arctic", "Sertar congelator frigider combina frigorifica arctic beko 47 x 19", False),
    ("anker soundcore", "Casti Bluetooth pentru Somn Anker Soundcore Sleep A30 ANC BT 5.4 Alb", True),
    ("dji mic 2", "Kit Microfon Wireless DJI Mic 2 1TX+1RX Negru", True),
    ("fitbit charge 6", "Bratara ceas Fitbit Charge 6 smartwatch", True),
    ("fitbit charge 6", "Bratara silicon Fitbit Charge 6", False),
    ("ipad pro 13", 'Ipad Pro 13" Smart Folio - SIGILATA !', False),
    ("ipad pro 13", "iPad Pro 13 M4 cu Smart Folio", True),
    ("insta360 x4", "Vand dock si 3 baterii pt insta 360 / x4", False),
    ("switch gigabit 8 porturi", "Switch TP-Link TL-SG108PE 8 porturi Gigabit", True),
    ("switch gigabit 8 porturi", "Switch ZyXEL GS1915-8-EU0101F Smart Managed  Porturi 8 Gigabit Fanless Negru", True),
    ("switch gigabit 8 porturi", "Switch TP-Link 16 porturi Gigabit", False),
    ("switch 8 port", "Switch TP-Link LS108G 8-port Gigabit", True),
    ("pick-up audio technica", "Audio-Technica AT-LP60XBT Pickup Alb", True),
    ("pickup audio technica", "Pick-up Audio-Technica AT-LP3 Black", True),
    ("pick-up audio technica", "Doză pick-up Audio-Technica AT-VM95C", False),
    ("polizor unghiular makita", "Flex polizor unghiular Makita DGA513 Brushless", True),
    ("ryzen 9800x3d", "Procesor AMD Ryzen 7 9800X3D 4.7GHz box", True),
    ("ryzen 9800x3d", "Procesor AMD Ryzen 7 9700X", False),
    ("geforce 4060", "Placa video GeForce RTX 4060 8GB", True),
    ("casti sony xm5", "Casti Sony WH-1000XM5 Negru", True),
    ("casti sony xm5", "Casti Sony WH-1000XM4 Negru", False),
    ("rtx4060", "Laptop Gaming, Acer Nitro V15, Ryzen7 7735HS,16gb, rtx4060 8gb", False),
    ("rtx4060", "Placa video Gigabyte GeForce RTX 4060 EAGLE OC", True),
    ("macbook air m4", "Vând / Schimb cu MacBook Air M4 - LENOVO IdeaPad Slim 5 16AHP9", False),
    ("ps5 disc", "Unitate de disc Playstation 5 (CFI-10XXA), PS5", False),
    ("ps5 disc", "Consola PS5 Slim cu disc", True),
    ("sony 1000xm5", "Casti Sony WH1000XM5B", True),
    ("sony 1000xm5", "Casti Sony WH-1000 XM5 Sigilate", True),
    ("sony 1000xm5", "Casti Sony WH-1000XM4", False),
    ("ryzen 9800x3d", "Schimb/Vand AMD Ryzen 7 7800X3D + Diferenta cu 9800X3D [PC Garage]", False),
    ("casti sony wh-1000xm5", "Casti Sony WH1000XM5B Wireless, Bluetooth, Noise cancelling", True),
    ("casti sony wh1000xm5", "Casti Sony WH-1000XM5 Silver", True),
    ("casti sony wh-1000xm5", "Casti Sony WF-1000XM5 Silver", False),
    ("s25 ultra", "S pen samsung s25 ultra", False),
    ("samsung s25 ultra", "Samsung S25 Ultra 256GB cu S Pen", True),
    ("monitor oled 27", "Monitor Asus ROG XG27AQDMES 240 hz 2K OLED", True),
    ("monitor oled 32", "Monitor Asus ROG XG27AQDMES 240 hz 2K OLED", False),
    ("ps5 disc", "Disc drive ps5 slim Playatation 5 pro", False),
    ("ceas garmin", "Ceas Smart pentru Golf Garmin Approach J1 43MM cu GPS", True),
    ("laptop rtx 4060", "Asus ROG Zephyrus G16 Laptop Gaming NVIDIA GeForceRTX 4060 32GB RAM", True),
    ("ddr5 6000 32gb", "Memorie Ram Corsair Vengeance 32GB DDR5 6000MHz CL30", True),
    ("ddr5 6000mhz 32gb", "32 gb ram ddr5 6000 mhz cl 36", True),
    ("ddr5 6000 32gb", "Memorie Ram Corsair Vengeance 32GB DDR5 5600MHz CL36", False),
    ("corsair rm850x", "Sursa de alimentare modulara 850w Corsair RM850X, impecabila, garantie", True),
    ("laptop hp", "Sursa de alimentare laptop HP", False),
    ("oral-b io 5", "Periuta electrica Oral-B iO Series 5, neagra", True),
    ("oneplus 13", "One plus 13 plus 2 huse", True),
    ("philips lumea", "Epilator Philips Lumea Seria 8000 BRI930/00 Tehnologie SenseIQ Senzor Smart Skin", True),
    ("logitech mx keys", "Taste Logitech MX Keys (clasic, S sau for business)", False),
    ("kobo libra", "Kobo Stylus 2, nou, sigilat, compatibil cu Kobo Libra Colour", False),
    ("rx 9070 xt", "Alphacool Core RX 9070 XT TUF + Prime (transparent/chrome, incl. backplate)", False),
    ("logitech mx keys", "Tastatura Wireless pentru Mac LOGITECH MX KEYS S", True),
    ("mac mini", "Hub USB-C pentru Mac mini M4", False),
    ("steam deck oled", "SteamDeck Oled 512GB NOU", True),
    ("steam deck oled", "Steam Deck OLED 1TB – ca nou, baterie 100%, husă + încărcător", True),
    ("steam deck oled", "Steam Deck OLED husa transport", False),
    ("logitech g pro x superlight 2", "Mouse Logitech G Pro X 2 Superlight Alb", True),
    ("logitech g pro x superlight 2", "Logitech g pro x2 superlight", True),
    ("logitech g pro x superlight 2", "LOGITECH PRO X Superlight 2 Lightspeed mouse gaming", True),
    ("logitech g pro x superlight 2", "LOGITECH Pro X Superlight mouse de gaming wireless 63g", False),
    ("nespresso vertuo", "Espressor capsule Nespresso Vertuo Next, 1.1l", True),
    ("dyson airwrap", "Perie de par Dyson Airwrap i.d. Straight + Wavy", True),
    ("xiaomi pad 7", "Tastatura tableta Pad 7 și Xiaomi Pad 7 Pro", False),
    ("dji osmo pocket 3", "DJI Osmo Pocket 3 Wide-Angle Lens lentilă cu unghi larg", False),
    ("dji osmo pocket 3", "DJI Osmo Pocket 3 Battery Handle mâner cu baterie, 950 mAh", False),
    ("dji osmo pocket 3", "DJI Osmo Pocket 3 Creator Combo", True),
    ("dji osmo pocket 3", "Camera video DJI Osmo Pocket 3 cu trepied", True),
    ("philips oneblade", "Aparat de Ras pentru Barba si Par Corporal Philips OneBlade 360 QP2724/23", True),
    ("philips oneblade", "Set 2 lame de schimb Philips OneBlade QP229/52, pentru zone intime", False),
    ("roborock s8", "Filtre lavabil impermeabil Roborock S7/S7 MaxV/S8 - 2 buc", False),
    ("roborock s8", "Aspirator robot Roborock S8 cu mop", True),
    ("karcher k5", "Lance spumare Karcher K2 K3 K4 K5 K6 K7", False),
    ("karcher k5", "Aparat de spalat cu presiune Karcher K5 Premium, furtun 8 m", True),
    ("sonos era 100", "Suporturi perete Sonos Era 100, Mountson, albe", False),
    ("fujifilm instax mini 12", "Album foto Fujifilm Instax Mini 12 mint-verde", False),
    ("fujifilm instax mini 12", "Aparat foto instant Fujifilm Instax Mini 12 + film 10 buc", True),
    ("airfryer philips xxl", "Friteuza cu aer cald Philips Combi XXL HD9880/90", True),
    ("nespresso vertuo", "Capsule de cafea Nespresso Vertuo", False),
    ("nespresso vertuo", "Espressor cu Capsule Nespresso Vertuo Next", True),
    ("espressor delonghi magnifica", "Bloc erogator espressor Delonghi Magnifica -Perfecta 5500", False),
    ("espressor delonghi magnifica", "Carafa lapte espressor Delonghi Magnifica S Ecam22360", False),
    ("espressor delonghi magnifica", "Espressor automat De'Longhi Magnifica Evo ECAM 290.51.B, Carafa pentru lapte", True),
    ("espressor delonghi magnifica", "Espressor cu rasnita Delonghi Magnifica S", True),
    ("canon rf 50mm 1.8", "Canon RF 50mm F1.8 STM Obiectiv Foto Mirrorless", True),
    ("canon rf 50mm 1.8", "Obiectiv Canon RF 50mm f/1.2 L USM", False),
    ("canon rf 50mm 1.8", "Caruba ES-65B Parasolar pentru Canon RF 50mm f/1.8", False),
    ("aer conditionat 12000 btu", "Aer conditionat Paxton IGLO, 12000 BTU, A++ / A+, inverter", True),
    ("aer conditionat 12000 btu", "Daikin aer conditionat 12.000 BTU", True),
    ("aer conditionat 12000 btu", "Aer conditionat Gree 9000 BTU", False),
    ("sony a7 iv", "Sony A7IV Body only", True),
    ("sony a7 iv", "Sony A7III Body", False),
    ("sony a7 iv", "Kit Sony Alpha A7 IV Body + Obiectiv Tamron 28-75mm F2.8", True),
    ("macbook pro 14 m4", "MacBook Pro 16\", procesor Apple M4 Pro, 14 nuclee CPU, 48GB", False),
    ("macbook pro 14 m4", "MacBook Pro 14\", procesor Apple M4, 10 nuclee CPU, 16GB", True),
    ("apple watch series 10", "Apple Watch Series 10 GPS + Cellular 42mm Carcasa Gold Titanium si Curea Sport", True),
    ("apple watch series 10", "Apple Watch 10 GPS + Cellular 42mm Carcasa Slate Titanium cu Slate Milanese Loop", True),
    ("apple watch series 10", "Apple Watch Series 9 45mm", False),
    ("apple watch series 10", "Husa Carcasa Apple Watch Series 10 42mm", False),
    ("samsung s25 ultra 512gb", "Samsung S25 Ultra 5G 512GB cu Folie Husă și Încărcător", True),
    ("samsung s25 ultra 512gb", "Samsung Galaxy S25 Ultra 512GB Silicone Case", False),
    ("xbox series x", "Microsoft Official Xbox Series X/S - Wireless Controller", False),
    ("xbox series x", "Vand controler de Xbox series x", False),
    ("xbox series x", "Xbox Series X 1TB + 2 controllere + 2 jocuri", True),
    ("ps5 pro", "PS 5 pro 2 Tb + o maneta", True),
    ("canon rf 50mm 1.8", "Canon EOS R50 + Canon RF 50mm f/1.8 STM", False),
    ("ps5 pro", "PS5 Pro digital, 2TB, 1 manetă", True),
    ("imprimanta hp laserjet", "Toner imprimantă HP LaserJet MFP M234dw", False),
    ("imprimanta hp laserjet", "RM1-0648 Pad separare hartie imprimanta HP LaserJet 1010", False),
    ("imprimanta hp laserjet", "Imprimanta laser monocrom HP LaserJet M209d", True),
    ("toner hp laserjet", "Toner HP LaserJet 85A", True),
    ("scaun gaming", "Scaun Gaming Covor pentru scaun gaming SPACER, protectie parchet", False),
    ("dji mini 4 pro", "Baterii DJI Mini 4 Pro", False),
    ("dji mini 4 pro", "DJI Mini 4 Pro Acumulator inteligent", False),
    ("dji mini 4 pro", "DJI RC 2 Telecomanda pentru DJI Air 3/DJI Mini 4 Pro", False),
    ("dji mini 4 pro", "Drona DJI Mini 4 Pro Fly More Combo", True),
    ("trotineta electrica xiaomi", "Cauciuc trotineta electrica Xiaomi 4 Ultra", False),
    ("huawei watch gt 5", "Smartwatch Huawei Watch GT 5, 41MM, carcasă din oțel inoxidabil", True),
    ("lego technic", "Set LEGO Technic Elicopter de salvare Airbus H175 (42145)", True),
    ("xiaomi 14t pro", "2Huse+5folii sticla Xiaomi 14t pro", False),
])
def test_other_categories(query, title, ok):
    reason = reject_reason(title, query, False)
    assert (reason is None) is ok, reason


def test_ads_for_sale_that_were_hidden():
    assert sh_reject_reason("Schimb/Vand AMD Ryzen 7 7800X3D") is None
    assert sh_reject_reason("Schimb sau vând iPhone 13") is None
    assert sh_reject_reason("Schimb iPhone 13 cu Samsung") == "wanted-to-buy ad"
    assert sh_reject_reason("iPhone 13 fără niciun defect") is None
    assert sh_reject_reason("Monitor LG 27 4K 240Hz Display Avariat!") == "broken / for parts"
    assert sh_reject_reason("iPhone 13 defect") == "broken / for parts"


@pytest.mark.parametrize("q", ["tp link archer", "casio g shock", "fier calcat philips", "candy bianca", "hansa plita", "zotac 4070",
                               "roborock qrevo", "steam deck oled", "sigma 18 50", "flex bosch", "perie dyson",
                               "scaun gaming", "motor electric", "drone dji", "tablete copii"])
def test_correct_words_are_left_alone(q):
    vocab = {"acer": 50, "casti": 90, "fir": 4, "cannon": 3, "samsung": 200, "stream": 9, "desk": 7}
    assert correct_query(q, vocab) == q


def test_typos_are_fixed():
    for wrong, right in [("samsng galaxi s24", "samsung galaxy s24"), ("aspiartor robot", "aspirator robot"),
                         ("playstaion 5", "playstation 5"), ("frigidr lg", "frigider lg")]:
        assert correct_query(wrong, {}) == right


@pytest.mark.parametrize("query, title, several", [
    ("macbook air m2", "MacBook Air 13 / 15 / M1 / M2 / M3 / M4 / Garantie 2 ani", True),
    ("macbook air m2", "MacBook Air 13 M2 8GB 256GB", False),
    ("iphone 13", "Vand iPhone 11, 12, 13, 14 Pro", True),
    ("iphone 13", "iPhone 13 128GB baterie 88, 2 huse", False),
    ("samsung s25", "Samsung S23 / S24 / S25 Garantie", True),
    ("iphone 14", "iphone12 Pro Max Iphone 14 15", True),
    ("iphone 14", "iPhone 14 128GB negru, iPhone 14 impecabil", False),
    ("iphone 14", "iPhone 14 schimb cu iPhone 15 plus diferenta", False),
    ("samsung s25", "Samsung S25 schimb cu S24", False),
    ("huse iphone 15", "Huse iPhone 13 14 15 16", False)])
def test_ads_for_several_models(query, title, several):
    from matching import lists_models
    assert lists_models(title, query) is several


def test_used_stock_codes_of_f64_are_second_hand():
    from matching import is_refurbished
    assert is_refurbished("Tamron 28-75mm f/2.8 pt Nikon  - SH6646-2", "tamron 28-75")
    assert not is_refurbished("Tamron 28-75mm F2.8 Di III VXD G2 pentru Sony FE", "tamron 28-75")


def test_shortened_names_are_written_in_full():
    from matching import clean_query
    for short, full in (("ip 15 pro", "iphone 15 pro"), ("ip15", "iphone 15"), ("s25u 512gb", "s25 ultra 512gb"), ("mbp 14 m4", "macbook pro 14 m4"),
                        ("iphone 15 pm", "iphone 15 pro max"), ("camera ip 67", "camera ip 67"), ("camera ip 4k", "camera ip 4k"), ("proiector ip65", "proiector ip65")):
        assert clean_query(short) == full


def test_shortened_names_are_completed_too(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as appmod
    from fastapi.testclient import TestClient
    r = TestClient(appmod.app).get("/api/suggest", params={"q": "ip 15 pr", "local": True}).json()
    assert r["query"] == "iphone 15 pr" and any("iPhone 15 Pro" in s for s in r["suggestions"])


def test_a_shortened_name_can_still_be_searched_as_typed():
    from matching import clean_query
    assert clean_query("ip 15 pro pret", expand=False) == "ip 15 pro"


def test_another_maker_is_not_the_searched_brand():
    """Seen live: Amazfit watches were the best store price of the Apple Watch Ultra 2."""
    import matching as m
    ok = lambda title, q: m.reject_reason(title, q, False) is None
    for title in ("Amazfit T-Rex Ultra 2 Smartwatch Compatibil Android si iOS", "Amazfit Cheetah 2 Ultra Ceas Smartwatch Negru Titan",
                  "Ceas Galaxy Watch Ultra 2", "Smartwatch Ultra 2 49mm"):
        assert not ok(title, "apple watch ultra 2"), title
    for title, q in (("Watch Ultra 2 49mm GPS", "apple watch ultra 2"), ("Smartwatch Huawei GT4 46mm", "huawei watch gt 4"),
                     ("Casti Galaxy Buds 3 compatibile iPhone", "samsung galaxy buds 3"), ("Redmi Note 14 8/256", "xiaomi redmi note 14"),
                     ("Consola Xbox Series X 1TB", "microsoft xbox series x"), ("Casti WH-1000XM5 negre", "sony wh-1000xm5")):
        assert ok(title, q), title


def test_set_numbers_sizes_and_unnamed_laptops():
    import matching as m
    ok = lambda title, q: m.reject_reason(title, q, False) is None
    assert ok("LEGO Technic Ferrari Daytona SP3 42143 – complet", "lego 42143")
    assert not ok("LEGO Technic Bugatti Chiron 42083", "lego 42143")
    assert ok("Pampers active baby pants nr 4", "pampers 4") and ok("Scutec Chilotel de noapte Pampers Night, marimea 4, 9 - 15 kg", "pampers 4")
    assert not ok("Pampers Premium Care Pants nr. 3 (6-11 kg)", "pampers 4") and not ok("Servetele Pampers, 4 x 80 bucati", "pampers 4")
    assert not ok("ASUS G16 I9 14900HX + RTX 5070 | 32GB RAM | 1T SSD | QHD 240Hz", "rtx 5070")
    assert ok("Placa Video MSI GeForce RTX 5070 VENTUS 2X OC 12GB", "rtx 5070")


def test_a_category_said_twice_is_shown_once():
    import json
    import stores
    page = lambda name: '<script type="application/ld+json">' + json.dumps({"@type": "ItemList", "itemListElement": [
        {"@type": "Product", "name": n, "url": f"https://x.ro/{i}", "offers": {"price": 100 + i}} for i, n in enumerate((name, "Alt produs oarecare"))]}) + "</script>"
    first = lambda name: stores.parse_store("generic", page(name), "https://x.ro/")[0]["title"]
    assert first("Smartwatch Smartwatch Garmin Fenix 8") == "Smartwatch Garmin Fenix 8"
    assert first("Friteuza cu aer cald Friteuza cu aer cald Philips XXL") == "Friteuza cu aer cald Philips XXL"
    assert first("Consola Consolă Microsoft Xbox Series S") == "Consolă Microsoft Xbox Series S"
    assert first("Smart Smartwatch Garmin") == "Smart Smartwatch Garmin"


def test_vacuum_brushes_and_toys_are_not_the_product():
    import matching as m
    ok = lambda title, q: m.reject_reason(title, q, False) is None
    assert not ok("Perie Xiaomi Robot Vacuum S10/S12/X20", "xiaomi robot vacuum x20") and ok("Xiaomi Robot Vacuum X20 +", "xiaomi robot vacuum x20")
    assert not ok("Casdon: Scaun auto roz pentru păpuși copii", "scaun auto copii") and ok("Scaun auto copii SK3000 Albastru", "scaun auto copii")
    assert ok("Papusa Barbie Dreamhouse", "papusa barbie")


def test_dualsense_is_the_controller():
    import matching as m
    ok = lambda title, q: m.reject_reason(title, q, False) is None
    for title in ("DualSense Charging Station Sony PlayStation 5", "DualSense PS5 Pillow Stand Supporto", "Lot 19 kituri complete piese reparatii controller PS5 DualSense"):
        assert not ok(title, "dualsense"), title
    assert ok("Controler dualsense & dock incarcare PlayStation V", "dualsense") and ok("Controller Sony DualSense PS5 Wireless Alb", "dualsense")
    assert ok("DualSense Charging Station Sony PlayStation 5", "dualsense charging station")


@pytest.mark.parametrize("said,shown", [
    ("In stoc", "In stock"), ("in stoc depozit/furnizor", "In stock at the supplier"), ("in stoc limitat", "Last ones in stock"),
    ("Verifică disponibilitatea online", "Check the stock online"), ("Disponibil online", "Available online"),
    ("contactati-ne pentru info stoc", "Ask the store about stock"), ("20,00\xa0RON", "Delivery 20 RON"), ("Livrare gratuita", "Free delivery"),
    ("In stock", "In stock"), ("Ceva necunoscut", "Ceva necunoscut"), (None, None)])
def test_stock_texts_are_in_english(said, shown):
    assert stores.stock_en(said) == shown


def test_an_ipad_sold_with_a_pencil_is_an_ipad():
    assert reject_reason("IPad mini 7 A17 Pro 128GB + Apple Pencil Pro + Husă Originală Apple", "apple pencil pro", False)
    for title in ("Apple Pencil Pro for iPad Pro 13", "APPLE Pencil Pro alb", "Stylus Apple Pencil Pro pentru iPad Air 13"):
        assert reject_reason(title, "apple pencil pro", False) is None, title


def test_services_and_garages_are_not_the_machine():
    for title, q in (("Asamblare PC gaming si Service PC/laptop", "laptop gaming"), ("tuns gazon iarba cu masina electrica FARA ZGOMOT", "masina de tuns iarba"),
                     ("Garaj masina tuns iarba, strat inaltat, 110x80x60 cm", "masina de tuns iarba")):
        assert reject_reason(title, q, False), title
    assert reject_reason("Masina Tuns Iarba Einhell GC-ET 4530 Rosu", "masina de tuns iarba", False) is None
    assert reject_reason("Garaj metalic 3x5 m", "garaj metalic", False) is None


def test_a_pack_pasted_as_a_link():
    from links import name_from_link
    assert name_from_link("https://www.x.ro/pampers-active-baby-marimea-4-9-14-kg-180-bucati") == "pampers active baby marimea 4"
    assert name_from_link("https://www.x.ro/masina-de-spalat-rufe-samsung-ww90t-9-kg/pd/X/").startswith("samsung ww90t")
    assert reject_reason("Scutece Pampers Active Baby Nr 4, 9-14 kg, 132 de bucati", "pampers active baby marimea 4", False) is None
    assert reject_reason("Scutece Pampers Active Baby Nr 5, 11-16 kg", "pampers active baby marimea 4", False)


def test_an_xbox_one_with_a_newer_controller_is_an_xbox_one():
    assert reject_reason("Vând consolă Xbox One S 781 GB + Controller Xbox Series", "xbox series s", False)
    assert reject_reason("Consola Xbox Series S 512GB, compatibila Xbox One", "xbox series s", False) is None


def test_stage_lights_and_bare_vacuum_bodies():
    assert reject_reason("moving head stairville mh x200 Pro am la vanzare 3 bucati", "vivo x200 pro", False)
    assert reject_reason("Corp Dyson V11 cu motor și cicloni - original", "aspirator dyson v11", False)
    assert reject_reason("Dyson V11 Absolute", "aspirator dyson v11", False) is None and reject_reason("Vivo X200 Pro 512Gb", "vivo x200 pro", False) is None


def test_one_earbud_and_what_only_fits_the_model():
    assert reject_reason("Casca dreapta Airpods 4", "airpods 4", False) and reject_reason("AirPods Pro 2 doar stanga", "airpods pro 2", False)
    assert reject_reason("AirPods 4, casca stanga si dreapta plus cutie", "airpods 4", False) is None
    assert reject_reason("Casca dreapta Airpods 4", "casca dreapta airpods 4", False) is None
    assert reject_reason("Aparat de Maruntit 3-in-1 Bosch MUZ45XCG1 Compatibil cu Robotii de Bucatarie MUM4 si MUM5", "robot bucatarie bosch mum5", False)
    assert reject_reason("Robot de bucatarie Bosch MUM5 compatibil cu accesorii MUZ5", "robot bucatarie bosch mum5", False) is None


def test_a_title_with_every_brand_has_no_price_of_its_own():
    from matching import lists_models
    assert lists_models("Vând cuptor cu microunde Samsung LG Beko Alaska Candy Heinner Whirlpool", "cuptor cu microunde samsung")
    assert not lists_models("Cuptor cu microunde Samsung GE83X, 23 l, 800W", "cuptor cu microunde samsung")
    assert not lists_models("Ceas Samsung Galaxy Watch 7 44mm compatibil Huawei Xiaomi Oppo Honor", "samsung galaxy watch 7")


def test_a_coffee_machine_is_an_espressor():
    from matching import clean_query
    assert clean_query("masina de cafea philips 3200") == "espressor philips 3200"
    assert reject_reason("Placa Televizor SAMSUNG BN94-17213N BN41-02844C UE43AU8072", "televizor samsung 43", False)


def test_a_drone_battery_is_not_the_drone():
    title = "DJI Mini 5 Pro Intelligent Flight Battery acumulator inteligent, 2788 mAh"
    assert reject_reason(title, "drona dji mini 5 pro", False) and reject_reason(title, "acumulator dji mini 5 pro", False) is None


@pytest.mark.parametrize("title,query,ok", [
    ("Ceas Digital cu Boxa Bluetooth, Alarma Adler AD 1191", "boxa bluetooth", False),
    ("Frapiera cu iluminare LED si boxa Bluetooth, 7 L", "boxa bluetooth", False),
    ("Boxa Portabila Yesido Bluetooth YSW33 3W Negru", "boxa bluetooth", True),
    ("Boxa cu Bluetooth si radio FM", "boxa bluetooth", True),
    ("Laptop microsoft surface 7th edition snapdragon x elite 16gb windows 11 pro", "surface pro 11", False),
    ("Tableta Microsoft Surface Pro 11 for Business, tablet PC black, Windows 11 Pro", "surface pro 11", True),
    ("Moto Edge Fusion 60 Motorola Fusion EDGE 60", "motorola edge 60", False),
    ("Motorola Edge 60 512 GB 12 GB ram", "motorola edge 60", True),
    ('WD My Book Duo - HDD extern, 8TB, 3.5", USB 3.0', "hdd wd red 8tb", False),
    ("WD Red HDD Intern 8TB 3.5'' SATA6 256MB IntelliPower", "hdd wd red 8tb", True),
])
def test_what_searches_of_christmas_eve_showed(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("4 capete periuta de dinti Oral B iO", "periuta de dinti oral-b io", False),
    ("Intinzator lant drujba compatibil Stihl MS 170/230/250 (OEM)", "drujba stihl ms 170", False),
    ("Corzi Chitara Electrica Fender 250L", "chitara electrica fender", False),
    ("Corzi Chitara Electrica Fender 250L", "corzi chitara electrica", True),
    ("Amplificator chitara electrica Fender", "chitara electrica fender", False),
    ("Chitara electrica Fender Squier Sonic Stratocaster", "chitara electrica fender", True),
    ("Butuc cu cheie bicicleta electrica", "bicicleta electrica", False),
    ("Vand doua umbrele carucior copii", "carucior copii", False),
    ("pungi rola de vidat aparat de vidat", "aparat de vidat", False),
    ("Motorola Moto Buds 600 Casti True Wireless ANC Negru", "casca moto", False),
    ("Casca Moto W-TEC V531", "casca moto", True),
])
def test_parts_before_the_product(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Hrana Pentru Caini Royal Canin Maxi Adult 4kg", "hrana caini royal canin", True),
    ("Recipient pentru hrana caini Royal Canin", "hrana caini royal canin", False),
    ("Anvelopa Iarna Michelin 205/55 R16 91T TL ALPIN 7 M+S", "anvelope iarna 205/55 r16", True),
    ("Cauciucuri iarna 205/55 R16 Nokian", "anvelope iarna 205/55 r16", True),
    ("Anvelopa trotineta Xiaomi Mi 3", "trotineta xiaomi mi 3", False),
    ("Husa pentru iPhone 13", "iphone 13", False),
    ("Filtru aspirator Philips PowerPro", "filtre aspirator philips", True),
])
def test_plurals_and_what_it_is_for(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


def test_titles_escaped_twice():
    from stores import parse_store
    html = '[{"name":"Royal Canin - Hran&amp;#x103; umed&amp;#x103;","permalink":"https://a.ro/x","prices":{"price":"1000","currency_minor_unit":2}}]'
    assert [i["title"] for i in parse_store("woocommerce", html.replace("&amp;", "&"), "https://a.ro")] == ["Royal Canin - Hrană umedă"]


@pytest.mark.parametrize("title,query,ok", [
    ("Saltea memory 160x200x20 cm", "saltea 160x200", True),
    ("Saltea 200 x 160 cm", "saltea 160x200", True),
    ("Saltea 160x2000", "saltea 160x200", False),
    ("Saltea 140x200", "saltea 160x200", False),
    ("Scaun birou gaming", "birou gaming", False),
    ("Scaun birou gaming", "scaun gaming", True),
    ("Birou gaming serioux razor cu led rgb, 120x60x75cm", "birou gaming", True),
    ("Mecanism canapea extensibila DELFIN VG EKSAN", "canapea extensibila", False),
])
def test_furniture(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Mașină de găurit și înșurubat Bosch GSR 120", "bormasina bosch", True),
    ("Bormasina Bosch PSB 500", "masina de gaurit bosch", True),
    ("Set perii carbune bormasina Black+Decker", "bormasina", False),
    ("Polizor unghiular Makita GA5030", "flex makita", True),
    ("Flex Makita", "polizor unghiular makita", True),
    ("Uscător de păr Dyson Supersonic", "foen dyson", True),
    ("Uscator de rufe Dyson", "foen dyson", False),
    ("Pantofi sport Nike Revolution barbati", "adidasi barbati nike", True),
    ("Pantofi sport Nike Samba", "adidas samba", False),
    ("Motofierastrau Stihl MS 170", "drujba stihl ms 170", True),
    ("Banda flex incarcare iPhone 13", "iphone 13", False),
])
def test_two_names_for_the_same_thing(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Black+Decker BDCDC18", "black and decker", True),
    ("B&O Beoplay H95", "bang olufsen beoplay", True),
    ("Sandisk Ultra 128 GB microSDXC", "card microsd 128gb", True),
    ("Memorie USB Kingston DataTraveler 64GB", "stick usb 64gb", True),
    ("Flash Drive Sandisk 64GB", "stick usb 64gb", True),
    ("Hard disk extern WD 2TB", "hdd extern 2tb", True),
    ("Mouse fara fir Logitech M185", "mouse wireless logitech", True),
    ("Casti fără fir JBL Tune", "casti wireless jbl", True),
    ("Combina frigorifica Beko RCNA366", "frigider beko", True),
    ("Frigider cu doua usi Beko", "combina frigorifica beko", False),
    ("Apa de toaleta Hugo Boss Bottled 100ml", "parfum hugo boss", True),
    ("Memorie RAM Kingston 64GB", "stick usb 64gb", False),
    ("Aspirator fara fir Bosch Unlimited", "aspirator bosch unlimited", True),
    ("Bormasina bosh", "bormasina bosch", True),
])
def test_more_names_for_the_same_thing(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Placa centrala termica Ariston toate modelele", "centrala termica ariston", False),
    ("Pompa Wilo si Grundfos centrala termica Ariston Vaillant", "centrala termica ariston", False),
    ("Centrala termica Ariston Clas One cu pompa", "centrala termica ariston", True),
    ("Termostat centrala termica Ariston", "termostat centrala ariston", True),
    ("Cheder frigider racitor garnitura arctic beko", "frigider beko", False),
])
def test_parts_of_boilers_and_fridges(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,many", [
    ("Card Memorie MicroSD 32gb 64gb 128gb 256gb Micro SD", "card microsd 256gb", True),
    ("Micro SD Sandisk 32 128 256 GB Endurance 4K Noi", "card microsd 256gb", True),
    ("Lexar microSDXC UHS-II R280/W180 (V60) 256GB", "card microsd 256gb", False),
    ("Laptop Lenovo 16GB RAM 512GB SSD 1TB HDD", "laptop lenovo 16gb", False),
])
def test_one_price_for_several_capacities(title, query, many):
    from matching import lists_models
    assert lists_models(title, query) == many


@pytest.mark.parametrize("title,query,ok", [
    ("Martisor Brosa Broscuta Chitara Electrica", "chitara electrica", False),
    ("BOSS Katana Mini Combo Chitara Electrica", "chitara electrica", False),
    ("Chitara electrica Ibanez cu amplificator", "chitara electrica", True),
    ("Cana electrica Philips", "cana electrica philips", True),
    ("Banc de lucru pentru copii 3 in 1, carucior si roaba", "carucior copii", False),
    ("Controler aparat sudura", "aparat sudura", False),
])
def test_keepsakes_and_amplifiers(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,shown", [
    ("generator curent 220v/ 650w defecte", False), ("Casti JBL defecte", False), ("Casti JBL fara defecte", True),
    ("Laptop Dell cu mici defecte estetice", True), ("Telefon defect", False),
])
def test_broken_ads_in_the_plural(title, shown):
    from app import sh_reject_reason
    assert (sh_reject_reason(title) is None) == shown


@pytest.mark.parametrize("title,query,ok", [
    ("Pietre decor acvariu Tatrapet Deep Ocean", "acvariu", False), ("Pompa aer acvariu cu accesorii", "acvariu", False),
    ("Acvariu Bol Finezja Sticla", "acvariu", True), ("Vand set acvariu Fluval Edge, filtru ascuns", "acvariu", True),
    ("Pompa aer acvariu", "pompa acvariu", True), ("Incalzire cusca caine", "cusca caine", False),
])
def test_what_goes_in_an_aquarium(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Telefon mobil Samsung Galaxy S10 128GB", "tableta samsung s10", False),
    ("Samsung Galaxy Tab S10 Ultra", "tableta samsung s10 ultra", True),
    ("Samsung Galaxy Tab S10 256GB", "tableta samsung s10", True),
    ("Tableta Samsung Galaxy Tab A9", "telefon samsung a9", False),
    ("Samsung Galaxy S24", "telefon samsung s24", True),
    ("Laptop 2 in 1 Lenovo Yoga tableta", "tableta lenovo yoga", True),
    ("KVM Switch 2 PC 3 Monitoare HDMI 4K 144Hz", "monitor 4k 144hz", False),
    ("Covor Scaun Gaming Genesis", "scaun gaming", False),
    ("Smartwatch Garmin Fenix 8", "ceas garmin fenix 8", True),
])
def test_another_kind_of_thing(title, query, ok):
    from matching import clean_query
    assert (reject_reason(title, clean_query(query), False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Ulanzi M02 Lampa LED Telefon", "telefon", False), ("Casca galena de telefon fix", "telefon", False),
    ("Telefon mobil MaxCom MM428, negru", "telefon", True), ("Telefon cu lampa si trepied", "telefon", True),
    ("Trepied Ulanzi pentru telefon", "trepied telefon", True),
    ("Cutit 325mm masina tuns iarba electric RURIS", "masina de tuns iarba", False), ("Cutit bucatar Zwilling", "cutit bucatar", True),
])
def test_things_for_a_phone(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Trepied Ulanzi pentru telefon", "trepied telefon", True), ("Microfon wireless pentru telefon", "microfon telefon", True),
    ("Lampa LED pentru laptop", "lampa laptop", True), ("Cooler pentru laptop", "cooler laptop", True),
    ("Stick pentru TV Xiaomi", "tv stick xiaomi", True), ("Stabilizator DJI Osmo Mobile pentru smartphone", "gimbal telefon", True),
    ("Pernuta pentru scaun", "perna scaun", True),
    ("Samsung folie pentru Galaxy S24", "samsung galaxy s24", False), ("Trepied pentru iPhone 15", "iphone 15", False),
    ("Lampa pentru laptop Lenovo", "laptop lenovo", False), ("Cooler laptop Lenovo", "laptop lenovo", False),
])
def test_things_made_for_something_when_they_are_what_is_searched(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


def test_headphones_with_a_microphone_are_not_a_microphone():
    assert reject_reason("Casti telefon cu microfon ALB, M1", "microfon telefon", False) == "accessory"
    assert reject_reason("Casti cu microfon Logitech", "casti microfon", False) is None


@pytest.mark.parametrize("query,one", [
    ("hartie copiator a4", False), ("samsung a5", True), ("multifunctionala a4 color", False), ("ups 1000va", False), ("router wifi 7", False),
    ("cablu hdmi 2.1 3m", False), ("monitor 4k 144hz", False), ("laptop i5 16gb", False), ("iphone 15", True), ("ryzen 7 7800x3d", True),
    ("intel core i5 14600k", True), ("sony wh-1000xm5", True), ("canon r50", True), ("ds224+", True),
])
def test_a_number_that_is_not_a_model(query, one):
    from matching import names_a_model
    assert names_a_model(query) == one


@pytest.mark.parametrize("title,query,ok", [
    ("Monitor Dell 23.8inch E2426HB Full HD Webcam", "webcam full hd", False), ("Webcam Full HD pentru monitor A4Tech", "webcam full hd", True),
    ("Sistem PC Canvas, Intel Core i7, carcasa RGB", "carcasa pc", False), ("Carcasa PC Montech KING 95", "carcasa pc", True),
    ("PC Gaming Alb i5-10400 GTX 1080 Sursa 750W", "sursa pc 750w", False), ("Sursa PC Inter-Tech 750W", "sursa pc 750w", True),
])
def test_computers_are_not_their_parts(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("query,fixed", [
    ("sac de dormit", "sac de dormit"), ("rucsac drumetie", "rucsac drumetie"), ("masaj cervical", "masaj cervical"),
    ("samsun s24", "samsung s24"), ("telefo samsung", "telefon samsung"), ("rcusac drumet", "rucsac drumet"), ("aspiratr bosch", "aspirator bosch"),
])
def test_another_form_of_a_word_is_not_a_typo(query, fixed):
    from matching import correct_query
    assert correct_query(query, {w: 9 for w in ("dormir", "drumet", "cervicala", "rucsac", "masaj", "sac")}) == fixed


@pytest.mark.parametrize("title,query,ok", [
    ("Dezumidificator de Aer Adler AD 7917 cu Compresor Alb", "compresor aer", False),
    ("Starter Auto Cu Compresor De Aer Serioux", "compresor aer", False), ("Compresor aer cu manometru", "compresor aer", True),
    ("Boxa portabila cu bluetooth JBL", "bluetooth boxa", True),
    ("Spuma activa Karcher pentru aparatul de spalat cu presiune", "aparat de spalat cu presiune karcher", False),
    ("Televizor Sony cu Android 55", "android tv sony", True),
])
def test_what_only_comes_with_another_product(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


def test_a_projector_with_android_tv_is_not_a_tv():
    assert reject_reason("Benq GV50 Videoproiector 500 Lumeni Android TV Alb", "tv android", False) == "accessory"
    assert reject_reason("Televizor TCL 32S4K QLED Android TV", "tv android", False) is None
    assert reject_reason("Videoproiector portabil Xgimi Android TV", "videoproiector android tv", False) is None


@pytest.mark.parametrize("title,query,ok", [
    ("Aspirator cu Sac Bosch BGLS2WH1H Seria 2", "sac aspirator bosch", False), ("BOSCH BGC05AAA1 Aspirator fără sac gri", "sac aspirator bosch", False),
    ("Sac de praf pentru aspirator Bosch", "sac aspirator bosch", True), ("Aspirator cu sac Bosch", "aspirator cu sac bosch", True),
    ("Apple Watch SE 3 smartwatch GPS 40mm, carcasă aluminiu Starlight, curea Sand", "curea apple watch", False),
    ("Curea Smartwatch Apple pentru Watch 42mm", "curea apple watch", True), ("Apple Curea pentru Apple Watch 42mm", "curea apple watch", True),
    ("Set filtre si perii Philips FC8007 pentru aspirator", "filtre aspirator philips", True),
])
def test_the_part_not_the_device_that_has_it(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Masina de gaurit si insurubat brushless Bosch + 1 acumulator Li-Ion 18V 2Ah", "acumulator bormasina bosch", False),
    ("Aspirator Vertical fara Fir Dyson V16 Piston Animal Capacitate Colectare 1.3L Filtru HEPA", "filtru aspirator dyson", False),
    ("Acumulator bormasina Bosch 18V 2Ah", "acumulator bormasina bosch", True), ("Filtru HEPA pentru aspirator Dyson V11", "filtru aspirator dyson", True),
    ("Aspirator Dyson V8 filtru original", "filtru aspirator dyson", True), ("Bosch Professional acumulator 18V pentru bormasina", "acumulator bormasina bosch", True),
    ("Masina de gaurit Bosch cu acumulator 18V", "bormasina bosch cu acumulator", True),
])
def test_the_battery_or_the_filter_not_the_tool(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Filtru HEPA aspirator Albatros Siena si Imperia", "aspirator cu filtru hepa", False), ("Aspirator cu filtru HEPA Zelmer", "aspirator cu filtru hepa", True),
    ("Acumulatori bormasina filetanta BOSCH", "bormasina bosch cu acumulator", False), ("Bormasina cu acumulator Bosch", "bormasina bosch cu acumulator", True),
    ("Filtru HEPA pentru aspirator", "filtru hepa aspirator", True),
])
def test_the_device_with_a_part_not_the_part(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


def test_parts_of_a_coffee_machine():
    q = "espressor delonghi magnifica"
    assert reject_reason("Tava picurare-scurgere espressor Delonghi Magnifica Esam 03/04", q, False) == "accessory"
    assert reject_reason("robinet espressor Delonghi magnifica-duza lapte", q, False) == "accessory"
    assert reject_reason("Espressor Automat Delonghi Magnifica S ECAM22.110", q, False) is None
    assert reject_reason("Tava picurare espressor Delonghi Magnifica", "tava espressor delonghi magnifica", False) is None


def test_a_loose_filter_with_the_brand_first():
    q = "aspirator cu filtru hepa"
    assert reject_reason("Tineco Filtru HEPA si Ansamblu Capac Albastru pentru Aspirator Vertical", q, False) == "accessory"
    assert reject_reason("VSGO Filtru HEPA pentru Aspirator si Suflanta", q, False) == "accessory"
    assert reject_reason("Tesla BG200R Aspirator cu Sac 800W Filtru Lavabil HEPA", q, False) is None


@pytest.mark.parametrize("title,query,ok", [
    ("Tigai si seturi Tigaie wok Tefal Cook Natural B5791902, 28 cm, invelis", "tigaie tefal 28", True),
    ("Tigai si seturi Tigaie wok Tefal Cook Natural B5791902, 28 cm, invelis", "tigaie tefal 28cm", True),
    ("Tigaie Tefal Renew 28cm", "tigaie tefal 28 cm", True), ("Tigaie Tefal Renew 24cm", "tigaie tefal 28 cm", False),
    ("Tigaie Tefal Renew 24 cm B28", "tigaie tefal 28", False),
    ("Placă de Dezvoltare Compatibilă cu Arduino UNO (ATmega328p și CH340)", "arduino uno", True),
    ("Placă de Expansiune pentru Arduino UNO", "arduino uno", False), ("Shield CNC pentru Arduino UNO", "arduino uno", False),
    ("Placă de Dezvoltare Compatibilă cu Arduino Nano", "arduino uno", False),
])
def test_pans_in_centimetres_and_boards_of_other_makers(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ('Monitor Gaming LG 27" QHD 180Hz', "monitor 27 1440p", True), ('Monitor Dell 27" 2560x1440 IPS', "monitor 27 qhd", True),
    ('Monitor Dell 27" Full HD', "monitor 27 1440p", False), ("Webcam Logitech Full HD", "webcam 1080p", True),
    ('Televizor LG 55" Ultra HD', "televizor lg 55 4k", True), ("Videoproiector 3840x2160", "videoproiector 4k", True),
])
def test_names_of_resolutions(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ('Husă pentru laptop 15.6" neagră', "husa laptop 15.6", True), ("Husă laptop universală pentru 15-16 inch, neagră", "husa laptop 15.6", True),
    ("Husa laptop Case Logic Huxton 3205364, 15,6 inchi, neagra", "husa laptop 15.6", True), ("Husa laptop 13-14 inch", "husa laptop 15.6", False),
    ("Laptop Lenovo V15 15.6 FHD i5", "laptop lenovo 15.6", True), ("Saltea ortopedica 160 / 200", "saltea 160x200", True),
    ("Saltea 200x160 cm", "saltea 160 x 200", True), ("Saltea 140x200", "saltea 160x200", False), ("Pat 160/200 de vanzare", "saltea 160x200", False),
    ('Bicicleta 16" fetita + casca', "casca bicicleta", False), ("Casca bicicleta copii", "casca bicicleta", True),
])
def test_bags_by_screen_size_and_mattresses(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Hota clasica Studio Casa Olymp 60 cm Wh 2 motoare", "hota 60 cm", True), ("Hota Clasica Ikea Inox 60cm", "hota 60 cm", True),
    ("Hota Clasica Ikea Inox 90cm", "hota 60 cm", False), ("Prelungitor 1.5m alb", "prelungitor 5m", False), ("Prelungitor 5 m alb", "prelungitor 5m", True),
    ("Prelungitor 1,5 m alb", "prelungitor 1.5m", True), ("Acumulator Makita 18V 5.0Ah", "acumulator makita 5ah", True),
    ("Acumulator Makita 18V 1.5Ah", "acumulator makita 5ah", False), ("Tableta grafica Wacom Soft Case Medium", "tableta grafica wacom", False),
    ("Sistem electronic trotineta electrica Ninebot Max G30", "trotineta electrica ninebot", False),
    ("Canon RF 70-200mm f/2.8L IS USM", "canon rf 70-200 2.8", True), ("Masina de spalat LG 10.5 kg", "masina de spalat 10.5 kg", True),
])
def test_lengths_and_capacities_with_decimals(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


def test_ads_to_be_repaired():
    from app import sh_reject_reason
    assert sh_reject_reason("Trotinetă electrică Segway Ninebot D18 – pentru reparații") == "broken / for parts"
    assert sh_reject_reason("Trusa pentru reparatii auto") is None


@pytest.mark.parametrize("title,query,ok", [
    ("Stihl Disc motocoasa de umar 22T tip dalta", "motocoasa stihl", False), ("Cap trimmer STIHL AutoCut 40-2, pentru motocoasa", "motocoasa stihl", False),
    ("Angrenaj unghiular (reductor) original motocoasa Stihl FS55", "motocoasa stihl", False), ("motocoasa Stihl fs55", "motocoasa stihl", True),
    ("Stihl FS 55 motocoasa cu disc si fir", "motocoasa stihl", True), ("Rezerva Pistol De Lipit 6 buc 100 x 11 mm", "pistol de lipit", False),
    ("Batoane silicon transparente, rezerve pistol lipit", "pistol de lipit", False), ("PHILIPS Avent tetină pentru biberon", "biberon philips avent", False), ("Baza cu Isofix Chipolino pentru Scaunele Auto Amore", "scaun auto isofix", False),
    ("Saltea patut copii 60x120cm cu protectie", "patut copii", False), ("Lada frigorifica Beko CF200CWN, 198 l", "congelator 200l", True), ("Combina frigorifica Bosch 260 l", "frigider 200l", False),
    ("Masina de spalat vase slim Beko, 10 seturi", "masina de spalat vase 45 cm", True),
    ("HANDY Pistol de lipit 7mm alb", "pistol de lipit", True),
    ("Aprinzator electric gratar, 800W", "gratar electric", False), ("Disc motocoasa Stihl 255 mm", "disc motocoasa stihl", True),
])
def test_blades_and_refills_named_before_the_tool(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Ulei de motor Castrol EDGE Turbo Diesel 5W-40 1L", "ulei motor castrol 5w40", True), ("Ulei Motor CASTROL Magnatec 5W30 1L SAE: 5W-30", "ulei motor castrol 5w40", False),
    ("Set 4 jante aliaj AGT 17 inch 5x114.3 ET40", "jante aliaj 17", True), ("Jante aliaj 17 zoll Kia Stonic", "jante aliaj 17", True),
    ("Jante aliaj R17 5x112", "jante aliaj 17", True), ("Vand jante aliaj Skoda 17", "jante aliaj 17", True), ("Jante aliaj 18 inch 5x112", "jante aliaj 17", False),
    ("Piulite Jante Aliaj M12x1.5 Toyota Hilux 17", "jante aliaj 17", False), ("Radiera minge de fotbal", "minge fotbal", False),
    ("Minge Fotbal FIFA World Cup 26, Nr. 5", "minge fotbal", True),
])
def test_oil_grades_and_wheels(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


def test_what_people_buy_is_not_a_typing_mistake():
    from matching import correct_query
    seen = {"pink": 9, "topo": 9, "nuki": 9, "mere": 9, "canale": 9, "baterii": 9}
    for q in ("masa ping pong", "topor", "nuci", "miere", "canapele", "balerini"):
        assert correct_query(q, seen) == q
    assert correct_query("trambulna", seen) == "trambulina" and correct_query("cratta inox", seen) == "cratita inox"


@pytest.mark.parametrize("title,query", [
    ("Sampon L'Oréal Paris Elseve", "sampon loreal"), ("Sampon Loreal Paris", "sampon l'oreal"), ("Blugi Levi’s 501 Original", "blugi levis 501"),
    ("Blugi Levis 501", "blugi levi's 501"), ("Whisky Jack Daniel's Honey", "whisky jack daniels"),
])
def test_names_with_an_apostrophe(title, query):
    from matching import clean_query
    assert reject_reason(title, clean_query(query), False) is None


@pytest.mark.parametrize("title,query,ok", [
    ("VENTION HDMI 2.0 Cablu prelungitor negru 1m", "cablu hdmi 2.1", False), ("GEMBIRD HDMI 2.1 cablu Negru 2m", "cablu hdmi 2.1", True),
    ("Cablu HDMI v2.1 8K 1.5m", "cablu hdmi 2.1", True), ("Cablu HDMI 1.4 Lungime 2.1 m", "cablu hdmi 2.1", False), ("Cablu HDMI 1.5 m", "cablu hdmi 1.5m", True),
    ("Cablu HDMI 2.1 Ugreen 3 m", "cablu hdmi", True), ("Mop plat cu maner telescopic", "telescop", False), ("Telescopul Celestron AstroMaster", "telescop", True),
    ("Lumea microscopica 3D", "microscop", False), ("Microscop digital USB", "microscop", True), ("Scara telescopica 2.9m", "scara telescopica", True),
])
def test_cable_versions_and_words_that_only_begin_alike(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("KONIX Nintendo Switch/OLED rucsac Gaming NARUTO Naruto", "nintendo switch oled", False), ("SONY PlayStation 5 Slim suport vertical", "ps5 slim", False),
    ("ROLLIN ACCPRO LCD Sticlă de protecție - Canon EOS R50", "canon r50", False), ("Kindle Paperwhite User Guide: An Easy-And-Quick-To-Use", "kindle paperwhite", False),
    ("GoPro The Remote Telecomanda pentru HERO9 Black/HERO12", "gopro hero 12", False), ("Cameră de acțiune GoPro – Lit Hero, 12 MP, neagră", "gopro hero 12", False),
    ("GoPro Hero 12 Black Camera de Actiune 5.3K 27MP", "gopro hero 12", True), ("Nintendo Switch OLED, geanta, jocuri", "nintendo switch oled", True),
    ("Nintendo Switch OLED cu geanta transport", "nintendo switch oled", True), ("Geanta Nintendo Switch OLED", "geanta nintendo switch oled", True),
    ("Rucsac laptop Asus ROG 17", "rucsac asus rog", True), ("Laptop Lenovo IdeaPad 3 + geanta", "lenovo ideapad 3", True),
])
def test_what_a_thing_really_is_stands_at_the_end(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("EasyGlass Samsung Galaxy A55 5G", "samsung a55", False), ("SAMSUNG ET-SOL30SPEGEU Galaxy Watch7 curea sport S/M roz", "galaxy watch 7", False),
    ("[Pachet 2x] Rama protectie, bezel Apple Watch Ultra 2 + folie sticla Spigen", "apple watch ultra 2", False),
    ("Tastatura Laptop Lenovo LEGION 5 15ARH7 (2020) iluminata", "lenovo legion 5", False), ("Tastatura Laptop Lenovo LEGION 5 15ARH7", "tastatura lenovo legion 5", True),
    ("Tastatura Asus ROG Strix Scope RX", "asus rog strix", True), ("Laptop Gaming Lenovo Legion 5 tastatura iluminata", "lenovo legion 5", True),
    ("[NOU] iPhone 13 128GB", "iphone 13", True), ("Curea Samsung ET-SFR30MBEGEU Galaxy Watch7", "curea galaxy watch 7", True),
])
def test_laptop_parts_and_samsung_extras(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("BIGBEN DualSense Thumb Grips (3 perechi) pentru controller PS5", "dualsense", False), ("Shoot & Drive Pack For Dualsense Controller Lexip", "dualsense", False),
    ("Playstation Portal & Dualsense Controllers Charger", "dualsense", False), ("Controller Wireless PlayStation 5 (PS5) DualSense V2, White", "dualsense", True),
    ("Meta Quest 3 Touch Plus Controller Active Straps", "meta quest 3", False), ("Meta Quest 3 Fit Kit", "meta quest 3", False),
    ("Meta Quest 3 Facial Interface & Head Strap Blue", "meta quest 3", False), ("Meta Quest 3 512GB VR + Accesorii BOBOVR", "meta quest 3", True),
    ("FREEWELL DJI Mini 4 Pro Gradient Filters 2 buc.", "dji mini 4 pro", False), ("FREEWELL DJI MINI 4 PRO - ALL DAY - 6PACK set de filtre", "dji mini 4 pro", False),
    ("Drona DJI Mavic Mini 4 Pro cu RC 2", "dji mini 4 pro", True), ("Mop de colț de rezervă original Roborock - S8 MaxV Ultra, 2 buc", "roborock s8", False),
    ("LEGO Technic - Masina Dodge Charger R/T din Fast and Furious 42231, 1516 piese", "lego technic", True), ("Vand imprimanta HP LaserJet P2055dn 6 tonere rezerva", "imprimanta hp laserjet", True),
    ("Laptop Asus Vivobook 15.6", "laptop asus vivobook 15", True), ("Laptop Asus Vivobook 15.6", "laptop asus vivobook 16", False),
    ("Grilaj tava espressor Delonghi Magnifica s Ecam21-22", "delonghi magnifica", False), ("Tava picurare-scurgere espressor Delonghi Magnifica", "delonghi magnifica", False),
    ("robinet espressor Delonghi magnifica-duza lapte", "delonghi magnifica", False), ("DELONGHI ECAM 22.115B Magnifica espressor automat 1450W", "delonghi magnifica", True),
    ("Placi Waffe Tefal Optigrill + 2 Bucati Negru", "tefal optigrill", False), ("KONIX MYTHICS PS5 Dualsense Controller Geantă de călătorie + set", "dualsense", False),
    ("Tefal baking tray XA725870, for OptiGrill (anthracite, 1.6 liters)", "tefal optigrill", False), ("Gratar electric Tefal OptiGrill+ GC706D34", "tefal optigrill", True),
    ("PHILIPS HD9959/00 Airfryer XXL accesoriu pentru grătar negru", "philips airfryer xxl", False),
    ("PHILIPS HD9953/00 Airfryer XXL Profi set pentru coacerea pizzei", "philips airfryer xxl", False),
    ("Friteuza Aer Cald Philips Combi XXL Airfryer HD9880/90", "philips airfryer xxl", True), ("Aspirator Roborock S8 cu statie si set de filtre", "roborock s8", True),
    ("Masina de spalat vase incorporabila Bosch Serie 6", "bosch serie 6 masina de spalat", False), ("Masina de spalat vase Beko", "masina de spalat vase beko", True),
    ("Masina de spalat rufe Bosch Serie 6", "bosch serie 6 masina de spalat", True),
    ("Masina de tuns iarba Bosch", "masina de tuns philips", False), ("Masina de tuns iarba Bosch", "masina de tuns iarba bosch", True), ("Masina de tuns gazon Bosch", "masina de tuns iarba bosch", True),
])
def test_extras_for_consoles_drones_and_kitchen_machines(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("COREPAD Skatez Pro 280 Logitech G PRO X Superlight 2", "logitech g pro x superlight", False), ("Skates Logitech G900/G-PRO X Superlight", "logitech g pro x superlight", False),
    ("Pachet 2 mouse feet Razer Deathadder Chroma picioruse mouse", "razer deathadder", False), ("Mouse Razer DeathAdder Essential Ergonomic Negru", "razer deathadder", True),
    ("Cooler original intel i5-14400F", "intel i5 14400f", False), ("Procesor INTEL Core i5-14400F, Socket LGA1700 Tray, fara cooler", "intel i5 14400f", True),
    ("Placă de Sunet Externă USB HyperX Cloud II Controler Audio 7.1 Surround", "hyperx cloud 2", False), ("HyperX 7.1 Surround USB Sound Card (Cloud II)", "hyperx cloud 2", False),
    ("Casti hyperx cloud 2", "hyperx cloud 2", True), ("NINTENDO Xenoblade Chronicles 2 Nintendo Switch 2 Edition (Switch 2)", "nintendo switch 2", False),
    ("Consola Nintendo Switch 2 Mario Kart World Edition", "nintendo switch 2", True), ("Nintendo Switch 2", "nintendo switch 2", True), ("Role si patine copii", "role copii", True), ("Millarco Twin Skates – patine cu rotile tip skateboard", "patine rotile", True),
])
def test_mouse_feet_coolers_and_sound_cards(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("EINHELL GC-ET 4530 cap de motocoasă", "motocoasa", False), ("Motocoasa pe benzina 8.3cp, 58cc, accesorii incluse", "motocoasa", True),
    ("carucior aparat sudura tras tabla spotter", "aparat sudura", False), ("Aparat de sudura invertor URAL MMA 300", "aparat sudura", True),
    ("Lant drujba Stihl MS 170", "drujba stihl", False), ("Lant drujba Stihl MS 170", "lant drujba stihl", True), ("Disc polizor 125mm", "polizor", False),
    ("Polizor unghiular (flex) 2200W, disc 125mm", "polizor unghiular", True), ("Motocoasa cu cap de trimmer si disc", "motocoasa", True),
])
def test_heads_chains_and_discs_of_garden_tools(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Lampa de birou reglabila cu senzor tactil si USB,Fashion Wind", "birou reglabil", False), ("Mini Ventilator Delight USB Birou 5V Compact Reglabil", "birou reglabil", False),
    ("GEMBIRD MA-DA1U-01 Braț reglabil de suport pentru monitor de birou", "birou reglabil", False), ("Vand 1 x Scaun birou negru, reglabil, cu brațe", "birou reglabil", False),
    ("Birou copii reglabil in înăltime", "birou reglabil", True), ("Scaun birou negru, reglabil", "scaun birou", True), ("Lampă de birou LED 3W cu clemă", "lampa led birou", True),
    ("Fileu Tenis De Masa", "masa ping pong", False), ("Fata de masa 160x200", "masa extensibila", False), ("Masa extensibila cu 4 scaune", "masa extensibila", True),
    ("Set masa si 4 scaune bucatarie", "masa bucatarie", True), ("Lenjerie de pat dublu bumbac", "pat dublu", False), ("Pat dublu cu saltea si lada", "pat dublu", True),
    ("Noptiera pat tapitat", "pat tapitat", False), ("Husa canapea 3 locuri", "canapea 3 locuri", False), ("Baterie chiuveta bucatarie", "chiuveta bucatarie", False),
    ("Baterie chiuveta bucatarie", "baterie chiuveta", True), ("Chiuveta bucatarie granit cu baterie", "chiuveta bucatarie", True), ("Pompa bicicleta cu manometru", "bicicleta", False),
    ("Scaun copil bicicleta Thule", "bicicleta copil", False), ("Scaun copil bicicleta Thule", "scaun bicicleta copil", True), ("Camera bicicleta 26", "bicicleta 26", False),
    ("Bicicleta copii 20 inch cu roti ajutatoare si cos", "bicicleta copii 20 inch", True), ("Capac wc soft close", "capac wc", True), ("Vas wc suspendat cu capac", "wc suspendat", True),
])
def test_what_stands_on_a_desk_a_table_or_a_bed(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Cuptor microunde incorporabil Bosch BFL523MB4", "cuptor incorporabil bosch", False), ("Cuptor cu microunde Samsung 23L", "cuptor samsung", True),
    ("Cuptor Incorporabil Bosch HBF133BR0 Electric 66L cu functie microunde", "cuptor incorporabil bosch", True),
    ("Bucatarie Copii Procart Abur Rece Robinet Pompa Apa Accesorii", "robinet bucatarie", False), ("Robinet bucatarie Leziter Corin", "robinet bucatarie", True),
])
def test_an_oven_is_not_a_microwave(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title,query,ok", [
    ("Patura pat dublu", "pat dublu", False), ("Lenjerii pat dublu - NOI - bumbac", "pat dublu", False), ("Pat dublu Miami 140x200 cm stejar", "pat dublu", True),
    ("Patut copii lemn masiv", "patut copii", True), ("Lampa Dulap Yeelight LED 40cm", "dulap", False), ("DIGITUS N-97617 19 coll dulap de rețea ghidaj cabluri", "dulap", False),
    ("DIGITUS dulap de rețea 19 inch", "dulap retea", True), ("Dulap haine 3 usi alb", "dulap", True), ("Robinet flotor vas wc", "vas wc", False), ("Vas WC suspendat Ideal Standard Tesi", "vas wc", True),
    ("Vand geamuri cabina dus", "cabina dus", False), ("Cabina dus cu hidromasaj, geam securizat", "cabina dus", True),
    ("Bomboane cu miere si vitamina C Auchan, 125 g", "vitamina c", False), ("Vitamina C 1000 mg, 60 comprimate", "vitamina c", True), ("Solgar Ester-C Plus 500 mg vitamina C 50 capsule", "vitamina c", True),
    ("Vand vitamine calciu si vitamina C", "vitamina c", True),
])
def test_bedding_fittings_and_food_with_vitamins(title, query, ok):
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("query", ["chitara acustica", "lanseta crap", "masina de cusut", "tesatura bumbac", "caserola termica", "patina de gheata", "obiective nikon",
                                   "dinte de lapte", "creatina monohidrat", "ventilatoare pc", "lumanare parfumata", "statii de incalcat", "banc de lucru", "sireturi albe", "teava cupru"])
def test_words_seen_in_shop_titles_are_not_typos(query):
    from matching import correct_query
    assert correct_query(query, {"crop": 9, "acoustics": 9, "tastatura": 50, "castrol": 9, "razer": 90, "dinti": 9, "bani": 9, "seturi": 9, "tava": 30}) == query


@pytest.mark.parametrize("title,query,ok", [
    ("Plug Cartofi Motosapa Si Motocultor Tip 2 Evotools 681038", "motosapa", False),
    ("Rarita Fixa Motosapa Si Motocultor Tip 2 Evotools", "motosapa", False),
    ("Reductor motosapǎ,frezǎ grǎdinǎ", "motosapa", False),
    ("Motosapa Detoolz 7CP cu plug si rarita", "motosapa", True),
    ("Plug reversibil motosapa", "plug motosapa", True),
    ("Jameson Irish Whiskey 0.7L", "whisky jameson", True),
    ("Havana Club Rum 7YO", "rom havana", True),
])
def test_tools_of_a_tiller_and_names_of_spirits(title, query, ok):
    assert (reject_reason(title, query, False) is None) is ok


@pytest.mark.parametrize("title,query,ok", [
    ("Grand Theft Auto V Premium Online Edition - PS4", "gta 5 ps4", True),
    ("Grand Theft Auto V Premium Online Edition - PS4", "gta v", True),
    ("GTA IV PC", "gta 5", False),
    ("EA Sports FC 26 PS5", "fc26 ps5", True),
    ("EA Sports FC 25 PS5", "fc26 ps5", False),
    ("Diablo IV - PS5", "diablo 4 ps5", True),
    ("Final Fantasy VII Rebirth PS5", "final fantasy 7", True),
    ("Final Fantasy XVI PS5", "final fantasy 7", False),
])
def test_numbers_of_games(title, query, ok):
    assert (reject_reason(title, query, False) is None) is ok


def test_a_console_is_asked_by_its_kind_when_only_cases_came():
    from matching import other_name
    assert other_name("nintendo switch 2") == "consola nintendo switch 2" and other_name("ps5 slim") == "consola ps5 slim"
    assert other_name("mario kart switch") is None and other_name("switch tp-link 8 porturi") is None
