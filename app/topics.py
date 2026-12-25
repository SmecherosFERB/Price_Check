"""What a search is about, so that a shop that sells only tools is not asked for a phone.

A store without a list of topics sells everything and is always asked. A search with no known word ("zelda tears of the kingdom")
is sent to every store: better one request too many than an offer missed."""
import re
from functools import lru_cache

import plurals
from matching import BRANDS, NOUNS, OTHER_BRANDS, PRODUCT_LINES, has_digit, norm

# topic -> (name shown in the admin, words; a word ending in * matches its beginning)
TOPICS = {
    "phones": ("Phones and tablets", "telefon* smartphone* iphone ipad tableta tablete galaxy pixel redmi poco oneplus motorola honor nokia realme"),
    "phone-parts": ("Phone cases, foils and parts", "husa huse folie folii carcasa bumper magsafe silicon incarcator* cablu cabluri display powerbank baterie acumulator suport"),
    "computers": ("Computers and components", "laptop* notebook* macbook imac pc calculator* desktop monitor* procesor* ryzen intel core rtx gtx radeon geforce rx ssd hdd "
                  "nvme ram ddr4 ddr5 placa sursa carcasa cooler tastatura tastaturi mouse router* switch nas server* thinkpad latitude elitebook "
                  "probook imprimanta imprimante multifunctional* toner cartus* webcam usb stick scanner docking ups proiector videoproiector chromebook"
                  " monitoare imprimante proiectoare"),
    "tv-audio": ("TV and audio", "televizor* tv oled qled soundbar boxa boxe casti casca headphones earbuds airpods amplificator receiver pickup microfon* subwoofer "
                 "homecinema hifi buds"
                  " televizoare proiectoare microfoane boxe"),
    "photo": ("Photo and video", "canon nikon obiectiv* mirrorless dslr aparat* foto trepied gopro drona drone dji blit fujifilm sigma tamron insta360 gimbal camera camere"
                  " binoclu telescop* luneta microscop*"
                  " softbox stabilizator trepiede"),
    "games": ("Games and consoles", "joc jocuri game games ps5 ps4 ps3 playstation xbox nintendo switch controller gamepad console consola consolă volan gta fifa mario zelda pokemon"),
    "appliances": ("Home appliances", "frigider* combina congelator lada masina* uscator* cuptor* plita hota aragaz aspirator* robot* espressor* cafetiera fierbator "
                   "prajitor mixer blender* storcator airfryer friteuza multicooker microunde toaster fier statie climatizor* aer ventilator* purificator* "
                   "dezumidificator* umidificator* aeroterma radiator* boiler* centrala masini epilator* aparat"
                  " calorifer* aragazuri aspiratoare compresoare congelatoare cuptoare hote plite epilatoare termostat semineu soba sandwich gofre"
                  " vafe deshidrator feliator vidat"),
    "kitchen": ("Kitchenware", "tigaie tigai oala oale cratita cratite tava tavi cutit cutite set tacamuri farfurii farfurie pahar pahare cana cani tirbuson razatoare "
                "wok ceainic termos storcator rasnita forma forme caserola caserole tocator tel spatula cupcake bucatarie espressor cafetiera vase"
                  " bol castron platou polonic lingura furculita satar tocat feliator borcane ibric cesti galeata pasteurizator teasc cazan gratar*"
                  " ceaun vaza vaze strecuratoare"),
    "tools": ("Tools and garden", "bormasina* gaurit insurubat autofiletanta autofiletante surubelnita surubelnite polizor* flex slefuit slefuitor circular* fierastrau "
              "drujba* rotopercutor* ciocan* cheie chei trusa truse clesti cleste scule scula compresor* generator* sudura invertor aparat pompa motocoasa* masina "
              "tuns iarba gazon motosapa* burghiu burghie disc discuri bit biti menghina scara scari nivela laser multimetru letcon pistol freza rindea banc "
              "motopompa hidrofor atomizor motofierastrau trimmer foarfeca cric capra makita dewalt milwaukee einhell ingco"
                  " topor lopata grebla greble sapa furca roaba schela bomfaier patent tubulare ruleta scripete palan vinci transpalet chinga chingi"
                  " funie franghie prelata polizoare bormasini compresoare ciocane pompe motocoase foarfeci electrozi aspersor furtun stropitoare"
                  " motocultor suflanta despicator secator tocator generatoare drujbe adeziv vopsea silicon spuma lac laser tractor yala broasca lacat"
                  " seif solar solara sera ghiveci ghivece jardiniera"),
    "modules": ("Electronic modules and parts", "arduino raspberry esp32 esp8266 senzor* modul module releu relee servo servomotor* stepper breadboard rezistor* rezistenta "
                "condensator* tranzistor* led leduri driver placa shield sonda conector* kit letcon statie lipit multimetru osciloscop filament imprimanta 3d acumulator* 18650 "
                "potentiometru motor adaptor alimentator convertor microcontroler*"),
    "books": ("Books", "carte carti roman volum manual* dictionar atlas enciclopedie poezii benzi manga"),
    "toys": ("Toys and board games", "lego jucarie jucarii papusa papusi puzzle barbie masinuta masinute joc jocuri plus figurina figurine tren playmobil hot wheels "
             "trotineta tricicleta nerf plastilina boardgame"
                  " trenulet elicopter excavator tractor cuburi tobogan* leagan* trambulin* piscina piscine triciclete trotinete remi rummy domino sah"
                  " darts biliard plastilina rechizite ghiozdan* penar penare acuarele carioci creioane brad globuri artificii"),
    "baby": ("Baby and child", "biberon* scutece carucior* patut suzeta suzete bebe scaun premergator marsupiu sterilizator lapte balansoar"
                  " biberoane betisoare landou scoica leagan* olita cadita carucioare patuturi scaunel masuta lapte sterilizator"),
    "beauty": ("Beauty and care", "parfum* crema creme ser sampon ruj machiaj fond mascara eau toaleta deodorant gel balsam masca lotiune apa"
                  " rimel fard pudra oja sapun sampoane parfumuri tus dermatograf unghii pila deodorant epilatoare"),
    "health": ("Pharmacy", "vitamina vitamine supliment* tensiometru termometru magneziu omega probiotic* sirop capsule comprimate colagen glucometru nebulizator aerosoli"
                  " pulsoximetru orteza carje tensiometre termometre auditiv nazal miere protectie"),
    "pets": ("Pets", "caini caine pisica pisici hrana litiera nisip zgarda ham lesa royal canin acvariu cusca purici"
                  " colivie volier incubator closca recompense ansamblu botnita castron seminte"),
    "sport": ("Sport", "bicicleta biciclete trotineta gantera gantere banda alergare fitness cort rucsac sac dormit minge schi casca patine adidasi pantofi bocanci tricou"
                  " tenis ping badminton baschet handbal volei hochei patinaj schi snowboard sanie sanii clapari role trambulin* biliard darts undita"
                  " mulineta lanseta naluci barca pluta caiac salvare rucsacuri corturi hamac busola lanterna frontala ghete tenisi biciclete"
                  " trotinete tricouri jacheta geaca echipament arc tir airsoft"),
    "bikes": ("Bicycles", "bicicleta biciclete mtb ebike pedala pedale ghidon kilometraj schimbator pinion cursiera gravel ciclism ciclist mountainbike"),
    "fishing": ("Fishing", "undita undite lanseta lansete mulineta mulinete naluca naluci pescuit pescar pescaresc boilies pelete momeala nada nadire crap carp feeder somn stiuca salau "
                "avertizor avertizoare minciog juvelnic pluta plute vobler voblere twister rod waders sonar"),
    "watches": ("Watches", "ceas ceasuri cronograf"),
    "home": ("Furniture and home", "scaun scaune masa mese canapea* coltar pat paturi saltea saltele dulap dulapuri comoda covor covoare perna perne pilota pilote lenjerie "
             "perdea perdele draperie draperii lampa lampi lustra lustre veioza bec becuri oglinda raft birou noptiera"
                  " canapele fotoliu fotolii birouri etajera etajere rafturi noptiere cuier taburet dulapuri scaune jaluzele rulouri mocheta oglinzi"
                  " lustre lampi aplica aplice plafoniera candelabru veioze sfesnic tablou tablouri cearsaf plapuma paturica cuvertura prosop prosoape"
                  " sezlong pavilion foisor hamac chiuveta robinet cada cabina dus gresie faianta parchet umbrela mop matura galeata uscator"),
    "furniture": ("Furniture and beds", "scaun scaune masa mese masuta masute canapea* canapele coltar fotoliu fotolii pat paturi saltea saltele topper somiera dulap dulapuri comoda comode sifonier "
                  "dressing vitrina biblioteca raft rafturi etajera birou birouri noptiera noptiere cuier pantofar taburet bancheta mobilier mobila dormitor living hol oglinda "
                  "pilota pilote perna perne lenjerie cearsaf"),
    "fashion": ("Clothes, shoes and jewellery", "rochie rochii bluza bluze camasa camasi tricou tricouri pulover hanorac jacheta jachete geaca geci palton* pardesiu blugi pantaloni "
                "fusta fuste sosete ciorapi chiloti sutien pijama halat* costum cravata papion curea curele portofel* geanta genti poseta posete borseta pantofi "
                "sandale cizme botine ghete bocanci papuci slapi balerini mocasini espadrile adidasi tenisi sneakers sapca sepci palarie caciula caciuli fular* "
                "esarfa manusi ceas ceasuri inel inele cercei colier* bratara bratari pandantiv* bijuterii"),
    "supplements": ("Sports nutrition", "proteina proteine protein whey izolat creatina creatine bcaa eaa gainer preworkout aminoacizi carnitina glutamina shaker citrulina arginina caseina"),
    "jewelry": ("Jewellery", "inel inele cercei colier coliere bratara bratari lantisor pandantiv* verigheta verighete bijuterie bijuterii talisman* brosa"),
    "curtains": ("Curtains and blinds", "perdea perdele draperie draperii jaluzele voal rulouri galerie"),
    "moto": ("Motorcycle gear", "moto motocicleta motociclete motocicleta motociclist atv scuter scutere cross enduro motocross viziera combinezon cagula"),
    "tyres": ("Tyres and wheels", "anvelopa anvelope cauciuc cauciucuri janta jante"),
    "food": ("Food and drinks", "cafea ceai miere ciocolata vin whisky vodka gin rom bere lichior coniac tequila suc sirop alune nuci iaurt inghetata paine bomboane biscuiti"),
    "drinks": ("Wine and spirits", "vin vinuri whisky whiskey vodka gin rom rum bere lichior coniac brandy tequila prosecco sampanie spumant palinca tuica aperitiv vermut bourbon"),
    "shoes": ("Shoes", "pantofi sandale cizme botine ghete bocanci papuci slapi balerini mocasini espadrile adidasi tenisi sneakers incaltaminte stiletto saboti"),
    "lighting": ("Lighting", "lustra lustre bec becuri led plafoniera plafoniere aplica aplice veioza veioze spot spoturi lampadar candelabru proiector lampa lampi iluminat"),
    "car": ("Car", "anvelopa anvelope auto jante ulei antigel stergatoare baterie acumulator redresor dashcam huse covorase portbagaj navigatie bec becuri filtru casetofon"
                  " carlig remorca bujii placute stopuri faruri incarcator redresoare lanturi prelata bare cutie"),
}

# makers and lines of products that say by themselves what is searched ("roborock s8"); the ones that make everything are left out
MAKERS = {
    "phones": "oppo vivo tecno infinix doogee ulefone blackview oukitel umidigi cubot fairphone garmin amazfit fitbit suunto coros polar smartwatch watch smartband",
    "phone-parts": "spigen ringke nillkin techsuit easyglass baseus",
    "computers": "asus acer msi gigabyte asrock zotac palit gainward inno3d kingston crucial corsair seagate synology qnap mikrotik ubiquiti archer deco benq aoc viewsonic "
                 "brother epson rog legion ideapad vivobook zenbook victus omen predator alienware inspiron optiplex razer logitech keychron steelseries hyperx "
                 "kindle kobo pocketbook ebook ereader odyssey ultragear noctua arctic deepcool threadripper xeon epyc quadro",
    "tv-audio": "jbl bose marshall sennheiser beats soundcore sonos denon yamaha edifier bravia audeze jabra shure focal klipsch onkyo wh-1000xm5 wh-1000xm4 wh-1000xm6 xm5 xm4 xm6",
    "photo": "godox manfrotto peak nikkor lumix leica tamron viltrox osmo mavic hero",
    "games": "dualsense dualshock joycon steam quest gta minecraft",
    "appliances": "roborock dreame dyson karcher nespresso delonghi tefal rowenta krups beko arctic whirlpool gorenje electrolux indesit candy liebherr zanussi tineco "
                  "narwal ecovacs irobot roomba heinner airwrap braun remington babyliss oral-b oneblade philips thermomix kitchenaid smeg",
    "tools": "stihl husqvarna ryobi metabo hikoki parkside karcher bosch gardena stanley yato evotools ruris wiha knipex",
    "baby": "chicco lorelli chipolino avent pampers huggies aptamil cybex kinderkraft",
    "toys": "playmobil hasbro mattel clementoni ravensburger bruder",
    "pets": "whiskas pedigree purina acana orijen",
    "bikes": "shimano sram scott merida cannondale specialized",
    "fishing": "daiwa okuma rapala fishfinder deeper",
    "drinks": "jameson jack daniels chivas ballantines glenfiddich macallan absolut finlandia smirnoff bacardi havana hennessy martell metaxa jagermeister aperol campari martini "
              "beefeater hendricks bombay tanqueray purcari cotnari jidvei recas johnnie bushmills laphroaig ardbeg grey goose moet",
    "lighting": "osram ledvance eglo",
    "watches": "casio seiko tissot citizen orient fossil festina certina longines swatch diesel",
    "car": "castrol motul mobil varta michelin continental hankook nokian debica",
    "fashion": "adidas nike puma reebok converse vans skechers casio seiko tissot citizen",
    "supplements": "myprotein ostrovit quamtrax scitec gymbeam biotechusa",
    "jewelry": "pandora swarovski",
    "moto": "alpinestars shoei airoh agv arai nolan caberg dainese ls2 scorpion sena cardo",
    "tyres": "michelin continental hankook nokian debica bridgestone pirelli barum matador sava",
    "health": "solgar centrum supradyn magne omron accu-chek paracetamol nurofen",
    "beauty": "nivea loreal vichy cerave bioderma maybelline dior sauvage chanel versace armani lancome guerlain givenchy gucci prada burberry azzaro cacharel lattafa afnan armaf "
              "rasasi dolce calvin hugo boss paco rabanne valentino mugler montale creed clinique shiseido garnier neutrogena kerastase olaplex edp edt",
}
# shops with only such things are asked only for them; a search about nothing known goes to all the others
NARROW = {"bikes", "fishing", "watches", "beauty", "health", "pets", "drinks", "shoes", "lighting", "furniture", "fashion", "supplements", "jewelry", "curtains", "moto", "tyres"}


@lru_cache(1)
def _patterns() -> dict:
    out = {}
    for key, (_, words) in TOPICS.items():
        parts = [re.escape(norm(w.rstrip("*"))) + (r"\w*" if w.endswith("*") else "") for w in (words + " " + MAKERS.get(key, "")).split()]
        out[key] = re.compile(r"(?<!\w)(?:" + "|".join(p for p in parts if p) + r")(?!\w)")
    return out


@lru_cache(2048)
def about(query: str) -> frozenset:
    """The topics of a search; empty when no word is known."""
    text = norm(query)
    text = f"{text} | {plurals.one(text)}"
    return frozenset(k for k, rx in _patterns().items() if rx.search(text))


def parse(value: str | None) -> list[str]:
    return [k for k in re.split(r"[,\s]+", value or "") if k in TOPICS]


# what to search in a test, when nothing was typed: a perfume shop has no "samsung"
TRY = {"phone-parts": "husa samsung", "games": "ps5", "kitchen": "tigaie", "tools": "bosch", "modules": "arduino", "books": "roman", "toys": "lego", "baby": "carucior",
       "beauty": "parfum", "health": "vitamina c", "pets": "royal canin", "bikes": "bicicleta", "fishing": "lanseta", "watches": "casio", "sport": "minge",
       "home": "scaun", "furniture": "scaun", "fashion": "pantofi", "drinks": "whisky", "shoes": "ghete", "lighting": "lustra", "food": "cafea", "car": "ulei motor", "supplements": "bcaa", "jewelry": "cercei",
       "curtains": "perdea", "moto": "casca", "tyres": "anvelope"}


def words_of_site(texts: list[str], n: int = 2) -> tuple[str, ...]:
    """Words to test a new site with, by what its menu is mostly about ("Lansete", "Mulinete" -> "lanseta")."""
    menu = {norm(t) for t in texts if 2 < len(t) < 60}
    score = {k: sum(1 for t in menu if rx.search(t)) for k, rx in _patterns().items() if k in TRY}
    best = sorted((k for k in score if score[k] >= 3), key=lambda k: -score[k])
    return tuple(TRY[k] for k in best[:n])


def test_word(store: dict) -> str:
    only = parse(store.get("sells"))
    if not only or {"phones", "computers", "tv-audio", "appliances"} & set(only):
        return "samsung"
    return next((TRY[k] for k in only if k in TRY), "samsung")


def sells(store: dict, query: str) -> bool:
    """Is it worth asking this store? Yes, unless it sells only certain things and the search is surely about something else."""
    only = parse(store.get("sells"))
    if not only:
        return True
    found = about(query)
    if not found and set(only) <= NARROW:
        return False
    if not found and "books" in only and (NOUNS | BRANDS | PRODUCT_LINES) & set(norm(query).split()):
        return False  # "miere", "topor": things, not titles of books
    return not found or bool(found & set(only))


_BY_AUTHOR = re.compile(r"^(.+) - ((?:[A-ZȘȚĂÎÂ][\w.\u2019'-]*\s){1,3}[A-ZȘȚĂÎÂ][\w\u2019'-]+(?:, [A-ZȘȚĂÎÂ][^,]+)*)$")


def is_a_book(title: str, query: str) -> bool:
    """"Conni merge cu cortul - Liane Schneider" when a "cort" is searched: a title, a dash, a person."""
    if title.count(" - ") != 1 or not (m := _BY_AUTHOR.match(title)) or re.search(r"\d", m[1]) or "books" in (found := about(query)) or not found:
        return False
    asked, name, author = set(norm(query).split()), norm(m[1]).split(), norm(m[2]).split()
    known = NOUNS | BRANDS | OTHER_BRANDS | PRODUCT_LINES
    if name[:1] and name[0] not in {"in", "la", "un", "o", "cu", "pe", "din", "the", "a"} and any(w in asked for w in name[:2]):
        return False  # "Zdrobitor/storcator legume - Kitchen Craft"
    return bool(name) and not any(w in asked or any(w.startswith(a) for a in asked if len(a) > 3) for w in (*(name[:1] if name[0] not in {"in", "cu", "la"} else ()), *author)) \
        and not known & set(author) and not {name[0], *name[1:2]} & (BRANDS | OTHER_BRANDS) and not any(has_digit(w) for w in author)


# what a shop with only such things does not write in its titles: "Ion Creanga - Amintiri din copilarie" for "carte ion creanga"
SAID_BY_SHOP = {"books": {"carte", "cartea", "carti", "cartile"}, "drinks": {"bautura", "bauturi"}, "games": {"joc", "jocul", "jocuri"}}


def for_store(store: dict, query: str) -> str:
    """The search as this store understands it."""
    only = parse(store.get("sells"))
    drop = set().union(*(SAID_BY_SHOP.get(k, ()) for k in only)) if len(only) == 1 or only[:1] == ["games"] else set()
    words = query.split()
    rest = [w for w in words if norm(w) not in drop]
    return " ".join(rest) if drop and len(rest) < len(words) and about(query) & set(only) and any(len(norm(w)) > 3 for w in rest) else query


def split(stores: list[dict], query: str) -> tuple[list[dict], list[dict]]:
    """(stores to ask, stores left out). When nothing would remain, all are asked."""
    ask = [s for s in stores if sells(s, query)]
    if not ask:
        return stores, []
    return ask, [s for s in stores if s not in ask]
