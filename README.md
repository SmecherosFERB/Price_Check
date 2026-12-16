# PRICE CHECKER (PretRadar)

Caută un produs și compară ofertele din magazinele online din România, în timp real.

## Pornire în Dockge

Lipește `docker-compose.yml` ca stack nou și apasă **Deploy**. Imaginea se construiește direct din acest repo.

- Căutare: `http://IP-SERVER:8180`
- Admin: `http://IP-SERVER:8180/admin` — fără utilizator și parolă (aplicația e pe serverul tău privat)

Datele (magazine, setări, istoric de prețuri) stau în volumul `pretradar-data`, deci rămân la actualizări.
Pentru actualizare: în Dockge, **Update** pe stack.

## Ce face

- **Căutare live:** rezultatele apar pe măsură ce răspunde fiecare magazin.
- **Model exact:** „Buds 5 Pro” nu arată Buds 3 Pro, „iPhone 15” nu arată iPhone 15 Pro, „EOS R50” nu arată R50 V.
- **Înțelege titlurile:** 55" = 55 inch = 139 cm, „8/256GB”, „2nd generation” = „Gen 2” = „2”, tv = televizor, laptop = notebook, PS5 = PlayStation 5 (jocurile și husele nu apar când cauți consola/telefonul).
- **Corectează greșelile:** „samsng galaxi s24” se caută ca „samsung galaxy s24” (cu link pentru textul exact).
- **Găsește și titlurile incomplete:** „iPhone 16 128GB” pentru „apple iphone 16”, „Galaxy S24” pentru
  „telefon samsung galaxy s24” (marca și cuvintele ca telefon/căști/laptop pot lipsi când modelul se potrivește).
- **Fără dubluri de culoare:** aceeași ofertă în 5 culori la același preț apare o dată, cu „+4 culori”.
- **Reîncercare scurtă:** dacă un magazin nu găsește „samsung galaxy s24 256gb negru”, mai caută „samsung galaxy s24”,
  apoi „galaxy s24” (maxim două cereri în plus; rezultatele rămân filtrate exact).
- **Explică ce ascunde:** „e iphone 15 pro, nu iphone 15”, „lipsește 128gb”, „accesoriu”; buton „Caută mai larg” când nu e nimic.
- **Accesorii ascunse:** „Cage pentru Canon EOS R50” sau „Husă pentru…” nu apar (opțional se pot include).
- **Resigilate / second-hand** ascunse implicit; **fără stoc** la final sau ascunse.
- **⚠ VERIFICĂ** pe prețurile suspect de mici față de restul ofertelor.
- **Limită per magazin**, fără duplicate; lista cu tot ce s-a ascuns și de ce.
- **Autocompletare** din produsele văzute, căutările populare și ShopMania; „Poate te referi la…” când nu există modelul.
- **Produse urmărite (☆):** verificare automată la câteva ore și notificare pe telefon (ntfy) sau Discord când prețul
  atinge ținta, scade cu cel puțin X% sau produsul e din nou disponibil. URL-ul de notificare se pune în Admin → Setări.
- **Istoric de preț** pe 30 de zile pentru fiecare ofertă, cu insigne „minim 30 zile” și „↓ X%” față de maximul lunii.

## Admin

- **Magazine:** activare/oprire, editare, test, ieșire din pauză.
- **Adaugă magazine din linkuri:** lipești linkul unui magazin (sau al unei pagini cu rezultate). Aplicația recunoaște
  platforma (Shopify, WooCommerce, Magento, VTEX, PrestaShop, OpenCart, MerchantPro sau generic), face un test și îl salvează.
- **Setări globale:** timeout-uri, cache, cereri simultane, pauze, praguri, cuvinte blocate. Valorile sunt verificate
  și ținute în limite sigure (un timeout 0 sau o greșeală de tastare nu strică aplicația).
- **Prezentare:** cele mai căutate, căutări recente, **căutări fără rezultate** (unde lipsește un magazin) și jurnalul
  de blocări/pauze.
- **Versiune:** jos în meniul admin (și în `/api/health`) apare amprenta codului; după Update în Dockge trebuie să se schimbe.
- **Backup:** export/import JSON cu setări, magazine și produse urmărite (fișier cu data în nume); la import, magazinele
  cu linkuri invalide sunt sărite și raportate.

## Protecții, ca magazinele să nu ne limiteze

- maxim 2 cereri simultane per magazin și o pauză minimă între cereri;
- reîncercare doar la erori temporare (5xx), niciodată după un timeout sau o blocare;
- la 403/429 magazinul intră pe pauză (respectăm `Retry-After`), în loc să insistăm;
- cache pentru rezultate, iar dacă un magazin nu răspunde se folosesc ultimele rezultate bune;
- căutările identice simultane împart aceeași cerere; limită de căutări pe minut per IP.

Unele magazine mari (eMAG, Flanco, PC Garage etc.) au protecție anti-bot. De pe un server de acasă din România
merg de obicei; dacă un magazin te blochează, apare „blocat” / „pauză” și aplicația merge mai departe cu celelalte.

## Securitate

- adminul e deschis implicit. Dacă expui aplicația pe internet, pune în compose `ADMIN_AUTH: "on"` și
  `ADMIN_PASSWORD: "..."`: atunci se cere parola (hash PBKDF2), iar după 10 parole greșite de la același IP
  în 10 minute login-ul e blocat temporar;
- antete `nosniff`, `SAMEORIGIN`, `no-referrer`; răspunsurile admin nu se salvează în cache;
- `X-Forwarded-For` e crezut doar de la proxy-uri din rețele private (Nginx Proxy Manager, Traefik etc.).
  Dacă proxy-ul tău e în altă parte, setează `FORWARDED_ALLOW_IPS` în compose.

## Dezvoltare

```bash
pip install fastapi uvicorn httpx beautifulsoup4 lxml pytest
cd app && DATA_DIR=./data uvicorn app:app --reload
pytest tests
```
