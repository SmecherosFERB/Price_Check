"""The "Models found" row of a general search."""
import pytest

import models


@pytest.mark.parametrize("title, name", [
    ("Casti JBL Handsfree Bluetooth Tune 235BT MultiPoint A2DP Alb", "JBL Tune 235BT"),
    ("Căști wireless on-ear JBL Tune 520BT Pure Bass Sound, Bluetooth, Black", "JBL Tune 520BT"),
    ("Telefon mobil Samsung Galaxy S26 Ultra 5G, 256GB, 12GB RAM, Titanium", "Samsung Galaxy S26 Ultra"),
    ("Telefon mobil Xiaomi 18 Pro 512GB 12GB RAM Dual Sim 5G Black", "Xiaomi 18 Pro"),
    ("RAZER DeathAdder V3 Pro + HyperPolling Wireless Dongle set negru", "Razer DeathAdder V3 Pro"),
    ("Frigider Beko B5RDNE504LDM", "Beko B5RDNE504LDM"),
    ("Canon EOS R5 Mark II Aparat foto Mirrorless Full-Frame 8K Body", "Canon EOS R5 Mark II"),
])
def test_the_name_of_a_model_is_read_from_a_title(title, name):
    assert models.model_of(title)[1] == name


def test_the_same_model_written_differently_is_one():
    assert models.model_of("Casti JBL Tune 520 BT, negru")[0] == models.model_of("JBL Tune 520BT Casti Bluetooth alb")[0]
    assert models.model_of("Samsung Galaxy A57 5G 128GB")[0] == models.model_of("Telefon Samsung Galaxy A57, 256GB")[0]
    assert models.model_of("JBL Flip 7")[0] != models.model_of("JBL Flip 6")[0]
    assert models.model_of("Razer DeathAdder V3")[0] != models.model_of("Razer DeathAdder V3 Pro")[0]


@pytest.mark.parametrize("title", ["Husa Samsung Galaxy S26", "Boxa portabila cu LED, 40 W", "", "Tableta ciocolata de post 50 g"])
def test_nothing_is_invented(title):
    assert models.model_of(title) is None


def offer(title, price, store, **more):
    return {"title": title, "price": price, "store": store, "store_id": store, "url": f"https://{store}.ro/{price}", "image": None,
            "sh": False, "out_of_stock": False, **more}


OFFERS = [offer("Casti JBL Tune 520BT negru", 180, "a"), offer("JBL Tune 520BT alb", 169, "b", image="https://b.ro/x.jpg"), offer("Casti JBL Tune 730BT", 300, "a"),
          offer("Casti JBL Live 770NC", 500, "a"), offer("JBL Tune 520BT", 20, "c", sh=True), offer("JBL Tune 520BT", 30, "d", out_of_stock=True)]


def test_a_general_search_lists_its_models_with_the_lowest_new_price():
    got = models.summary(OFFERS, "casti jbl")
    assert [m["name"] for m in got][0] == "JBL Tune 520BT" and len(got) == 3
    assert got[0]["price"] == 169 and got[0]["stores"] == 2 and got[0]["image"] == "https://b.ro/x.jpg"


def test_a_search_for_one_model_needs_no_list():
    assert models.summary(OFFERS, "jbl tune 520bt") == []
    assert models.summary(OFFERS[:3], "casti jbl") == []  # two models: the list below is enough


def test_the_same_jacket_in_other_sizes_is_one_offer():
    import app
    rows = [{"title": f"Geaca barbati Jack & Jones, cu gluga, Negru (SELECTATI MARIMEA: {s})", "price": 243.0, "url": f"https://s.ro/{s}", "image": None, "stock": None} for s in ("M", "L", "2XL")]
    rows += [{"title": "Adidasi barbati Nike Dunk, marimea 42", "price": 500.0, "url": "https://s.ro/42", "image": None, "stock": None}]
    got = app.CLOTHES_SIZE
    assert all(got.search(r["title"]) for r in rows)
    assert not got.search("Samsung Galaxy S24, 256GB") and not got.search("Televizor LG 55, seria M5") and not got.search("Tesla Model S") and not got.search("Casti Sony, 40 mm")


@pytest.mark.parametrize("title, query", [
    ("Masina de spalat cu presiune 100bar 1400W Hikoki AW100LAZ", "masina de spalat"), ("Tableta ciocolata cu lapte Lindt Excellence, 100 g", "tableta"),
    ("Nowsonic Spin Doctor Mini Suport Tableta", "tableta"), ("MARCO MARTELY Sauvage - parfum auto pentru bărbați", "parfum barbati"),
    ("Cheie drujba 13-19 Micul Padurar", "drujba"), ("Volanta Drujba Elefant 5200 Metal", "drujba"), ("Cearceaf de pat cu elastic Heinner Home, 140 x 200 cm", "pat 140x200")])
def test_not_what_is_searched(title, query):
    from matching import reject_reason
    assert reject_reason(title, query, False)


@pytest.mark.parametrize("title, query", [
    ("Masina de spalat rufe Heinner HWM-H6010", "masina de spalat"), ("Masina de spalat cu presiune Karcher K5", "masina de spalat cu presiune"), ("WACOM Intuos S tabletă grafică", "tableta grafica"),
    ("Issey Miyake / L'Eau D'Issey Homme - Eau de Toilette 200 ml", "parfum barbati"), ("ESCADA Magnetism Apă de parfum pentru femei 75 ml", "parfum dama"),
    ("Saltea cu arcuri pocket Somnia, 160×200, inaltime 40 cm", "saltea 160x200"), ("Suport tableta auto", "suport tableta")])
def test_what_is_searched(title, query):
    from matching import reject_reason
    assert reject_reason(title, query, False) is None


@pytest.mark.parametrize("title, query", [
    ("Cric bicicleta copii WOOM 2-3", "bicicleta copii"), ("Decorațiuni de acvariu din ceramică trunchi de copac", "acvariu"), ("Borne acumulator auto Carpoint 12V, set 2 bucati", "acumulator auto"),
    ("Plansa de pus sub litiera pisicii", "litiera pisici"), ("Mansoane din spuma stalp trambulina, 12 buc.", "trambulina"), ("MNC Organizator auto care se agață de scaun", "scaun auto"),
    ("Chipsuri cu gust de hamburger de vita la gratar Lay's Wavy, 115 g", "gratar"), ("Tortellini cu carne Antica Corte, 250 g", "cort"), ("Aspirator nazal Batista Bebelusului", "aspirator"),
    ("Aspirator vertical Qilive Q.5385, 22.2 V, autonomie 45 min, negru", "aspirator auto"), ("Ulei masina cusut 20 ml, Prym", "masina de cusut")])
def test_goes_with_it_but_is_not_it(title, query):
    from matching import reject_reason
    assert reject_reason(title, query, False)


@pytest.mark.parametrize("title, query", [
    ("Lant bicicleta Shimano 9 viteze", "lant bicicleta"), ("Filtru acvariu Aquael Fan 1", "filtru acvariu"), ("Trambulina 244 cm cu plasa de siguranta", "trambulina"),
    ("Redresor auto 12V", "redresor auto"), ("Grătar electric Tefal GC714834", "gratar"), ("Aspirator auto umed-uscat 12V 60W", "aspirator auto"),
    ("Scaun Auto Juju Safe Rider i-Size", "scaun auto"), ("Set 2 anvelope bicicleta 26", "anvelope bicicleta")])
def test_goes_with_it_and_is_searched(title, query):
    from matching import reject_reason
    assert reject_reason(title, query, False) is None


def test_books_are_not_the_things_in_their_titles():
    import topics
    assert topics.is_a_book("Conni merge cu cortul - Liane Schneider", "cort")
    assert topics.is_a_book("Clubul Dys. Angela si trambulina - Nadine Brun-Cosme", "trambulina")
    assert not topics.is_a_book("Conni merge cu cortul - Liane Schneider", "carte conni")
    assert not topics.is_a_book("Harry Potter si camera secretelor - J.K. Rowling", "harry potter")
    assert not topics.is_a_book("Cort 4 persoane - Easy Camp", "cort")
    assert not topics.is_a_book("Storcator lamaie, 22 cm, aluminiu - Zokura", "storcator")
    assert not topics.is_a_book("Samsung Galaxy Tab - Titan Gray", "tableta")


@pytest.mark.parametrize("title, brand", [
    ("Casti gaming LOGITECH G733", "Logitech"), ("Aspirator Mana Black+Decker NVB12AV", "Black+Decker"), ("Husa Black pentru Samsung", None), ("Suport compatibil Dyson V11", None),
    ("Cafea boabe Espresso Intenso 1kg", None), ("SSD Intenso 2TB", "Intenso"), ("Capsule Dolce Gusto Lungo", None), ("Parfum Dolce & Gabbana The One", "Dolce & Gabbana"), ("Bormasina 13 mm 650W", None)])
def test_the_brand_in_a_title(title, brand):
    import models
    assert models.brand_of(title) == brand


@pytest.mark.parametrize("title, query, ok", [
    ("Apple MacBook Air 13 M5/10C CPU 10C GPU/16GB/1TB SSD - Albastru", "ssd 1tb", False), ("Lenovo ThinkPad T14 Ryzen 7 16GB SSD 1TB", "ssd 1tb", False), ("SSD Samsung 990 Pro 1TB", "ssd 1tb", True),
    ("Crucial X9 1TB SSD extern pentru MacBook", "ssd 1tb", True), ("Samsung T7 SSD 1TB compatibil MacBook", "ssd 1tb", True), ("Manseta Tensiometru Veroval Duo Control M", "tensiometru", False),
    ("Manseta Tensiometru Veroval Duo Control M", "manseta tensiometru", True), ("Legume la tigaie Hortex, 400 g", "tigaie", False), ("Capac pentru tigaie 28 cm", "capac tigaie", True)])
def test_a_part_a_computer_and_a_dish(title, query, ok):
    from matching import reject_reason
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title, query, ok", [
    ("Bratara ceas Seiko din titan", "ceas seiko", False), ("Ceas Seiko cu bratara din titan", "ceas seiko", True), ("Bratara ceas Seiko 20mm", "bratara ceas", True), ("Curea ceas piele 22 mm", "curea ceas", True),
    ("Lustra copii chitara", "chitara", False), ("Set corzi chitara clasica", "corzi chitara", True), ("Freze motosapa-motocultor", "motosapa", False), ("Motosapa freza pe benzina Campion", "motosapa", True),
    ("Ceas desteptator decorativ cu alarma, de birou", "birou", False), ("Lampa de birou LED", "lampa birou", True), ("Scaun de birou ergonomic", "scaun birou", True), ("Birou cu 3 sertare", "birou", True),
    ("Evaporator Radiator Aluminiu Frigider Candy", "frigider", False), ("Frigider cu compresor inverter", "frigider", True)])
def test_things_of_a_watch_a_desk_a_fridge(title, query, ok):
    from matching import reject_reason
    assert (reject_reason(title, query, False) is None) == ok


def test_a_desk_lamp_by_another_name():
    from matching import reject_reason
    assert reject_reason("Veioza / Lampa Metalica de birou LED reincarcabila", "lampa led birou", False) is None


@pytest.mark.parametrize("title, name", [
    ("Xiaomi Perie principala Xiaomi SKV4128TY", "Xiaomi SKV4128TY"), ("Aspirator robot Roborock Qrevo 2 Pro", "Roborock Qrevo 2 Pro"), ("Masina de tuns iarba Detoolz latime 40 cm", None)])
def test_plain_words_are_not_the_name(title, name):
    import models
    found = models.model_of(title)
    assert (found and found[1]) == name


@pytest.mark.parametrize("title, query, ok", [
    ("100% Pure Whey - 900 g", "proteina whey", True), ("Impact Whey Protein", "proteina whey", True), ("Creatine Monohydrate 300 g", "creatina", True), ("Protein Ice Cream - 500 g", "proteina", False),
    ("Happy Dog Pur Italy - Conserva, sursa unica de proteine", "proteine", False), ("Baton proteic 60 g", "baton proteic", True), ("Izolat proteic din mazare", "proteine", True), ("Protein Bar", "whey", False),
    ("Perdea din voal P42V2", "perdele", True), ("Cordon de strangere Pufo pentru draperie sau perdea cu magnet", "perdele", False), ("Perdea dus Actuel, 180x200cm", "perdele", False),
    ("Perdea dus Actuel, 180x200cm", "perdea dus", True), ("Instalatie de Craciun Actuel, tip perdea, 96 LED-uri", "perdele", False), ("Instalatie de Craciun tip perdea", "instalatie perdea", True),
    ("Cercei argintii eleganti", "cercei argint", False), ("Cercei din argint 925", "cercei argint", True), ("4 inele argintate pentru servetele", "inel argint", False), ("Curea Bratara Fitness Xiaomi Mi Band 7", "bratara", False),
    ("Bratara fitness Xiaomi Smart Band 9", "bratara fitness", True), ("Samsung Galaxy S24 argintiu", "samsung galaxy s24", True)])
def test_supplements_curtains_jewellery(title, query, ok):
    from matching import reject_reason
    assert (reject_reason(title, query, False) is None) == ok


def test_small_shops_are_asked_only_for_their_things():
    import topics
    assert topics.about("proteina whey") == {"supplements"} and "curtains" in topics.about("perdele living") and "jewelry" in topics.about("cercei argint")


def test_a_search_form_with_its_fields_in_the_address_too():
    from detect import template_from_form
    form = '<form action="/index.php5?module=Frontend&action=search" method="get"><input type="hidden" name="module" value="Frontend"><input type="hidden" name="_token" value="abc"><input type="search" name="search_value"></form>'
    assert template_from_form(form, "https://a.ro") == "https://a.ro/index.php5?module=Frontend&search_value={q+}"


@pytest.mark.parametrize("title, ok", [("Drona DJI Mini 4K Fly More Combo", True), ("Drona DJI Mini 2 Fly More Combo, 4K video", False), ("Dji mini 5 pro - drona 4k 60fps", False)])
def test_dji_mini_4k_is_a_model(title, ok):
    from matching import reject_reason
    assert (reject_reason(title, "dji mini 4k", False) is None) == ok


@pytest.mark.parametrize("title, query, ok", [
    ("Trotineta electrica Xiaomi 4", "trotinete electrice", True), ("Trotinete electrice Segway", "trotineta electrica", True), ("Pernă ortopedică memory", "perne ortopedice", True), ("Set 3 Prosoape de Baie Grey", "prosop", True),
    ("Prosop de baie 70x140", "prosoape", True), ("Set Cutite Tefal 5 Piese", "set cutite", True), ("Set 6 farfurii intinse", "farfurie", True), ("Uscator electric pentru prosoape 500W", "prosoape", False),
    ("Placute frana pentru trotinete electrice Xiaomi", "trotinete", False), ("Generator curent diesel cu bujii incandescente", "bujii", False), ("Husa Samsung Galaxy S24", "huse samsung galaxy s24", True),
    ("Fotoliu extensibil", "fotolii extensibile", True), ("Scaun birou", "mese", False), ("Oglindă rotundă LED", "oglinzi rotunde", True), ("Rochie neagra", "rochii negre", True)])
def test_one_and_many(title, query, ok):
    from matching import reject_reason
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title, query, ok", [
    ("Set de Globuri de Craciun 40 pcs Rosu si Alb", "globuri craciun", True), ("Set de cutite 5 piese", "cutite", True), ("Set de 6 pahare vin", "pahare vin", True), ("Set de prosoape", "prosoape", True),
    ("Set de valize", "valize", True), ("Set de 2 huse iPhone 15", "iphone 15", False), ("Sistem de alarma wireless GSM", "alarma casa", True), ("Lulea pipa bujie Stihl", "bujii", False),
    ("Bujie Honda BPR6", "bujii", True), ("Costum tip rochie TOMY Adorbs", "rochii", False), ("Mulaj Silicon Globuri Craciun, 6 decoruri", "globuri craciun", False), ("Rucsac trekking Thule 50L", "rucsac munte", True),
    ("Set de reparatie trotineta", "trotineta", False), ("Set de perii aspirator", "aspirator", False)])
def test_a_set_of_what_is_searched(title, query, ok):
    from matching import reject_reason
    assert (reject_reason(title, query, False) is None) == ok


def test_real_words_stay():
    from matching import correct_query
    for q in ("rucsac munte", "inhalator", "perne ortopedice", "cos rufe", "sina perdea", "olita copii"):
        assert correct_query(q, {}) == q


@pytest.mark.parametrize("title, query, ok", [
    ("Set sah si table 29x29cm", "table sah", True), ("Balansoar pentru bebelusi Kinderkraft MIMI", "balansoar bebe", True), ("Aparat de vidat Heinner", "vidator", True),
    ("Pungi de vidat Severin", "vidator", False), ("Piatra ascutire cutite, ceramica, 5000 - Zokura", "cutite ceramice", False), ("Set cutite ceramice 3 piese", "cutite ceramice", True), ("Deschizator borcane OXO", "borcane", False),
    ("Borcan sticla 250ml Bormioli", "borcane", True), ("Joc PS5 Chess", "ps5", False), ("Carlige perdea", "perdele", False)])
def test_games_knives_jars(title, query, ok):
    from matching import reject_reason
    assert (reject_reason(title, query, False) is None) == ok


@pytest.mark.parametrize("title, query, ok", [
    ("Bocanci de Protectie SB 40 INGCO", "bocanci", True), ("Cremă de protecție solară pentru copii", "crema solara", True), ("Casca protectie Smart4u trotineta/bicicleta", "casca bicicleta", True), ("Pahar sticla 300 ml", "pahare", True),
    ("Compresor auto acumulator 4000mAh", "compresor auto", True), ("iPhone 15 sticla protectie", "iphone 15", False), ("Laptop stand aluminiu", "laptop", False), ("Suport laptop", "laptop", False), ("Folie protectie telefon", "telefon", False)])
def test_a_name_that_starts_with_the_thing(title, query, ok):
    from matching import reject_reason
    assert (reject_reason(title, query, False) is None) == ok
