"""What a search is about, so that a shop that sells only tools is not asked for a phone.

A store without a list of topics sells everything and is always asked. A search with no known word ("zelda tears of the kingdom")
is sent to every store: better one request too many than an offer missed."""
import re
from functools import lru_cache

from matching import norm

# topic -> (name shown in the admin, words; a word ending in * matches its beginning)
TOPICS = {
    "phones": ("Phones and tablets", "telefon* smartphone* iphone ipad tableta tablete galaxy pixel redmi poco oneplus motorola honor nokia realme"),
    "phone-parts": ("Phone cases, foils and parts", "husa huse folie folii carcasa bumper magsafe silicon incarcator* cablu cabluri display powerbank baterie acumulator suport"),
    "computers": ("Computers and components", "laptop* notebook* macbook imac pc calculator* desktop monitor* procesor* ryzen intel core rtx gtx radeon geforce rx ssd hdd "
                  "nvme ram ddr4 ddr5 placa sursa carcasa cooler tastatura tastaturi mouse router* switch nas server* thinkpad latitude elitebook "
                  "probook imprimanta imprimante multifunctional* toner cartus* webcam usb stick scanner docking ups proiector videoproiector chromebook"),
    "tv-audio": ("TV and audio", "televizor* tv oled qled soundbar boxa boxe casti casca headphones earbuds airpods amplificator receiver pickup microfon* subwoofer "
                 "homecinema hifi buds"),
    "photo": ("Photo and video", "canon nikon obiectiv* mirrorless dslr aparat* foto trepied gopro drona drone dji blit fujifilm sigma tamron insta360 gimbal camera camere"),
    "games": ("Games and consoles", "joc jocuri game games ps5 ps4 ps3 playstation xbox nintendo switch controller gamepad console consola consolă volan gta fifa mario zelda pokemon"),
    "appliances": ("Home appliances", "frigider* combina congelator lada masina* uscator* cuptor* plita hota aragaz aspirator* robot* espressor* cafetiera fierbator "
                   "prajitor mixer blender* storcator airfryer friteuza multicooker microunde toaster fier statie climatizor* aer ventilator* purificator* "
                   "dezumidificator* umidificator* aeroterma radiator* boiler* centrala masini epilator* aparat"),
    "kitchen": ("Kitchenware", "tigaie tigai oala oale cratita cratite tava tavi cutit cutite set tacamuri farfurii farfurie pahar pahare cana cani tirbuson razatoare "
                "wok ceainic termos storcator rasnita forma forme caserola caserole tocator tel spatula cupcake bucatarie espressor cafetiera vase"),
    "tools": ("Tools and garden", "bormasina* gaurit insurubat autofiletanta autofiletante surubelnita surubelnite polizor* flex slefuit slefuitor circular* fierastrau "
              "drujba* rotopercutor* ciocan* cheie chei trusa truse clesti cleste scule scula compresor* generator* sudura invertor aparat pompa motocoasa* masina "
              "tuns iarba gazon motosapa* burghiu burghie disc discuri bit biti menghina scara scari nivela laser multimetru letcon pistol freza rindea banc "
              "motopompa hidrofor atomizor motofierastrau trimmer foarfeca cric capra makita dewalt milwaukee einhell ingco"),
    "modules": ("Electronic modules and parts", "arduino raspberry esp32 esp8266 senzor* modul module releu relee servo servomotor* stepper breadboard rezistor* rezistenta "
                "condensator* tranzistor* led leduri driver placa shield sonda conector* kit letcon statie lipit multimetru osciloscop filament imprimanta 3d acumulator* 18650 "
                "potentiometru motor adaptor alimentator convertor microcontroler*"),
    "books": ("Books", "carte carti roman volum manual* dictionar atlas enciclopedie poezii benzi manga"),
    "toys": ("Toys and board games", "lego jucarie jucarii papusa papusi puzzle barbie masinuta masinute joc jocuri plus figurina figurine tren playmobil hot wheels "
             "trotineta tricicleta nerf plastilina boardgame"),
    "baby": ("Baby and child", "biberon* scutece carucior* patut suzeta suzete bebe scaun premergator marsupiu sterilizator lapte balansoar"),
    "beauty": ("Beauty and care", "parfum* crema creme ser sampon ruj machiaj fond mascara eau toaleta deodorant gel balsam masca lotiune apa"),
    "health": ("Pharmacy", "vitamina vitamine supliment* tensiometru termometru magneziu omega probiotic* sirop capsule comprimate colagen glucometru nebulizator aerosoli"),
    "pets": ("Pets", "caini caine pisica pisici hrana litiera nisip zgarda ham lesa royal canin acvariu cusca purici"),
    "sport": ("Sport", "bicicleta biciclete trotineta gantera gantere banda alergare fitness cort rucsac sac dormit minge schi casca patine adidasi pantofi bocanci tricou"),
    "home": ("Furniture and home", "scaun scaune masa mese canapea* coltar pat paturi saltea saltele dulap dulapuri comoda covor covoare perna perne pilota pilote lenjerie "
             "perdea perdele draperie draperii lampa lampi lustra lustre veioza bec becuri oglinda raft birou noptiera"),
    "car": ("Car", "anvelopa anvelope auto jante ulei antigel stergatoare baterie acumulator redresor dashcam huse covorase portbagaj navigatie bec becuri filtru casetofon"),
}


@lru_cache(1)
def _patterns() -> dict:
    out = {}
    for key, (_, words) in TOPICS.items():
        parts = [re.escape(norm(w.rstrip("*"))) + (r"\w*" if w.endswith("*") else "") for w in words.split()]
        out[key] = re.compile(r"(?<!\w)(?:" + "|".join(p for p in parts if p) + r")(?!\w)")
    return out


@lru_cache(2048)
def about(query: str) -> frozenset:
    """The topics of a search; empty when no word is known."""
    text = norm(query)
    return frozenset(k for k, rx in _patterns().items() if rx.search(text))


def parse(value: str | None) -> list[str]:
    return [k for k in re.split(r"[,\s]+", value or "") if k in TOPICS]


def sells(store: dict, query: str) -> bool:
    """Is it worth asking this store? Yes, unless it sells only certain things and the search is surely about something else."""
    only = parse(store.get("sells"))
    if not only:
        return True
    found = about(query)
    return not found or bool(found & set(only))


def split(stores: list[dict], query: str) -> tuple[list[dict], list[dict]]:
    """(stores to ask, stores left out). When nothing would remain, all are asked."""
    ask = [s for s in stores if sells(s, query)]
    if not ask:
        return stores, []
    return ask, [s for s in stores if s not in ask]
