"""A grafikus felulet (qbt_gui.py) ellenorzese: valodi Tkinter ablak, hamis
qBittorrent WebUI es valodi ideiglenes konyvtarfa, valodi torlessel.

Fejnelkuli gepen: xvfb-run -a python3 tests/gui_test.py
"""
import sys
from pathlib import Path

# A vizsgalt program a repo gyokereben van.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import json
import os
import shutil
import stat
import tempfile
import threading
import time
import tkinter as tk

from fake_qbt import PASSWORD, USER, build_tree, start_server

import qbt_gui

# A naplok alapertelmezett helye a felhasznalo allapot-konyvtara. A teszt ne
# irjon oda: sajat, ideiglenes helyre iranyitjuk at.
os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp(prefix="qbt-teszt-allapot-")

fail = 0


def check(name, got, want):
    global fail
    if got == want:
        print(f"ok    {name:<46} {got!r}")
    else:
        fail = 1
        print(f"HIBA  {name:<46} kapott={got!r}  vart={want!r}")


def check_true(name, cond, info=""):
    check(name, bool(cond), True)
    if not cond and info:
        print(f"      {info}")


# --- a parbeszedablakok helyettesitese, hogy a teszt ne alljon meg -----------

class Parbeszed:
    """Feljegyzi, mit kerdezett volna a program, es elore megadott valaszt ad."""

    def __init__(self):
        self.hibak = []
        self.figyelmeztetesek = []
        self.igen = True

    def showerror(self, cim, uzenet, **kw):
        self.hibak.append(uzenet)

    def showwarning(self, cim, uzenet, **kw):
        self.figyelmeztetesek.append(uzenet)

    def showinfo(self, cim, uzenet, **kw):
        pass

    def askyesno(self, cim, uzenet, **kw):
        self.kerdes = uzenet
        return self.igen


parbeszed = Parbeszed()
qbt_gui.messagebox = parbeszed

URL, server = start_server()
tmp = Path(tempfile.mkdtemp(prefix="qbt-gui-teszt-"))
share, rss = build_tree(tmp)

# A beallitasok ne a valodi helyukre keruljenek.
beallitas = tmp / "beallitasok.json"
qbt_gui.beallitas_fajl = lambda: beallitas

try:
    root = tk.Tk()
except tk.TclError as exc:  # pragma: no cover - kijelzo nelkuli gep
    print(f"Nincs elerheto kijelzo ({exc}). "
          f"Hasznald: xvfb-run -a python3 {sys.argv[0]}")
    raise SystemExit(1) from exc
root.withdraw()
app = qbt_gui.TakaritoApp(root)

# a naplo se a valodi helyere keruljon
qbt_naplo_ut = tmp / "naplo" / "torlesek.log"
app.v_naplo.set(str(qbt_naplo_ut))


def varakozas(mire, masodperc=20):
    """A hattermunka bevarasa: kozben az ablakot is porgetjuk, mert az
    eredmenyt az ablak dolgozza fel a sorbol."""
    veg = time.time() + masodperc
    while time.time() < veg:
        root.update()
        if mire():
            return True
        time.sleep(0.02)
    return False


def hibas_mezo(fuggveny, *args):
    """Lefuttat egy mezo-ellenorzest, es megmondja, elutasitotta-e (es hany
    hibauzenettel). A felulet a hibat MezoHiba kivetellel jelzi."""
    parbeszed.hibak = []
    try:
        fuggveny(*args)
    except qbt_gui.MezoHiba:
        return True, len(parbeszed.hibak)
    return False, len(parbeszed.hibak)


def sorok():
    return [app.fa.item(s, "values") for s in app.fa.get_children()]


def nevek():
    return sorted(Path(sor[3]).name for sor in sorok())


# --- felulet felepitese -----------------------------------------------------

check_true("az ablak felepult", app.fa is not None)
check("a torles gomb indulaskor tiltott", str(app.b_torles["state"]), "disabled")
check("indulaskor a fa mod beallitasai tiltottak",
      str(app.cb_pontos["state"]), "disabled")
app.v_mod.set("fa")
app._mod_valtas()
check("fa modban engedelyezve", str(app.cb_pontos["state"]), "normal")
app.v_mod.set("felso")
app._mod_valtas()

check("a kuka mezo alapbol tiltott", str(app.e_kuka["state"]), "disabled")
app.v_kuka_be.set(True)
app._kuka_valtas()
check("bepipalva engedelyezett", str(app.e_kuka["state"]), "normal")
app.v_kuka_be.set(False)
app._kuka_valtas()

# --- konyvtarak felvetele ---------------------------------------------------

app._konyvtar_felvesz(str(share))
app._konyvtar_felvesz(str(rss))
app._konyvtar_felvesz(str(share))  # ugyanaz megegyszer: nem kerulhet be ketszer
check("a ket konyvtar felkerult", list(app.lista_kony.get(0, "end")),
      [str(share), str(rss)])

parbeszed.hibak = []
app._konyvtar_felvesz(str(tmp / "nincs-ilyen"))
check("nem letezo konyvtarra szol", len(parbeszed.hibak), 1)
parbeszed.hibak = []
app._konyvtar_felvesz("/")
check("a gyokerkonyvtarat visszautasitja", len(parbeszed.hibak), 1)
check("es nem is kerult be", list(app.lista_kony.get(0, "end")),
      [str(share), str(rss)])

# --- kapcsolat probaja ------------------------------------------------------

app.v_url.set(URL)
app.v_user.set(USER)
app.v_pw.set("rossz jelszo")
parbeszed.hibak = []
app.kapcsolat_proba()
check_true("rossz jelszo: megjott a valasz",
           varakozas(lambda: not app.dolgozik and parbeszed.hibak))
check_true("rossz jelszonal hibauzenet",
           parbeszed.hibak and "bejelentkezes" in parbeszed.hibak[0].lower(),
           parbeszed.hibak)

app.v_pw.set(PASSWORD)
app.kapcsolat_proba()
check_true("jo jelszoval kapcsolodik",
           varakozas(lambda: not app.dolgozik and "Kapcsolodva"
                     in app.v_allapot.get().replace("ó", "o").replace("á", "a")))
check_true("kiirja a torrentek szamat", "3 torrent" in app.v_allapot.get(),
           app.v_allapot.get())

# Kezzel atirt beallitas-fajlbol ugyanaz a konyvtar ketszer is bekerulhet:
# olyankor megvedene onmagat, es a vizsgalat ures lenne.
app.lista_kony.insert("end", str(share))
check("ugyanaz a konyvtar ketszer: csak egyszer szamit",
      app._konyvtarak_ellenorzese(), [share, rss])
app.lista_kony.delete(app.lista_kony.size() - 1)

# --- halozati beallitasok (idokorlat, probak, szalak, onalairt tanusitvany) --

check("az idokorlat alapbol a motor gyari erteke", app.v_idokorlat.get(),
      str(int(qbt_gui.ALAP_HALOZAT.timeout)))
check("az ujraprobalkozas is", app.v_probak.get(),
      str(qbt_gui.ALAP_HALOZAT.probak))
check("es a parhuzamossag is", app.v_szalak.get(),
      str(qbt_gui.ALAP_HALOZAT.szalak))
check("es alapbol ellenorizzuk a tanusitvanyt", app.v_nem_biztonsagos.get(),
      False)

app.v_idokorlat.set("12")
app.v_probak.set("5")
app.v_szalak.set("4")
app.v_nem_biztonsagos.set(True)
check("a megadott ertekekbol halozati beallitas lesz",
      app._halozat_ellenorzese(),
      qbt_gui.engine.Halozat(timeout=12.0, probak=5, insecure=True, szalak=4))

app.v_idokorlat.set("2,5")  # magyar tizedesvesszo
check("a tizedesvesszot is elfogadja", app._halozat_ellenorzese().timeout, 2.5)
app.v_idokorlat.set("12")

for ertek in ("nem szam", "0", "-3"):
    app.v_idokorlat.set(ertek)
    check(f"rossz idokorlat ({ertek!r}): elutasitva, uzenettel",
          hibas_mezo(app._halozat_ellenorzese), (True, 1))
app.v_idokorlat.set("12")

# Ujraprobalkozas: legalabb egy, es nincs ertelme a vegtelensegig varni.
for ertek in ("0", "nem szam", str(qbt_gui.MAX_PROBAK + 1)):
    app.v_probak.set(ertek)
    check(f"rossz ujraprobalkozas ({ertek!r}): elutasitva",
          hibas_mezo(app._halozat_ellenorzese), (True, 1))
app.v_probak.set("1")
check("egyetlen probalkozas viszont rendben (nincs ujraprobalkozas)",
      app._halozat_ellenorzese().probak, 1)

# Parhuzamossag: a motor felso hatara ala kell esnie, kulonben egy gyenge
# NAS-t terhelnenk tul.
app.v_szalak.set(str(qbt_gui.engine.MAX_SZALAK + 1))
check("a szalak szama nem lehet a motor hatara felett",
      hibas_mezo(app._halozat_ellenorzese), (True, 1))
app.v_szalak.set(str(qbt_gui.engine.MAX_SZALAK))
check("a hatar maga viszont rendben",
      app._halozat_ellenorzese().szalak, qbt_gui.engine.MAX_SZALAK)
app.v_szalak.set("4")

# A hibas mezovel a kapcsolat-proba el se indul (nem kezd hattermunkat).
app.v_idokorlat.set("nem szam")
parbeszed.hibak = []
app.kapcsolat_proba()
check("rossz idokorlattal a kapcsolat-proba el sem indul",
      (app.dolgozik, len(parbeszed.hibak)), (False, 1))
app.v_idokorlat.set("12")
app.v_szalak.set(str(qbt_gui.engine.MAX_SZALAK + 1))
parbeszed.hibak = []
app.kapcsolat_proba()
check("rossz szalszammal sem", (app.dolgozik, len(parbeszed.hibak)),
      (False, 1))
app.v_szalak.set("4")

# A figyelmezteto szoveg csak akkor latszik, ha ki van kapcsolva az ellenorzes.
app.v_nem_biztonsagos.set(True)
app._tls_valtas()
check_true("kikapcsolt tanusitvany-ellenorzesnel figyelmeztet",
           "nem ellenőrzöm" in app.v_tls_gond.get(), app.v_tls_gond.get())
app.v_nem_biztonsagos.set(False)
app._tls_valtas()
check("visszakapcsolva eltunik a figyelmeztetes", app.v_tls_gond.get(), "")

# A felulet tenyleg atadja-e a beallitasokat a kliensnek?
app.v_idokorlat.set("7")
app.v_probak.set("2")
app.v_szalak.set("3")
app.v_nem_biztonsagos.set(True)
VART_HALOZAT = qbt_gui.engine.Halozat(timeout=7.0, probak=2, insecure=True,
                                      szalak=3)
kapott = []
igazi_kliens = qbt_gui.engine.QbtClient


class FeljegyzoKliens(igazi_kliens):
    def __init__(self, url, user=None, jelszo=None, halozat=None):
        kapott.append(halozat)
        super().__init__(url, user, jelszo, halozat)


qbt_gui.engine.QbtClient = FeljegyzoKliens
app.v_pw.set(PASSWORD)
app.kapcsolat_proba()
check_true("a kapcsolat-proba lefutott",
           varakozas(lambda: not app.dolgozik and kapott))
check("a kapcsolat-proba a beallitott ertekeket hasznalja",
      kapott and kapott[-1], VART_HALOZAT)

kapott.clear()
app.vizsgalat()
check_true("a vizsgalat is lefutott", varakozas(lambda: not app.dolgozik))
check("a vizsgalat ugyanezeket a beallitasokat kapja",
      kapott and kapott[-1], VART_HALOZAT)

qbt_gui.engine.QbtClient = igazi_kliens
app.v_idokorlat.set(str(int(qbt_gui.ALAP_HALOZAT.timeout)))
app.v_probak.set(str(qbt_gui.ALAP_HALOZAT.probak))
app.v_szalak.set(str(qbt_gui.ALAP_HALOZAT.szalak))
app.v_nem_biztonsagos.set(False)
app._tls_valtas()

# --- vizsgalat --------------------------------------------------------------

app.vizsgalat()
check_true("a vizsgalat lefutott", varakozas(lambda: not app.dolgozik and app.elemek))
check("a felesleges elemek jelennek meg", nevek(),
      ["Regi.Film.2011", "arvalt.mkv", "tavalyi.mkv"])
check("alapbol minden ki van pipalva",
      [sor[0] for sor in sorok()], ["☑", "☑", "☑"])
check("a torles gomb engedelyezve", str(app.b_torles["state"]), "normal")
check_true("a torrentes fajlokhoz nem nyul",
           all("Film.Egy.2024" not in sor[3] for sor in sorok()))
check_true("az rss konyvtar sincs a listan",
           all(Path(sor[3]).name != "rss" for sor in sorok()))
check_true("kiirja az osszmeretet", "kipipálva" in app.v_allapot.get(),
           app.v_allapot.get())

# --- pipalgatas -------------------------------------------------------------

elso = app.fa.get_children()[0]
app.pipa_valt(elso)
check("kipipalas visszavonasa", app.fa.item(elso, "values")[0], "☐")
check("egy elem lekerult a listarol", len(app.pipaltak), 2)
app.mindet_valt()  # ha nincs mind kipipalva, elobb mindet bepipalja
check("mindet be", len(app.pipaltak), 3)
app.mindet_valt()
check("mindet ki", len(app.pipaltak), 0)
check("uresen a torles gomb tiltott", str(app.b_torles["state"]), "disabled")
app.mindet_valt()
check("ujra mindet be", len(app.pipaltak), 3)

# --- biztonsagi hatar (a parancssori --max-torles parja) --------------------
#
# Ha tobb elem gyulne ossze, mint a hatar, a program meg sem kerdezi, hogy
# torolheti-e: valoszinubb, hogy a beallitas rossz, mint hogy tenyleg ennyi a
# felesleges.

app.v_max_torles.set("2")
parbeszed.hibak = []
app.torles()  # harom elem van kipipalva
check("a hatar felett meg sem kerdez", (app.dolgozik, len(parbeszed.hibak)),
      (False, 1))
check_true("es megmondja, mi a baj",
           parbeszed.hibak and "biztonsági határ" in parbeszed.hibak[0],
           parbeszed.hibak)
check("a lista erintetlen marad", len(app.elemek), 3)

app.v_max_torles.set("3")   # pontosan a hatar meg rendben van
parbeszed.hibak = []
parbeszed.igen = False      # a megerosito kerdesnel megsem
app.torles()
check("a hataron viszont mar rakerdez",
      (len(parbeszed.hibak), bool(getattr(parbeszed, "kerdes", ""))),
      (0, True))
app.v_max_torles.set("0")   # 0 = nincs hatar

# --- torles a kukaba --------------------------------------------------------

kuka = tmp / "kuka"
app.v_kuka_be.set(True)
app.v_kuka.set(str(kuka))
app._kuka_valtas()
app.pipa_valt(app.fa.get_children()[0])  # a Regi.Film.2011 maradjon meg
parbeszed.igen = True
app.torles()
check_true("a torles lefutott",
           varakozas(lambda: not app.dolgozik and len(app.elemek) < 3))
check("a megmaradt elem a listan van", nevek(), ["Regi.Film.2011"])
check("a kipipaltak elkerultek",
      (share / "arvalt.mkv").exists() or (rss / "tavalyi.mkv").exists(), False)
check("a kukaban megvannak",
      (kuka / "arvalt.mkv").exists() and (kuka / "rss" / "tavalyi.mkv").exists(),
      True)
check("a ki nem pipalt elem megmaradt", (share / "Regi.Film.2011").exists(), True)
check("a torrentes tartalom megmaradt",
      (share / "Film.Egy.2024" / "film.mkv").exists()
      and (rss / "hetivideo.mkv").exists(), True)
check("torles utan a megmaradt sor nincs bepipalva",
      [sor[0] for sor in sorok()], ["☐"])
check("igy a torles gomb is tiltott", str(app.b_torles["state"]), "disabled")

# --- torlesi naplo ----------------------------------------------------------

naplo_sorok = qbt_naplo_ut.read_text(encoding="utf-8").splitlines()
check_true("a felulet is naploz", len(naplo_sorok) > 1, naplo_sorok)
naplozott = sorted(s.split("\t")[5] for s in naplo_sorok[1:])
check("a kukaba mozgatott elemek bekerultek", naplozott,
      ["arvalt.mkv", "tavalyi.mkv"])
check("a muvelet 'kukaba'",
      sorted({s.split("\t")[1] for s in naplo_sorok[1:]}), ["kukaba"])

# --- vegleges torles, es a "megsem" valasz ----------------------------------

app.v_kuka_be.set(False)
app._kuka_valtas()
app.pipa_valt(app.fa.get_children()[0])
parbeszed.igen = False
app.torles()
check_true("a megerosites 'nem' valasza megallitja", app.elemek and
           (share / "Regi.Film.2011").exists())
check_true("a kerdes szol a veglegessegrol", "VÉGLEGES" in parbeszed.kerdes,
           parbeszed.kerdes)

parbeszed.igen = True
app.torles()
check_true("vegleges torles lefutott",
           varakozas(lambda: not app.dolgozik and not app.elemek))
check("a konyvtar eltunt", (share / "Regi.Film.2011").exists(), False)
check("nincs tobb sor a listaban", sorok(), [])
naplo_sorok = qbt_naplo_ut.read_text(encoding="utf-8").splitlines()
check("a vegleges torles is naploba kerult",
      [s.split("\t")[1] for s in naplo_sorok[1:] if "Regi.Film" in s], ["torolve"])
check("egyetlen fejleccel", naplo_sorok.count(naplo_sorok[0]), 1)

# kikapcsolva ne naplozzon
app.v_naplo_be.set(False)
elozo = qbt_naplo_ut.stat().st_size
(share / "meg.egy.mkv").write_bytes(b"m" * 12)
app.vizsgalat()
varakozas(lambda: not app.dolgozik and app.elemek)
parbeszed.igen = True
app.torles()
varakozas(lambda: not app.dolgozik and not app.elemek)
check("kikapcsolt naplonal nem ir", qbt_naplo_ut.stat().st_size, elozo)
check("de a torles megtortent", (share / "meg.egy.mkv").exists(), False)
app.v_naplo_be.set(True)

# --- ures vizsgalat es a biztonsagi fek -------------------------------------

app.vizsgalat()
check_true("masodszorra nincs mit tenni",
           varakozas(lambda: not app.dolgozik and "nincs felesleges"
                     in app.v_allapot.get().lower()), app.v_allapot.get())

ures_url, ures_server = start_server(torrents=[])
app.v_url.set(ures_url)
parbeszed.hibak = []
app.vizsgalat()
check_true("nulla torrentnel leall", varakozas(
    lambda: not app.dolgozik and parbeszed.hibak))
check_true("es meg is mondja, miert",
           parbeszed.hibak and "MINDENT" in parbeszed.hibak[0], parbeszed.hibak)
check("es semmit nem torolt",
      (share / "Film.Egy.2024" / "film.mkv").exists(), True)
ures_server.shutdown()

app.v_url.set(URL)
app.v_mod.set("fa")  # utvonal-megfeleltetes nelkul semmi nem egyezik
app._mod_valtas()
parbeszed.hibak = []
app.vizsgalat()
check_true("fa modban rossz utvonalnal leall", varakozas(
    lambda: not app.dolgozik and parbeszed.hibak))
check_true("es utvonal-megfeleltetest javasol",
           parbeszed.hibak and "utvonal-megfeleltetes" in parbeszed.hibak[0],
           parbeszed.hibak)

app.lista_ut.insert("end", f"/downloads={share}")
app.lista_ut.insert("end", f"/downloads/rss={rss}")
app.v_pontos.set(True)
app.vizsgalat()
check_true("fa modban helyes utvonallal lefut",
           varakozas(lambda: not app.dolgozik and app.elemek))
check("a torrent mappajaban levo idegen fajlt is megtalalja", nevek(),
      ["mintakep.jpg"])
app.v_mod.set("felso")
app.v_pontos.set(False)
app._mod_valtas()
check("felso modban a megfeleltetesek megmaradnak",
      len(app.lista_ut.get(0, "end")), 2)

# --- beallitasok mentese / betoltese ----------------------------------------

app.v_pw_mentes.set(False)
app.beallitasok_mentese(csendben=True)
check_true("a beallitas-fajl letrejott", beallitas.is_file())
check_true("jelszo nelkul nem menti el a jelszot",
           '"jelszo": ""' in beallitas.read_text(encoding="utf-8"))
app.v_pw_mentes.set(True)
app.beallitasok_mentese(csendben=True)
check_true("kerésre elmenti a jelszot",
           PASSWORD in beallitas.read_text(encoding="utf-8"))

app.v_idokorlat.set("45")
app.v_probak.set("2")
app.v_szalak.set("6")
app.v_max_torles.set("50")
app.v_nem_biztonsagos.set(True)
app.beallitasok_mentese(csendben=True)

app.lista_kony.delete(0, "end")
app.v_url.set("http://elrontva/")
app.v_idokorlat.set("1")
app.v_probak.set("9")
app.v_szalak.set("1")
app.v_max_torles.set("7")
app.v_nem_biztonsagos.set(False)
app.beallitasok_betoltese()
check("betoltes utan visszaall a cim", app.v_url.get(), URL)
check("es a konyvtarak is", list(app.lista_kony.get(0, "end")),
      [str(share), str(rss)])
check("az idokorlat is megmarad", app.v_idokorlat.get(), "45")
check("az ujraprobalkozas is", app.v_probak.get(), "2")
check("a parhuzamossag is", app.v_szalak.get(), "6")
check("es a biztonsagi hatar is", app.v_max_torles.get(), "50")
check("es a tanusitvany-beallitas is", app.v_nem_biztonsagos.get(), True)
check_true("a betoltes a figyelmeztetest is visszateszi",
           bool(app.v_tls_gond.get()))
app.v_idokorlat.set(str(int(qbt_gui.ALAP_HALOZAT.timeout)))
app.v_probak.set(str(qbt_gui.ALAP_HALOZAT.probak))
app.v_szalak.set(str(qbt_gui.ALAP_HALOZAT.szalak))
app.v_max_torles.set("0")
app.v_nem_biztonsagos.set(False)
app._tls_valtas()
app.beallitasok_mentese(csendben=True)

# a fajlban jelszo is lehet, ezert csak a tulajdonos olvashassa
if os.name != "nt":
    check("a beallitas-fajlt csak a tulajdonos olvashatja",
          stat.S_IMODE(beallitas.stat().st_mode), 0o600)

# kezzel elrontott beallitas-fajl: nem szabad elszallni rajta
elmentett = beallitas.read_text(encoding="utf-8")
beallitas.write_text('{"konyvtarak": "nem lista", "utvonalak": 5, "mod": 7}',
                     encoding="utf-8")
app.beallitasok_betoltese()
check("elrontott beallitas-fajl: a konyvtarlista ures marad",
      list(app.lista_kony.get(0, "end")), [])
check("es az uzemmod ervenyes ertek marad", app.v_mod.get(), "felso")
check("elrontott fajl: az idokorlat is ertelmes marad",
      float(app.v_idokorlat.get()) > 0, True)
# A "null" ertek ne valjon "None" szovegge (jelszo, kivetel, kuka-mappa).
beallitas.write_text('{"user": null, "jelszo": null, "kivetelek": null, '
                     '"kuka": null, "min_kor": null, "idokorlat": null}',
                     encoding="utf-8")
app.beallitasok_betoltese()
check("null ertekbol nem lesz 'None' szoveg",
      [app.v_user.get(), app.v_pw.get(), app.v_kivetel.get(), app.v_kuka.get()],
      ["", "", "", ""])
check("a null min_kor helyett az alapertek all", app.v_min_kor.get(), "0")
check("es a null idokorlat helyett is ertelmes ertek",
      float(app.v_idokorlat.get()) > 0, True)
# A gyoker-konyvtar egy kezzel atirt fajlbol is bekerulhet a listaba: a
# vizsgalat ne induljon el vele (a parancssor ugyanigy elutasitja).
beallitas.write_text(json.dumps({"konyvtarak": [os.path.abspath(os.sep)]}),
                     encoding="utf-8")
app.beallitasok_betoltese()
parbeszed.hibak.clear()
check("gyoker-konyvtarral a vizsgalat nem indul", app._ellenorzott_mezok(),
      None)
check_true("es szol is rola",
           parbeszed.hibak and "gyökér" in parbeszed.hibak[-1], parbeszed.hibak)
beallitas.write_text("ez nem is JSON", encoding="utf-8")
app.beallitasok_betoltese()
check("olvashatatlan beallitas-fajlt is elvisel", app.v_mod.get(), "felso")
beallitas.write_text(elmentett, encoding="utf-8")
app.beallitasok_betoltese()

# --- gyoker-konyvtar nelkuli torrent ----------------------------------------
#
# A qBittorrent "ne hozzon letre almappat" elrendezesenel a torrent fajljai
# kozvetlenul a mentesi konyvtarban vannak. A felulet ilyenkor is le kell
# kerje a fajllistat, kulonben a seedelt fajlokat feleslegesnek latna.

g_mappa = tmp / "gyokertelen"
g_mappa.mkdir()
(g_mappa / "elso.mkv").write_bytes(b"1" * 16)
(g_mappa / "masodik.mkv").write_bytes(b"2" * 16)
(g_mappa / "szemet.mkv").write_bytes(b"3" * 16)
g_torrentek = [{"hash": "ggg", "name": "Ket.Fajl.Csomag",
                "save_path": str(g_mappa), "download_path": "",
                "content_path": str(g_mappa)}]
g_url, g_server = start_server(torrents=g_torrentek,
                               files={"ggg": [{"name": "elso.mkv"},
                                              {"name": "masodik.mkv"}]})
regi_url = app.v_url.get()
app.v_url.set(g_url)
app.lista_kony.delete(0, "end")
app._konyvtar_felvesz(str(g_mappa))
parbeszed.hibak = []
app.vizsgalat()
check_true("gyokertelen torrent: a vizsgalat lefutott",
           varakozas(lambda: not app.dolgozik), app.v_allapot.get())
check("es csak a valoban felesleges elemet ajanlja torlesre", nevek(),
      ["szemet.mkv"])
check("a torrent fajljai nem kerultek a listara", parbeszed.hibak, [])
g_server.shutdown()
app.v_url.set(regi_url)
app.lista_kony.delete(0, "end")
app._konyvtar_felvesz(str(share))
app._konyvtar_felvesz(str(rss))
app._elemek_kiirasa([])
shutil.rmtree(str(g_mappa))

# --- a talalati lista adagolt feltoltese ------------------------------------
#
# Egy nagy megosztason tizezer sor is johet. Egyszerre kiteve az ablak
# masodpercekre megallna, ezert adagokban tesszuk ki oket.

sok = [qbt_gui.engine.Candidate(share / f"p{i:05d}.mkv", False, i)
       for i in range(qbt_gui.BETOLTES_ADAG * 2 + 7)]
app._elemek_kiirasa(sok)
check("elsore csak az elso adag kerul ki", len(app.fa.get_children()),
      qbt_gui.BETOLTES_ADAG)
kesz = []
app._elemek_kiirasa(sok, keszen=lambda: kesz.append(True))
check_true("a tobbi adagokban toltodik be", varakozas(lambda: kesz))
check("a vegen minden sor a helyen van", len(app.fa.get_children()), len(sok))
check("es a sorok az elemekre mutatnak", len(app.sor_index), len(sok))
app._elemek_kiirasa([])

# --- megszakitas ------------------------------------------------------------

regi_plan_lassu = qbt_gui.engine.plan_all


def lassu_plan(torrentek, fajlok, konyvtarak, beallitas, figyelo):
    """Sokaig tarto atnezes utanzata - kozben figyeli a megszakitast."""
    for _ in range(500):
        figyelo.ellenoriz()
        time.sleep(0.01)
    return []


qbt_gui.engine.plan_all = lassu_plan
app.vizsgalat()
check("munka kozben a megszakitas gomb elerheto", str(app.b_megall["state"]),
      "normal")
app.megszakitas()
check_true("megszakitasra leall a vizsgalat",
           varakozas(lambda: not app.dolgozik), app.v_allapot.get())
check_true("es meg is mondja", "Megszakítva" in app.v_allapot.get(),
           app.v_allapot.get())
check("utana a megszakitas gomb ujra tiltott", str(app.b_megall["state"]),
      "disabled")
qbt_gui.engine.plan_all = regi_plan_lassu

# a torles ket elem kozott all meg: amihez nem nyultunk, az megmarad
(share / "megmarad.mkv").write_bytes(b"m" * 32)
jelolt = qbt_gui.engine.Candidate(share / "megmarad.mkv", False, 32)
app.megallj.set()
valasz = app._torles_szal([0], [jelolt], [share], None, None)
app.megallj.clear()
check("megszakitva egyetlen elemet sem torol", valasz[1], set())
check("es jelzi, hogy megszakadt", valasz[4], True)
check("a fajl a helyen maradt", (share / "megmarad.mkv").exists(), True)
(share / "megmarad.mkv").unlink()

# --- varatlan hiba a hatterszalban --------------------------------------------
#
# Ha egy hiba kicsuszna a hattermunkabol, az ablak orokre "dolgozik"
# allapotban ragadna: a gombok tiltva, a halado csik pedig porogne.

regi_plan = qbt_gui.engine.plan_all


def robban(*args, **kw):
    raise ValueError("szandekos proba-hiba")


qbt_gui.engine.plan_all = robban
parbeszed.hibak = []
app.vizsgalat()
check_true("varatlan hiba utan is visszakapjuk a vezerlest",
           varakozas(lambda: not app.dolgozik and parbeszed.hibak),
           app.v_allapot.get())
check_true("es lathato a hibauzenet is",
           parbeszed.hibak and "szandekos proba-hiba" in parbeszed.hibak[0],
           parbeszed.hibak)
check("a probagomb ujra hasznalhato", str(app.b_proba["state"]), "normal")
check_true("vizsgalat kozben a 'semmit nem toroltem' igaz",
           "semmit nem töröltem" in app.v_allapot.get(), app.v_allapot.get())
qbt_gui.engine.plan_all = regi_plan

# Ugyanez torles kozben: addigra mar eltunhettek elemek, tehat a felulet nem
# allithatja, hogy semmit nem torolt.
regi_torles = qbt_gui.engine.remove_entry
masodik = []


def masodiknal_robban(elem, gazda, kuka=None):
    masodik.append(elem)
    if len(masodik) > 1:
        raise ValueError("szandekos torlesi hiba")
    return regi_torles(elem, gazda, kuka)


for nev in ("robban1.mkv", "robban2.mkv"):
    (share / nev).write_bytes(b"r")
app.vizsgalt_konyvtarak = [share]
app._elemek_kiirasa([qbt_gui.engine.Candidate(share / nev, False, 1)
                     for nev in ("robban1.mkv", "robban2.mkv")])
qbt_gui.engine.remove_entry = masodiknal_robban
parbeszed.hibak = []
parbeszed.igen = True
app.v_kuka_be.set(False)
app.v_max_torles.set("0")
app.torles()
check_true("torles kozbeni hiba utan is visszakapjuk a vezerlest",
           varakozas(lambda: not app.dolgozik and parbeszed.hibak),
           app.v_allapot.get())
check("az elso elem addigra mar eltunt", (share / "robban1.mkv").exists(),
      False)
check_true("ezert nem allitja, hogy semmit nem torolt",
           "Hiba törlés közben" in app.v_allapot.get(), app.v_allapot.get())
check("a torlo szalat elengedi", app._torlo, None)
qbt_gui.engine.remove_entry = regi_torles
(share / "robban2.mkv").unlink()

# --- regi vizsgalat: a torles elott figyelmeztet -------------------------------
#
# Az ablak orakig nyitva maradhat. Az azota (ujra) felvett torrentek fajljai
# a regi listaban meg feleslegesnek latszanak.
app._elemek_kiirasa([qbt_gui.engine.Candidate(share / "nincs.mkv", False, 1)])
parbeszed.igen = False
app._vizsgalat_ideje = time.time()
app.torles()
check_true("friss vizsgalatnal nincs kulon figyelmeztetes",
           "perce készült" not in parbeszed.kerdes, parbeszed.kerdes)
app._vizsgalat_ideje = time.time() - 3 * 3600
app.torles()
check_true("regi vizsgalatnal van", "180 perce készült" in parbeszed.kerdes,
           parbeszed.kerdes)
app._elemek_kiirasa([])

# --- kilepes munka kozben ----------------------------------------------------

app.dolgozik = True
parbeszed.igen = False
app.kilepes()          # a "nem" valasz nem zarhatja be az ablakot
check_true("munka kozben rakerdez a kilepesre",
           "félbemarad" in parbeszed.kerdes, parbeszed.kerdes)
check_true("es a 'nem' valasz nem zarja be", bool(root.winfo_exists()))
app.dolgozik = False

# Kilepeskor a torlo szalat megvarjuk: a demon-szal kulonben egy elem
# KOZEPEN szakadna meg (felig torolt konyvtar, lezaratlan naplo).
engedd = threading.Event()
torlo_szal = threading.Thread(target=engedd.wait, daemon=True)
torlo_szal.start()
app._torlo = torlo_szal
app.kilepes()
root.update()
check_true("amig a torles fut, az ablak nyitva marad",
           bool(root.winfo_exists()))
check_true("es kozben a megallast is kerte", app.megallj.is_set())
check_true("az allapotsor elmondja, mire var", "Bezárás" in app.v_allapot.get(),
           app.v_allapot.get())
engedd.set()
torlo_szal.join(5)
bezarult = False
for _ in range(100):
    root.update()  # a destroy() utan is hivhato, csak mar nincs mit tenni
    try:
        root.winfo_exists()
    except tk.TclError:   # "application has been destroyed"
        bezarult = True
        break
    time.sleep(0.02)
check_true("a torles vegeztevel bezarul", bezarult)
server.shutdown()
shutil.rmtree(str(tmp), ignore_errors=True)

print()
print("MINDEN GUI TESZT SIKERES" if not fail else "VOLT HIBA")
sys.exit(fail)
