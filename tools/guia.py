#!/usr/bin/env python3
"""Arma guia.json para Osito TV: baja guías XMLTV públicas, las cruza con canales.json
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
]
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


def leer(fuente, porid, pornombre, desde, hasta, guia):
    destino, n = {}, 0
    lector = ET.iterparse(abrir(fuente), events=("start", "end"))
    _, raiz = next(lector)
    for ev, el in lector:
        if ev != "end":
            continue
        if el.tag == "channel":
            xid = el.get("id", "")
            cid = porid.get(xid.split("@")[0])
            if not cid:
                for d in el.findall("display-name"):
                    cid = next((pornombre[f] for f in formas(d.text) if f in pornombre), None)
                    if cid:
                        break
            if cid:
                destino[xid] = cid
        elif el.tag == "programme":
            xid = el.get("channel", "")
            cid = destino.get(xid) or porid.get(xid.split("@")[0])
            if cid:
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
                        n += 1
        else:
            continue
        raiz.clear()
    return n


def main():
    canales_json, salida = sys.argv[1], sys.argv[2]
    fuentes = sys.argv[3:] or FUENTES
    canales = json.load(open(canales_json, encoding="utf-8"))["canales"]
    porid = {c["id"]: c["id"] for c in canales}
    pornombre = {}
    for c in canales:
        for f in formas(c["n"]):
            pornombre.setdefault(f, c["id"])
    ahora = int(time.time())
    desde, hasta = ahora - ANTES, ahora + DESPUES
    guia = {}
    for f in fuentes:
        try:
            print(f"{f}: {leer(f, porid, pornombre, desde, hasta, guia)} programas", flush=True)
        except Exception as e:  # una fuente caída no frena las otras
            print(f"{f}: no se pudo leer ({e})", flush=True)
    final = {}
    for cid, porfuente in guia.items():
        # de cada canal se usa la primera fuente de la lista que lo tenga, para no mezclar grillas
        progs = next(porfuente[f] for f in fuentes if f in porfuente)
        vistos, lista = set(), []
        for p in sorted(progs):
            if p[0] not in vistos:
                vistos.add(p[0]); lista.append(p)
        final[cid] = lista
    if len(final) < 10:
        sys.exit(f"Guía con solo {len(final)} canales: no se guarda, queda la anterior")
    datos = {"v": 1, "generado": ahora, "desde": desde, "hasta": hasta, "canales": final}
    json.dump(datos, open(salida, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    total = sum(len(v) for v in final.values())
    print(f"Listo: {len(final)} de {len(canales)} canales con guía, {total} programas")
    for cat in ("TV abierta", "Noticias", "Películas", "Series"):
        ids = [c["id"] for c in canales if cat in c["c"]]
        print(f"  {cat}: {sum(i in final for i in ids)} de {len(ids)}")


if __name__ == "__main__":
    main()
