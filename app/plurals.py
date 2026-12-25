"""One and many: "trotinete electrice" is searched and sold as "Trotineta electrica" too."""
import re
import unicodedata
from functools import lru_cache

# the form the rules of matching.py are written for stands first
_PAIRS = """
prosop prosoape,pilota pilote,scaun scaune,masa mese,masuta masute,lampa lampi,bec becuri,lustra lustre,covor covoare,oglinda oglinzi,raft rafturi,dulap dulapuri,cutit cutite,oala oale,cratita cratite,
tigaie tigai,pahar pahare,cana cani,farfurie farfurii,jucarie jucarii,papusa papusi,carte carti,geanta genti,poseta posete,borseta borsete,portofel portofele,ceas ceasuri,tricou tricouri,rochie rochii,
camasa camasi,geaca geci,jacheta jachete,palton paltoane,pulover pulovere,hanorac hanorace,palarie palarii,sapca sepci,bluza bluze,fusta fuste,surubelnita surubelnite,burghiu burghie,cheie chei,lacat lacate,
undita undite,lanseta lansete,mulineta mulinete,naluca naluci,minge mingi,racheta rachete,gantera gantere,cort corturi,sac saci,lanterna lanterne,scutec scutece,biberon biberoane,suzeta suzete,creion creioane,
pix pixuri,stilou stilouri,caiet caiete,marker markere,carioca carioci,lumanare lumanari,ghiveci ghivece,vaza vaze,rama rame,tablou tablouri,ruj rujuri,sampon sampoane,sapun sapunuri,crema creme,capsule capsula,
monitor monitoare,tableta tablete,imprimanta imprimante,cartus cartuse,toner tonere,frigider frigidere,congelator congelatoare,aragaz aragazuri,cuptor cuptoare,hota hote,plita plite,chiuveta chiuvete,
masina masini,umbrela umbrele,valiza valize,troler trolere,ghiozdan ghiozdane,penar penare,trotineta trotinete,bicicleta biciclete,tricicleta triciclete,drona drone,termos termosuri,furtun furtunuri,lopata lopeti,
topor topoare,roaba roabe,scara scari,cearsaf cearsafuri,cearceaf cearceafuri,lenjerie lenjerii,husa huse,covoras covorase,brad brazi,glob globuri,ghirlanda ghirlande,agenda agende,calendar calendare,
calculator calculatoare,sticla sticle,bol boluri,castron castroane,tava tavi,lant lanturi,lantisor lantisoare,colier coliere,bratara bratari,verigheta verighete,caciula caciuli,fular fulare,esarfa esarfe,
curea curele,microfon microfoane,tastatura tastaturi,receptor receptoare,amplificator amplificatoare,ventilator ventilatoare,radiator radiatoare,convector convectoare,calorifer calorifere,umidificator umidificatoare,
purificator purificatoare,sezlong sezlonguri,hamac hamace,leagan leagane,tobogan tobogane,trambulina trambuline,taburet tabureti,fotoliu fotolii,canapea canapele,comoda comode,noptiera noptiere,etajera etajere,
cuier cuiere,birou birouri,saltea saltele,biblioteca biblioteci,vitrina vitrine,sertar sertare,draperie draperii,perdea perdele,inel inele,perna perne,boxa boxe,telecomanda telecomenzi,router routere,switch switchuri,
camera camere,obiectiv obiective,blit blituri,trepied trepiede,binoclu binocluri,telescop telescoape,microscop microscoape,consola console,joc=jocuri,controller controllere,volan volane,robot roboti,aspirator aspiratoare,
mixer mixere,blender blendere,storcator storcatoare,rasnita rasnite,espressor espressoare,cafetiera cafetiere,fierbator fierbatoare,prajitor prajitoare,cantar cantare,uscator uscatoare,trimmer trimmere,
periuta periute,epilator epilatoare,termometru termometre,tensiometru tensiometre,aparat aparate,bormasina bormasini,polizor polizoare,ciocan ciocane,cleste clesti,ferastrau ferastraie,fierastrau fierastraie,
drujba drujbe,motocoasa motocoase,compresor compresoare,pompa pompe,generator generatoare,rezervor rezervoare,boiler boilere,centrala centrale,robinet robinete,baterie baterii,acumulator acumulatori,
incarcator incarcatoare,cablu cabluri,adaptor adaptoare,priza prize,intrerupator intrerupatoare,prelungitor prelungitoare,senzor senzori,alarma alarme,seif seifuri,interfon interfoane,yala yale,
carucior carucioare,patut patuturi,premergator premergatoare,marsupiu marsupii,puzzle puzzleuri,masinuta masinute,trenulet trenulete,figurina figurine,costum costume,masca masti,anvelope anvelopa,
jante janta,bujie bujii,stergator stergatoare,far faruri,oglinda oglinzi,redresor redresoare,cric cricuri,parfum parfumuri,deodorant deodorante,balsam balsamuri,serum serumuri,lotiune lotiuni,unguent unguente,
cadou cadouri,decoratiune decoratiuni,instalatie instalatii,artificiu artificii,cusca custi,zgarda zgarzi,lesa lese,acvariu acvarii,litiera litiere,vin vinuri,bere beri,ciocolata ciocolate,bomboana bomboane,
cos cosuri,cutie cutii,galeata galeti,mop mopuri,perie perii,bureti burete,servetele servetel,seminta seminte,planta plante,copac copaci,gratar gratare,umeras umerase,suport suporturi,stick stickuri,
telefon telefoane,laptop laptopuri,televizor televizoare,ebook ebookuri,procesor procesoare,sursa surse,carcasa carcase,hard harduri,ssd ssduri,memorie memorii,modul module,ghitara ghitare,chitara chitare,pian piane,
orga orgi,vioara viori,toba tobe,sanie sanii,schi schiuri,patine patina,
pantofi pantof,cizme cizma,ghete gheata,bocanci bocanc,papuci papuc,sandale sandala,manusi manusa,ochelari ochelar,sosete soseta,cercei cercel,copii copil,caini caine,pisica pisici,
borcan borcane,capac capace,filtru filtre,motor motoare,difuzor difuzoare,maner manere,statie statii,panou panouri,recipient recipiente,organizator organizatoare,conector conectori,mufa mufe,
clema cleme,stativ stative,foarfeca foarfece,arzator arzatoare,laveta lavete,eticheta etichete,comutator comutatoare,ornament ornamente,surub suruburi,server servere,magnet magneti,carlig carlige,tort torturi,
bila bile,ventuza ventuze,lingura linguri,lingurita lingurite,furculita furculite,spot spoturi,siret sireturi,caseta casete,paleta palete,lentila lentile,haltera haltere,caserola caserole,rulment rulmenti,
racord racorduri,antena antene,motocicleta motociclete,punga pungi,plic plicuri,stalp stalpi,garnitura garnituri,folie folii,placuta placute,duza duze,fermoar fermoare,cadru cadre,disc discuri,lama lame,
brosa brose,pandantiv pandantive,trusa truse,menghina menghine,nivela nivele,pistol pistoale,masca masti,ciorap ciorapi,maiou maiouri,halat halate,costum costume,vesta veste,pijama pijamale,combinezon combinezoane,
balansoar balansoare,tarc tarcuri,olita olite,salteluta saltelute,paturica paturici,cearceaf cearceafuri,fata fete,umbreluta umbrelute,elicopter elicoptere,tren trenuri,tractor tractoare,papetarie papetarii,
rigla rigle,compas compasuri,ascutitoare ascutitori,radiera radiere,dosar dosare,biblioraft bibliorafturi,capsator capsatoare,perforator perforatoare,coarda corzi,plansa planse,abonament abonamente,
detector detectoare,transpalet transpaleti,scula scule,unealta unelte,daltile dalta,rindea rindele,ruleta rulete,echer echere,joc=jocuri,tabla=table,rola=role,bara=bare,pahar pahare,ceainic ceainice,
pompita pompite,umbrar umbrare,pavilion pavilioane,semineu seminee,soba sobe,aeroterma aeroterme,dezumidificator dezumidificatoare,fier=fiare,friteuza friteuze,tocator tocatoare,cos cosuri,suport suporturi,
tacamuri tacam,pedale pedala,cauciucuri cauciuc,pietre piatra
"""
# electric, electrica, electrice, electrici
_STEMS = """electric portabil profesional pliabil extensibil digital automat inteligent impermeabil termic solar gonflabil ortopedic ergonomic magnetic mecanic manual hidraulic pneumatic ceramic metalic universal original
rotativ telescopic reglabil reincarcabil rezistent decorativ educativ interactiv muzical luminos sportiv elegant casual clasic modern medical natural organic termoizolant antiaderent electronic optic acustic
compatibil multicolor extern intern argintat auriu argintiu galben vertical activ alb albastru multifunctional detasabil flexibil colorat abraziv ajustabil lavabil elastic parfumat industrial special incorporat
semiautomat incorporabil suspendat dublu simplu rotund patrat mic negru alb rosu verde transparent""".split()
_ODD = {"auriu": "auriu aurie aurii", "argintiu": "argintiu argintie argintii", "galben": "galben galbena galbene galbeni", "albastru": "albastru albastra albastre albastri", "mic": "mic mica mici", "negru": "negru neagra negre negri", "alb": "alb alba albe albi", "rosu": "rosu rosie rosii", "verde": "verde verzi", "dublu": "dublu dubla duble dubli", "simplu": "simplu simpla simple simpli",
        "luminos": "luminos luminoasa luminoase luminosi"}
MANY = {}  # {"trotinete": "trotineta"}: the other form, and the one the rules know
GROUPS = []
for _p in _PAIRS.replace("\n", "").split(","):
    _one, _other = _p.replace("=", " ").split()
    GROUPS.append({_one, _other})
    if "=" not in _p:  # with "=" both stay as they were typed
        MANY[_other] = _one
_ONES, _WORD = set(MANY.values()), re.compile(r"[^\W\d_]{3,}")
for _s in _STEMS:
    _forms = _ODD.get(_s) or f"{_s} {_s}a {_s}e {_s}i"
    GROUPS.append(set(_forms.split()))


def _plain(w: str) -> str:
    return unicodedata.normalize("NFKD", w).encode("ascii", "ignore").decode().lower()


def as_searched(title: str, query: str) -> str:
    """"Set 3 prosoape de baie" -> "Set 3 prosop de baie" for "prosop": only the words of the (already changed) search."""
    names = {_plain(w) for w in query.split()} & _ONES
    return _WORD.sub(lambda m: one if (one := MANY.get(_plain(m[0]))) in names else m[0], title) if names else title


@lru_cache(4096)
def one(text: str) -> str:
    """"trotinete electrice" -> "trotineta electrice": the names in the form the rules know, the rest as it was typed."""
    return " ".join(MANY.get(_plain(w), w) for w in text.split())
