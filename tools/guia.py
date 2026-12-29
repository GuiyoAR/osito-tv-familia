#!/usr/bin/env python3
"""Arma guia.json para TV Familia (antes Osito TV Familia): baja guías XMLTV públicas, las cruza con canales.json
y guarda lo que pasa desde hace 3 horas hasta dentro de 27, en un archivo chico.

    python3 tools/guia.py canales.json guia.json [fuente ...]

Sin fuentes usa las de FUENTES. Solo biblioteca estándar. Si una fuente falla, sigue con las otras.
"""
import gzip, io, json, re, sys, time, unicodedata, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime

FUENTES = [
    "https://dearbulut.github.io/iptv/epg/guide.xml.gz",
    "https://i.mjh.nz/PlutoTV/all.xml.gz",
    "https://www.free-epg.de/api/epg/cl.xml.gz",
]
# De estas fuentes se usan solo los canales controlados a mano, con su id allá y el nuestro. El resto no es confiable.
SOLO = {"https://www.free-epg.de/api/epg/cl.xml.gz": {"TelefeInternacional.cl": "TelefeInternacional.ar"}}
ANTES, DESPUES = 3 * 3600, 27 * 3600
SINOPSIS = 240
UA = "OsitoTV-guia/1.0 (+https://github.com/GuiyoAR/osito-tv-familia)"


def plano(t):
    t = re.sub(r"[\(\[].*?[\)\]]", "", t or "")
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\b(hd|sd|fhd|uhd|4k|tv)\b", "", t)
    return re.sub(r"[^a-z0-9]", "", t)


def formas(nombre):
    p = plano(nombre)
    r = {p}
    if p.startswith("pluto"):
        r.add(p[5:])
    return {x for x in r if len(x) >= 3}


def hora(t):
    fecha, _, huso = (t or "").strip().partition(" ")
    return int(datetime.strptime(fecha[:14] + (huso or "+0000"), "%Y%m%d%H%M%S%z").timestamp())


def abrir(fuente):
    if fuente.startswith("http"):
        pedido = urllib.request.Request(fuente, headers={"User-Agent": UA})
        datos = urllib.request.urlopen(pedido, timeout=120).read()
    else:
        datos = open(fuente, "rb").read()
    if datos[:2] == b"\x1f\x8b":
        datos = gzip.decompress(datos)
    return io.BytesIO(datos)


HEX = re.compile(r"[0-9a-f]{24}")
# Canales cuya señal no coincide con ninguna guía publicada: mejor sin guía que con una equivocada.
SIN_GUIA = {"NeoxTV.ar", "Canal7TV.ar", "NorteTV.ar", "VIVETV.ar",
            # Deportes con versiones por país: el nombre coincide, pero no la programación.
            "RedBullTV.at", "FIFAPlus.uk", "ITVDeportes.mx", "beINSPORTSXTRAenEspanol.us", "TurfMovil.cl", "MonterricoTV.pe",
            "NauticalChannel.it", "HorseTV.it", "Unbeaten.us", "BilliardsPlus.tv"}
# Canales que se emparejan solo por SOLO: en las otras fuentes hay uno parecido con otra programación.
A_MANO = {cid for m in SOLO.values() for cid in m.values()}


def leer(fuente, canales, desde, hasta, guia, calidad):
    """Empareja cada canal de la guía con uno nuestro: 3 = código de Pluto, 2 = mismo id, 1 = nombre único."""
    porid = {c["id"]: c["id"] for c in canales}
    porhex = {}
    for c in canales:
        for s in c.get("s", []):
            m = re.search(r"plu-([0-9a-f]{24})", s["u"])
            if m:
                porhex[m.group(1)] = c["id"]
    pluto = set(porhex.values())
    nuestros = {}
    for c in canales:
        for f in formas(c["n"]):
            nuestros.setdefault(f, set()).add(c["id"])
    entradas, destino, listo, n = [], {}, False, 0
    solo = SOLO.get(fuente)

    def resolver():
        if solo is not None:
            destino.update({xid: (solo[xid], 3) for xid, _, _ in entradas if solo.get(xid) in porid})
            return
        vistos = {}
        for xid, nombres, hexes in entradas:
            for f in {f for d in nombres for f in formas(d)}:
                vistos.setdefault(f, set()).add(xid)
        for xid, nombres, hexes in entradas:
            cid, q = None, 0
            for h in hexes:
                if h in porhex:
                    cid, q = porhex[h], 3
                    break
            if not cid and xid.split("@")[0] in porid:
                cid, q = porid[xid.split("@")[0]], 2
            if not cid:
                for f in {f for d in nombres for f in formas(d)}:
                    ids = nuestros.get(f, set())
                    # el nombre tiene que ser único de los dos lados, y Pluto solo se acepta por código
                    if len(ids) == 1 and len(vistos[f]) == 1 and next(iter(ids)) not in pluto:
                        cid, q = next(iter(ids)), 1
                        break
            if cid and cid not in SIN_GUIA and cid not in A_MANO:
                destino[xid] = (cid, q)

    lector = ET.iterparse(abrir(fuente), events=("start", "end"))
    _, raiz = next(lector)
    for ev, el in lector:
        if ev != "end":
            continue
        if el.tag == "channel":
            xid = el.get("id", "")
            nombres = [d.text or "" for d in el.findall("display-name")]
            textos = xid.lower() + " " + " ".join((i.get("src") or "").lower() for i in el.findall("icon"))
            entradas.append((xid, nombres, set(HEX.findall(textos))))
        elif el.tag == "programme":
            if not listo:
                resolver()
                listo = True
            par = destino.get(el.get("channel", ""))
            if par:
                cid, q = par
                try:
                    a, z = hora(el.get("start")), hora(el.get("stop")) if el.get("stop") else None
                except ValueError:
                    a = z = None
                if a and z and z > desde and a < hasta and z > a:
                    titulo = (el.findtext("title") or "").strip()
                    if titulo:
                        gen = (el.findtext("category") or "").strip()
                        sin = re.sub(r"\s+", " ", (el.findtext("desc") or "")).strip()
                        if len(sin) > SINOPSIS:
                            sin = sin[:SINOPSIS - 1].rsplit(" ", 1)[0] + "…"
                        guia.setdefault(cid, {}).setdefault(fuente, []).append([a, z, titulo, gen, sin])
                        calidad[(cid, fuente)] = max(q, calidad.get((cid, fuente), 0))
                        n += 1
        else:
            continue
        raiz.clear()
    return n


# --- Canales Pluto -------------------------------------------------------------------------------------------
# Van aparte, por el código de cada señal: primero Pluto directo y, para lo que falte, i.mjh.nz (todos los países).
PLUTO_API = "https://api.pluto.tv/v2/channels/{}?start={}&stop={}"
PLUTO_XML = "https://i.mjh.nz/PlutoTV/all.xml.gz"
PLUTO_FALLAS = 4  # tantas seguidas y no se insiste: Pluto no responde y sigue el respaldo
SIN_DATOS = "no info available"  # así marca Pluto los bloques de relleno, que llevan el nombre del canal


def programa(a, z, titulo, genero, sinopsis):
    sin = re.sub(r"\s+", " ", sinopsis or "").strip()
    if len(sin) > SINOPSIS:
        sin = sin[:SINOPSIS - 1].rsplit(" ", 1)[0] + "…"
    return [a, z, (titulo or "").strip(), (genero or "").strip(), sin]


def codigos_pluto(canales):
    """{id nuestro: códigos de Pluto}, en el orden de las señales: el primero es el que abre la app."""
    r = {}
    for c in canales:
        hs = [m.group(1) for m in (re.search(r"plu-([0-9a-f]{24})", s["u"]) for s in c.get("s", [])) if m]
        if hs and c["id"] not in SIN_GUIA:
            r[c["id"]] = hs
    return r


def pluto_directo(codigos, desde, hasta):
    """{código: programas} desde la dirección de Pluto. Si falla varias veces seguidas, devuelve lo que haya."""
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t))
    seg = lambda t: int(datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp())
    r, seguidas = {}, 0
    for h in codigos:
        try:
            pedido = urllib.request.Request(PLUTO_API.format(h, iso(desde), iso(hasta)), headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(pedido, timeout=15) as resp:
                datos = json.load(resp)
            lista = []
            for t in datos.get("timelines") or []:
                e = t.get("episode") or {}
                if SIN_DATOS in ((e.get("genre") or "").lower(), (e.get("description") or "").strip().lower()):
                    continue
                p = programa(seg(t["start"]), seg(t["stop"]), t.get("title"), e.get("genre"), e.get("description"))
                if p[2] and p[1] > p[0] and p[1] > desde and p[0] < hasta:
                    lista.append(p)
            r[h] = lista
            seguidas = 0
        except Exception as e:
            seguidas += 1
            print(f"  Pluto directo, {h}: no se pudo leer ({e})", flush=True)
            if seguidas >= PLUTO_FALLAS:
                print("  Pluto directo no responde: sigue el respaldo", flush=True)
                break
    return r


def pluto_respaldo(codigos, desde, hasta):
    """{código: programas} desde i.mjh.nz. Solo por código exacto, así no se mezclan versiones de otros países."""
    r, buscados = {}, set(codigos)
    lector = ET.iterparse(abrir(PLUTO_XML), events=("start", "end"))
    _, raiz = next(lector)
    for ev, el in lector:
        if ev != "end" or el.tag not in ("channel", "programme"):
            continue
        h = el.get("channel", "")
        if el.tag == "programme" and h in buscados:
            try:
                a, z = hora(el.get("start")), hora(el.get("stop"))
            except ValueError:
                a = z = 0
            p = programa(a, z, el.findtext("title"), el.findtext("category"), el.findtext("desc"))
            relleno = SIN_DATOS in (p[3].lower(), p[4].lower())
            if p[2] and not relleno and z > a and z > desde and a < hasta:
                r.setdefault(h, {})[a] = p  # el mismo canal se repite en varios países
        raiz.clear()
    return {h: list(d.values()) for h, d in r.items()}


def leer_pluto(canales, desde, hasta):
    """{id nuestro: programas} de los canales Pluto, sin rellenos ni horarios encimados."""
    porcanal = codigos_pluto(canales)
    codigos = [h for hs in porcanal.values() for h in hs]
    fuentes = []
    for nombre, leer_fuente in (("Pluto directo", pluto_directo), ("Pluto por i.mjh.nz", pluto_respaldo)):
        try:
            datos = leer_fuente(codigos, desde, hasta)
        except Exception as e:
            print(f"{nombre}: no se pudo leer ({e})", flush=True)
            datos = {}
        print(f"{nombre}: {sum(1 for v in datos.values() if v)} de {len(codigos)} señales", flush=True)
        fuentes.append(datos)
    r = {}
    for cid, hs in porcanal.items():
        # una sola señal por canal, la primera que tenga datos: dos señales pueden dar programas distintos
        h = next((h for h in hs if any(d.get(h) for d in fuentes)), None)
        lista = []
        for d in fuentes:
            for p in sorted(d.get(h, [])):
                if all(p[1] <= q[0] or p[0] >= q[1] for q in lista):
                    lista.append(p)
        if lista:
            r[cid] = sorted(lista)
    return r


def main():
    canales_json, salida = sys.argv[1], sys.argv[2]
    fuentes = sys.argv[3:] or FUENTES
    canales = json.load(open(canales_json, encoding="utf-8"))["canales"]
    ahora = int(time.time())
    desde, hasta = ahora - ANTES, ahora + DESPUES
    guia, calidad = {}, {}
    for f in fuentes:
        try:
            print(f"{f}: {leer(f, canales, desde, hasta, guia, calidad)} programas", flush=True)
        except Exception as e:  # una fuente caída no frena las otras
            print(f"{f}: no se pudo leer ({e})", flush=True)
    final = {}
    for cid, porfuente in guia.items():
        # de cada canal se usa la fuente con el emparejamiento más seguro; si empatan, la primera de la lista
        mejor = max((f for f in fuentes if f in porfuente), key=lambda f: (calidad[(cid, f)], -fuentes.index(f)))
        progs = porfuente[mejor]
        vistos, lista = set(), []
        for p in sorted(progs):
            if p[0] not in vistos:
                vistos.add(p[0]); lista.append(p)
        final[cid] = lista
    pluto = leer_pluto(canales, desde, hasta)
    final.update(pluto)  # si las dos fuentes de Pluto fallan, queda lo que haya de las otras
    if len(final) < 10:
        sys.exit(f"Guía con solo {len(final)} canales: no se guarda, queda la anterior")
    datos = {"v": 1, "generado": ahora, "desde": desde, "hasta": hasta, "canales": final}
    json.dump(datos, open(salida, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    total = sum(len(v) for v in final.values())
    print(f"Listo: {len(final)} de {len(canales)} canales con guía, {total} programas")
    print(f"  Pluto: {len(pluto)} de {len(codigos_pluto(canales))}")
    for cat in ("TV abierta", "Noticias", "Películas", "Series"):
        ids = [c["id"] for c in canales if cat in c["c"]]
        print(f"  {cat}: {sum(i in final for i in ids)} de {len(ids)}")


if __name__ == "__main__":
    main()
