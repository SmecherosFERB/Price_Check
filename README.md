# PRICE CHECKER (PretRadar)

Cauta un produs si arata cele mai ieftine oferte din magazinele din Romania (eMAG, CEL.ro).

## Pornire in Dockge

**Varianta 1 - totul intr-un fisier:** lipeste `docker-compose.yml` ca stack nou. Nu are nevoie de nimic altceva.

**Varianta 2 - din GitHub:** lipeste `docker-compose.github.yml` ca stack nou. Imaginea se construieste
direct din acest repo (`Dockerfile` + folderul `app/`). Repo-ul e privat, deci pune un token in link
sau fa repo-ul public.

Apoi deschide `http://IP-SERVER:8180`.

## API

- `GET /api/search?q=iphone 15&limit=10&accessories=false`
- `GET /api/health`

## Setari

| Variabila | Implicit | Ce face |
|---|---|---|
| `CACHE_TTL` | `600` | cate secunde tine minte o cautare |
| `STORE_TIMEOUT` | `15` | cate secunde asteapta dupa fiecare magazin |
