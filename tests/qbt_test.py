"""A qBittorrent takarito (qbt_cleanup.py) ellenorzese: hamis WebUI
kiszolgalo + valodi ideiglenes konyvtarak, valodi torlessel."""
import sys
from pathlib import Path

# A vizsgalt program a repo gyokereben van.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import email.message
import http.server
import io
import os
import shutil
import ssl
import stat
import subprocess
import tempfile
import threading
import time
import unicodedata
import urllib.error
from pathlib import Path

from fake_qbt import (
    FAJLNEVEK,
    FILES,
    PASSWORD,
    TORRENTS,
    USER,
    Viselkedes,
    build_tree,
    start_server,
)

import qbt_cleanup as q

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


URL, server = start_server()

# ----------------------------------------------------------- utvonal-logika

check("normalize_remote windows",
      q.normalize_remote("D:\\letoltes\\film\\"), "D:/letoltes/film")
check("normalize_remote UNC",
      q.normalize_remote("\\\\192.168.1.38\\downloads\\"), "//192.168.1.38/downloads")
check("root_name konyvtaras torrent", q.root_name(TORRENTS[0]), "Film.Egy.2024")
check("root_name egyfajlos torrent", q.root_name(TORRENTS[2]), "hetivideo.mkv")
check("root_name content_path nelkul",
      q.root_name({"name": "Csak Nev", "save_path": "/downloads",
                   "content_path": ""}), "Csak Nev")
check("root_name szokozos mentesi ut",
      q.root_name({"name": "x", "save_path": "/le toltes",
                   "content_path": "/le toltes/Valami.2020/"}), "Valami.2020")

maps = [q.parse_map("/downloads=/mnt/share"),
        q.parse_map("/downloads/rss=/mnt/share/rss")]
check("apply_maps leghosszabb nyer",
      q.apply_maps("/downloads/rss/x.mkv", maps), str(Path("/mnt/share/rss/x.mkv")))
check("apply_maps altalanos szabaly",
      q.apply_maps("/downloads/Film/a.mkv", maps), str(Path("/mnt/share/Film/a.mkv")))
check("apply_maps pontos egyezes", q.apply_maps("/downloads", maps), "/mnt/share")
check("apply_maps nem ide tartozik", q.apply_maps("/media/egyeb/x", maps), None)
check("apply_maps szabaly nelkul valtozatlan",
      q.apply_maps("/downloads/x", []), "/downloads/x")
check("apply_maps nem vag felbe nevet",
      q.apply_maps("/downloads2/x", [q.parse_map("/downloads=/mnt/s")]), None)
try:
    q.parse_map("nincs-egyenlosegjel")
    check("parse_map hibas alak", "nem dobott hibat", "ValueError")
except ValueError:
    check("parse_map hibas alak", "ValueError", "ValueError")

check("is_root_like gyoker", q.is_root_like(Path("/")), True)
check("is_root_like rendes ut", q.is_root_like(Path("/mnt/share")), False)
check("is_root_like UNC megosztas",
      q.is_root_like(Path("\\\\192.168.1.38\\downloads")), False)
check("is_root_like UNC per-jelesen",
      q.is_root_like(Path("//192.168.1.38/downloads")), False)

check("norm_key: ketfele ekezet-kodolas egyezik",
      q.norm_key(unicodedata.normalize("NFD", "Árvíztűrő")),
      q.norm_key("árvíztűrő"))
check("norm_key: kerhetjuk, hogy szamitson a kis-nagybetu",
      q.norm_key("Film", ignore_case=False) == q.norm_key("film", ignore_case=False),
      False)
check("is_excluded mintaval", q.is_excluded(".Trash-1000", q.DEFAULT_EXCLUDES), True)
check("is_excluded rendes nev", q.is_excluded("Film.Egy.2024", q.DEFAULT_EXCLUDES),
      False)

# --------------------------------------------- ketfele ekezet-kodolas (NFC/NFD)
#
# A Samba / macOS ugyanazt az ekezetes nevet ketfelekeppen is tarolhatja. A
# nevek OSSZEHASONLITASA emiatt normalizalt alakon tortenik, a LEVAGAS viszont
# hosszal dolgozik - ha a ketto elcsuszik, a program a torrenthez tartozo
# konyvtarat is feleslegesnek latja, es letorli. Ezert kulon ellenorizzuk.

nfd_save = unicodedata.normalize("NFD", "/le toltes/Videó")
nfc_save = unicodedata.normalize("NFC", "/le toltes/Videó")
check("root_name: NFD mentesi ut, NFC tartalom",
      q.root_name({"name": "x", "save_path": nfd_save,
                   "content_path": nfc_save + "/Film.2024"}), "Film.2024")
check("root_name: NFC mentesi ut, NFD tartalom",
      q.root_name({"name": "x", "save_path": nfc_save,
                   "content_path": nfd_save + "/Film.2024"}), "Film.2024")
check("apply_maps: ketfele ekezet-kodolas is egyezik",
      q.apply_maps(nfd_save + "/Film.2024/a.mkv", [q.parse_map(nfc_save + "=/mnt/s")]),
      str(Path("/mnt/s/Film.2024/a.mkv")))
check("strip_prefix: nem illeszkedo eleje", q.strip_prefix("/a/b", "/c/"), None)
check("strip_prefix: kis-nagybetu szamit, ha kerjuk",
      q.strip_prefix("/A/b", "/a/", ignore_case=False), None)

check("apply_maps: --kis-nagy-betu eseten a megfeleltetes is figyel ra",
      q.apply_maps("/DOWNLOADS/x", [q.parse_map("/Downloads=/mnt/s")],
                   ignore_case=False), None)
check("apply_maps: alapbol viszont nem szamit",
      q.apply_maps("/DOWNLOADS/x", [q.parse_map("/Downloads=/mnt/s")]),
      str(Path("/mnt/s/x")))

# --------------------------------------------------- perjelek egysegesitese
#
# A Windows visszafele dolo perjelet hasznal, a qBittorrent elore dolot. Ha a
# ketto keveredne, a 'fa' mod egyetlen torrent-elemet sem talalna meg.

check("path_key: a ketfele perjel ugyanaz",
      q.path_key("D:\\letoltes\\Film\\"), q.path_key("d:/letoltes/film"))
check("normalize_remote: a dupla perjelet osszevonja",
      q.normalize_remote("//gep//megosztas//a/"), "//gep/megosztas/a")
win_torrent = [{"hash": "w", "name": "Film", "save_path": "D:\\letoltes",
                "download_path": "", "content_path": "D:\\letoltes\\Film"}]
win_roots, _ = q.owned_paths(win_torrent, {}, [], "D:\\letoltes")
check("owned_paths: Windows-utvonal megfeleltetes nelkul is egyezik",
      sorted(win_roots), ["d:/letoltes/film"])
# A takaritas minden bejegyzes kulcsat a szuloje kulcsabol allitja elo (ez a
# gyors ut). Ha ez barmiben elternene a teljes utvonal kulcsatol, egy
# torrenthez tartozo fajlt feleslegesnek latna a program - ezert a ketto
# egyezeset kulon ellenorizzuk, a nehez neveken is.
szulok = ["/mnt/downloads", "/mnt/downloads/", "//gep/megosztas", "/",
          "C:/letoltes", "\\\\gep\\megosztas\\rss", "/mnt/ekezetes konyvtar"]
kulonos_nevek = ["film.mkv", "Ekezetes Nev.mkv", "a\\b", "NAGY.BETU.MKV",
                 unicodedata.normalize("NFD", "arvizturo.mkv"),
                 "pont.a.vegen.", "szokoz a vegen ", "tab\tos", "emoji-x.mkv",
                 "Strasse.mkv"]
elteres = [
    (szulo, nev)
    for kis_nagy in (True, False)
    for szulo in szulok
    for nev in kulonos_nevek
    if q.gyerek_kulcs(q.path_key(szulo, kis_nagy), q.norm_key(nev, kis_nagy))
    != q.path_key(Path(szulo) / nev, kis_nagy)
]
check("gyerek_kulcs: ugyanaz, mint a teljes utvonal kulcsa", elteres, [])

check("kesz_kulcs: a .!qB vegzodest levagja",
      q.kesz_kulcs(q.norm_key("Film.mkv" + q.INCOMPLETE_SUFFIX)), "film.mkv")
check("kesz_kulcs: mast nem bant", q.kesz_kulcs(q.norm_key("Film.mkv")), "film.mkv")

# --------------------------------------------------------- WebUI kliens

bad = q.QbtClient(URL, USER, "rossz jelszo", q.Halozat(timeout=5))
try:
    bad.login()
    check("rossz jelszo", "nem dobott hibat", "QbtError")
except q.QbtError as exc:
    check_true("rossz jelszo -> QbtError", "bejelentkezes" in str(exc).lower(), exc)

client = q.QbtClient(URL, USER, PASSWORD, q.Halozat(timeout=5))
client.login()
check("app/version", client.version(), "v4.6.5")
check("torrents/info darabszam", len(client.torrents()), 3)
check("torrents/files", [f["name"] for f in client.files("aaa")],
      ["Film.Egy.2024/film.mkv", "Film.Egy.2024/film.srt"])
check("torrents/files: a nyers valasz alakja megmarad", client.files("aaa"),
      FILES["aaa"])
check("fajlnevek: csak a nevek (500x200 fajlnal 48 MB helyett 10 MB)",
      client.fajlnevek("aaa"), FAJLNEVEK["aaa"])

dead = q.QbtClient("http://127.0.0.1:1", "a", "b",
                    q.Halozat(timeout=2, probak=1))
try:
    dead.login()
    check("elerhetetlen kiszolgalo", "nem dobott hibat", "QbtError")
except q.QbtError:
    check("elerhetetlen kiszolgalo", "QbtError", "QbtError")

# ------------------------------------------ onalairt tanusitvany (https)
#
# Otthoni NAS-on a WebUI tanusitvanya szinte mindig onalairt. Ket dolgot kell
# tudni a programrol: alapbol ELLENORZI a tanusitvanyt (kulonben a "biztonsagos"
# kapcsolat semmit nem erne), es a kulon keresre (--nem-biztonsagos-tls, illetve
# a feluleten a jelolonegyzet) valoban atengedi.
#
# A tanusitvanyt a teszt keszitteti el az opensslel: igy nincs a repoban
# privat kulcs, es nincs lejaro fixture sem. Ahol nincs openssl, a szakasz
# kimarad - a gepet nem minositjuk.

tls_tmp = Path(tempfile.mkdtemp(prefix="qbt-tls-teszt-"))
tanusitvany, kulcs = tls_tmp / "cert.pem", tls_tmp / "kulcs.pem"
try:
    van_openssl = subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-keyout", str(kulcs),
         "-out", str(tanusitvany), "-days", "2", "-nodes", "-subj",
         "/CN=localhost"],
        capture_output=True, check=False).returncode == 0
except OSError:  # pragma: no cover - openssl nelkuli gep
    van_openssl = False

if not van_openssl:  # pragma: no cover - openssl nelkuli gep
    print("FIGYELEM: nincs openssl, a https-szakasz kimarad")
else:
    class TlsKezelo(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # a BaseHTTPRequestHandler adta nev
            valasz = b"v4.6.5"
            self.send_response(200)
            self.send_header("Content-Length", str(len(valasz)))
            self.end_headers()
            self.wfile.write(valasz)

        def log_message(self, *_a):
            pass

    tls_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls_ctx.load_cert_chain(str(tanusitvany), str(kulcs))
    tls_kiszolgalo = http.server.ThreadingHTTPServer(("127.0.0.1", 0), TlsKezelo)
    tls_kiszolgalo.socket = tls_ctx.wrap_socket(tls_kiszolgalo.socket,
                                                server_side=True)
    threading.Thread(target=tls_kiszolgalo.serve_forever, daemon=True).start()
    tls_url = f"https://127.0.0.1:{tls_kiszolgalo.server_address[1]}"

    szigoru = q.QbtClient(tls_url, "", "", q.Halozat(timeout=5, probak=1))
    try:
        szigoru.version()
        check("onalairt tanusitvany: alapbol elutasitja", "atengedte", "QbtError")
    except q.QbtError as exc:
        check_true("onalairt tanusitvany: alapbol elutasitja",
                   "certificate" in str(exc).lower(), exc)

    engedekeny = q.QbtClient(tls_url, "", "",
                             q.Halozat(timeout=5, probak=1, insecure=True))
    check("kulon keresre viszont atengedi", engedekeny.version(), "v4.6.5")
    tls_kiszolgalo.shutdown()

shutil.rmtree(str(tls_tmp), ignore_errors=True)

# --------------------------------------------- hibatures: ujraprobalkozas
#
# Egy atmeneti hiba (a NAS eppen ebred, a WebUI ujraindul, a halozat akad) ne
# buktassa el az egesz takaritast.

viselkedes = Viselkedes()
URL2, server2 = start_server(viselkedes=viselkedes)
kliens2 = q.QbtClient(URL2, USER, PASSWORD, q.Halozat(timeout=5, probak=3))
kliens2.login()

viselkedes.atmeneti_hibak = 2
check("ket atmeneti hiba (503) utan is megjon a valasz",
      kliens2.version(), "v4.6.5")
check("mindket hibat elhasznalta", viselkedes.atmeneti_hibak, 0)

viselkedes.atmeneti_hibak = 5
try:
    kliens2.version()
    check("ha vegig hibas, feladja", "nem dobott hibat", "QbtError")
except q.QbtError as exc:
    check_true("ha vegig hibas, feladja", "probalkozas utan" in str(exc), exc)
viselkedes.atmeneti_hibak = 0

egy_probas = q.QbtClient(URL2, USER, PASSWORD, q.Halozat(timeout=5, probak=1))
egy_probas.login()
viselkedes.atmeneti_hibak = 1
try:
    egy_probas.version()
    check("--probak 1: nincs ujraprobalkozas", "nem dobott hibat", "QbtError")
except q.QbtError:
    check("--probak 1: nincs ujraprobalkozas", "QbtError", "QbtError")
viselkedes.atmeneti_hibak = 0


def hiba_fejleccel(ertek):
    fejlec = email.message.Message()
    if ertek is not None:
        fejlec["Retry-After"] = ertek
    return urllib.error.HTTPError(URL2, 503, "hiba", fejlec, None)


check("Retry-After: az erteket elfogadja",
      q.QbtClient._varakozas(hiba_fejleccel("2"), 0), 2.0)
check("Retry-After: a tulzast levagja",
      q.QbtClient._varakozas(hiba_fejleccel("3600"), 0), float(q.MAX_RETRY_AFTER))
check("Retry-After nelkul duplazodo varakozas",
      q.QbtClient._varakozas(hiba_fejleccel(None), 1), q.PROBA_SZUNET * 2)
check("datum alaku Retry-After sem zavarja meg",
      q.QbtClient._varakozas(hiba_fejleccel("Wed, 21 Oct 2026 07:28:00 GMT"), 0),
      q.PROBA_SZUNET)

# --- lejart munkamenet: ujra bejelentkezik, nem all le
belepesek = viselkedes.belepesek
viselkedes.lejart_munkamenet = 1
check("lejart munkamenet utan is megvannak a torrentek",
      len(kliens2.torrents()), 3)
check("mert kozben ujra bejelentkezett", viselkedes.belepesek, belepesek + 1)

# --- qBittorrent 5.2+: a sikeres belepes ures valasz (204), a hibas 401
viselkedes.uj_belepes = True
uj_kliens = q.QbtClient(URL2, USER, PASSWORD, q.Halozat(timeout=5))
try:
    uj_kliens.login()
    check("5.2+: az ures valasz is sikeres belepes",
          len(uj_kliens.torrents()), 3)
except q.QbtError as exc:
    check("5.2+: az ures valasz is sikeres belepes", str(exc), "nincs hiba")
try:
    q.QbtClient(URL2, USER, "rossz", q.Halozat(timeout=5)).login()
    check("5.2+: a hibas jelszot felismeri", "nem dobott hibat", "QbtError")
except q.QbtError as exc:
    check_true("5.2+: a hibas jelszot felismeri", "jelszot" in str(exc), exc)
viselkedes.uj_belepes = False

# --- felbeszakadt valasz: nem kezeletlen kivetel, hanem ujraprobalkozas
viselkedes.csonka_valaszok = 1
check("felbeszakadt valasz utan ujraprobalja", len(kliens2.torrents()), 3)
viselkedes.csonka_valaszok = 99
try:
    q.QbtClient(URL2, "", "", q.Halozat(timeout=5, probak=1)).version()
    check("vegig felbeszakado valasz: ertheto hiba", "nem dobott hibat",
          "QbtError")
except q.QbtError:
    check("vegig felbeszakado valasz: ertheto hiba", "QbtError", "QbtError")
viselkedes.csonka_valaszok = 0

# --- elgepelt cim: beallitasi hiba (2-es kilepesi kod), nem halozati
for rossz_cim in ("http://nas:port", "http://[::1", "http://na s:80"):
    try:
        q.QbtClient(rossz_cim).version()
        check(f"hibas cim: {rossz_cim}", "nem dobott hibat", "BeallitasHiba")
    except q.BeallitasHiba:
        check(f"hibas cim: {rossz_cim}", "BeallitasHiba", "BeallitasHiba")

# --- fajllistak parhuzamos lekerese
viselkedes.keses = 0.15
hashek = [f"h{i}" for i in range(8)]
kezdet = time.monotonic()
eredmeny = kliens2.files_many(hashek)
egyutt = time.monotonic() - kezdet
check("minden torrenthez van valasz", sorted(eredmeny), sorted(hashek))
check_true("valoban parhuzamosan kerdez", viselkedes.egyszerre_csucs > 1,
           f"csucs={viselkedes.egyszerre_csucs}")
check_true("igy toredek ido alatt kesz",
           egyutt < len(hashek) * viselkedes.keses / 2,
           f"{egyutt:.2f} mp, sorban {len(hashek) * viselkedes.keses:.2f} mp lenne")

haladas = []
kliens2.files_many(["aaa", "bbb"], on_progress=lambda k, o: haladas.append((k, o)))
check("a haladasrol jelez", haladas, [(1, 2), (2, 2)])

try:
    kliens2.files_many(hashek, megszakitva=lambda: True)
    check("megszakitas a fajllista-lekeres kozben", "nem allt le", "Megszakitva")
except q.Megszakitva:
    check("megszakitas a fajllista-lekeres kozben", "Megszakitva", "Megszakitva")
viselkedes.keses = 0.0

check("ures lista eseten hivas sincs", kliens2.files_many([]), {})

# --- ujrabelepes: egyszerre erkezo szalak kozul csak egy lepjen be
belepo = q.QbtClient(URL2, USER, PASSWORD, q.Halozat(timeout=5))
belepo.login()
hivasok = []
tovabb = threading.Event()


def lassu_login():
    """Az elso szal bent ragad a belepesben, amig a tobbi be nem all a zarra."""
    hivasok.append(1)
    tovabb.wait(3)


belepo.login = lassu_login
elso = threading.Thread(target=belepo._ujra_belep)
elso.start()
while not hivasok:
    time.sleep(0.01)
tobbi = [threading.Thread(target=belepo._ujra_belep) for _ in range(3)]
for szal in tobbi:
    szal.start()
time.sleep(0.15)   # allitsuk be oket a zarra
tovabb.set()
for szal in (elso, *tobbi):
    szal.join(3)
check("egyszerre erkezo szalak kozul csak egy lep be ujra", len(hivasok), 1)

# --- a varakozas is megszakithato
megszakito_kliens = q.QbtClient(URL2, USER, PASSWORD,
                                q.Halozat(timeout=5, probak=4))
megszakito_kliens.megszakitva = lambda: True
viselkedes.atmeneti_hibak = 4
kezdet = time.monotonic()
try:
    megszakito_kliens.version()
    check("az ujraprobalkozas varakozasa megszakithato", "nem allt le",
          "Megszakitva")
except q.Megszakitva:
    check("az ujraprobalkozas varakozasa megszakithato", "Megszakitva",
          "Megszakitva")
eltelt = time.monotonic() - kezdet
check_true("es nem varja vegig a szunetet", eltelt < 0.5, f"{eltelt:.2f} mp")
viselkedes.atmeneti_hibak = 0
megszakito_kliens.megszakitva = None
check("megszakitas nelkul viszont vegigvar",
      megszakito_kliens._var(0.05), None)
check("es a hivas is lefut", megszakito_kliens.version(), "v4.6.5")

server2.shutdown()

# ------------------------------------------------------- proba-konyvtarfa

def names_of(cands, base):
    return sorted(str(Path(c.path).relative_to(base)).replace("\\", "/")
                  for c in cands)


def T(protected=(), on_warn=None, **kw):
    """Egy atnezesi terv a tesztekhez: a Beallitas mezoi kulcsszokent johetnek."""
    return q._Terv.keszit(q.Beallitas(**kw), protected, q.Figyelo(on_warn=on_warn))


tmp = Path(tempfile.mkdtemp(prefix="qbt-teszt-"))
share, rss = build_tree(tmp)

# --- 'felso' mod: nevek alapjan, a ket konyvtar vedi egymast
names = q.owned_names(TORRENTS)
cands = q.plan_toplevel(share, names, T(protected=[rss]))
check("felso mod: mit torolne (downloads)", names_of(cands, share),
      ["Regi.Film.2011", "arvalt.mkv"])
check("felso mod: az rss alkonyvtar vedve van",
      any(Path(c.path).name == "rss" for c in cands), False)
check("felso mod: @eaDir vedve van",
      any(Path(c.path).name == "@eaDir" for c in cands), False)
check("felso mod: a Regi.Film.2011 merete",
      [c.size for c in cands if Path(c.path).name == "Regi.Film.2011"], [4096])

cands_rss = q.plan_toplevel(rss, names, T(protected=[share]))
check("felso mod: mit torolne (rss)", names_of(cands_rss, rss), ["tavalyi.mkv"])

# --- vedelem az rss nelkul: latszik, hogy tenyleg kellett a masodik konyvtar
cands_veszely = q.plan_toplevel(share, names, T())
check("vedelem nelkul az rss is aldozat lenne",
      "rss" in names_of(cands_veszely, share), True)

# --- a teljes terv viszont a torrentek mentesi utjanak neveit is ismeri
check("mentesi ut nevei", q.mentesi_ut_nevek(TORRENTS), {"downloads", "rss"})
check("felsorolatlan mentesi konyvtar: az elo torrentek mappaja megmarad",
      names_of(q.plan_all(TORRENTS, {}, [share]), share),
      ["Regi.Film.2011", "arvalt.mkv"])
check("torrent nelkuli almappat viszont tovabbra is csak a felsorolas ved",
      "rss" in names_of(q.plan_all(TORRENTS[:2], {}, [share]), share), True)

# --- .<azonosito>.parts: a reszlegesen letoltott torrentek segedfajlja
V2 = "f" * 64
reszleges = [*TORRENTS, {"hash": "ddd", "infohash_v1": "", "infohash_v2": V2,
                         "name": "Reszleges", "save_path": "/downloads",
                         "content_path": "/downloads/Reszleges"}]
for nev in (".aaa.parts", f".{V2[:40]}.parts", ".nincsmar.parts"):
    (share / nev).write_bytes(b"p" * 8)
for mod in (q.Mod.FELSO, q.Mod.FA):
    check(f"{mod} mod: csak a gazdatlan .parts felesleges",
          [n for n in names_of(q.plan_all(
              reszleges, {}, [share, rss],
              q.Beallitas(mode=mod, maps=(("/downloads", str(share)),))),
              share) if n.endswith(".parts")], [".nincsmar.parts"])
for ut in share.glob(".*.parts"):
    ut.unlink()

# --- felkesz torrent kulon letoltesi konyvtarban (download_path)
#
# A content_path ilyenkor a letoltesi konyvtarba mutat. Korabban a gyoker-nevet
# csak a mentesi konyvtarhoz kepest kerestuk, ezert az eppen toltodo mappa
# (illetve a gyoker nelkuli torrent osszes fajlja) torlendonek latszott.
felkesz_kvt = Path(tempfile.mkdtemp(prefix="qbt-felkesz-"))
(felkesz_kvt / "Mappa").mkdir()
(felkesz_kvt / "Mappa" / "film.mkv.!qB").write_bytes(b"m")
(felkesz_kvt / "a.mkv.!qB").write_bytes(b"a")
(felkesz_kvt / "b.mkv").write_bytes(b"b")
(felkesz_kvt / "szemet.mkv").write_bytes(b"x")
felkeszek = [
    # egyetlen fajl egy mappaban: a content_path magara a fajlra mutat
    {"hash": "f1", "name": "film", "save_path": "/kesz",
     "download_path": str(felkesz_kvt),
     "content_path": str(felkesz_kvt / "Mappa" / "film.mkv")},
    # tobb fajl, gyoker-konyvtar nelkul: a content_path a letoltesi konyvtar
    {"hash": "f2", "name": "ket fajl", "save_path": "/kesz",
     "download_path": str(felkesz_kvt), "content_path": str(felkesz_kvt)}]
check("felkesz egyfajlos torrent gyokere a mappaja",
      q.root_name(felkeszek[0]), "Mappa")
check("felkesz gyokertelen torrenthez fajllista kell",
      q.kell_fajllista(felkeszek, [felkesz_kvt], q.Beallitas(), False), ["f2"])
for mod in (q.Mod.FELSO, q.Mod.FA):
    check(f"{mod} mod: az eppen toltodo fajlokhoz nem nyul",
          names_of(q.plan_all(felkeszek, {"f2": ["a.mkv", "b.mkv"]},
                              [felkesz_kvt], q.Beallitas(mode=mod)),
                   felkesz_kvt), ["szemet.mkv"])
shutil.rmtree(felkesz_kvt)

check("egymasba agyazott letoltesi konyvtar: a pontosabb ut nyer",
      q.root_name({"name": "x", "save_path": "/downloads",
                   "download_path": "/downloads/incomplete",
                   "content_path": "/downloads/incomplete/Film"}), "Film")
check("athelyezes alatt allo torrent: nem talalgat",
      q.root_name({"name": "x", "save_path": "/a", "download_path": "/b",
                   "content_path": "/c/valami"}), "")

# --- kis/nagybetu: a Samba maskepp irhatja
big = Path(tmp) / "downloads" / "FILM.EGY.2024"
check("kis-nagybetu: azonos nevet megtart",
      q.norm_key("FILM.EGY.2024") in names, True)

# --- 'fa' mod utvonal-megfeleltetessel, fajllista nelkul
share_maps = [("/downloads", str(share)), ("/downloads/rss", str(rss))]
roots, dirs = q.owned_paths(TORRENTS, {}, share_maps, share)
cands = q.plan_tree(share, roots, dirs, T(protected=[rss]))
check("fa mod: mit torolne", names_of(cands, share),
      ["Regi.Film.2011", "arvalt.mkv"])
check("fa mod: a torrent sajat konyvtaraban nem turkal",
      any("Film.Egy.2024" in str(c.path) for c in cands), False)

# --- 'fa' mod pontos (fajlonkenti) osszehasonlitassal
roots, dirs = q.owned_paths(TORRENTS, FAJLNEVEK, share_maps, share)
cands = q.plan_tree(share, roots, dirs, T(protected=[rss]))
check("pontos mod: az idegen fajl is felesleges", names_of(cands, share),
      ["Film.Egy.2024/mintakep.jpg", "Regi.Film.2011", "arvalt.mkv"])

# --- rossz utvonal-megfeleltetes: nem talal semmit (a program ilyenkor leall)
roots, dirs = q.owned_paths(TORRENTS, {}, [("/valami/mas", str(share))], share)
check("rossz megfeleltetes -> ures halmaz", len(roots), 0)

# --- felkesz (.!qB) fajlok: a qBittorrent ezt biggyeszti a vegere
felkesz = share / "Sorozat S01" / ("e03.mkv" + q.INCOMPLETE_SUFFIX)
felkesz.write_bytes(b"k" * 16)
felkesz_gyoker = share / ("Uj.Film.2025" + q.INCOMPLETE_SUFFIX)
felkesz_gyoker.write_bytes(b"u" * 16)
felkesz_tor = [*TORRENTS, {"hash": "ddd", "name": "Uj.Film.2025",
                           "save_path": "/downloads", "download_path": "",
                           "content_path": "/downloads/Uj.Film.2025"}]

nevek_felkesz = q.owned_names(felkesz_tor)
cands = q.plan_toplevel(share, nevek_felkesz, T(protected=[rss]))
check("felso mod: a felkesz (.!qB) gyokeret megtartja",
      any(Path(c.path).name == felkesz_gyoker.name for c in cands), False)

felkesz_maps = [("/downloads", str(share)), ("/downloads/rss", str(rss))]
felkesz_fajlok = {**FAJLNEVEK, "bbb": ["Sorozat S01/e01.mkv",
                                       "Sorozat S01/e02.mkv",
                                       "Sorozat S01/e03.mkv"]}
r_f, d_f = q.owned_paths(felkesz_tor, felkesz_fajlok, felkesz_maps, share)
cands = q.plan_tree(share, r_f, d_f, T(protected=[rss]))
check("fa+pontos mod: a felkesz fajlt is megtartja",
      any(q.INCOMPLETE_SUFFIX in str(c.path) for c in cands), False)
felkesz.unlink()
felkesz_gyoker.unlink()

# --- a program sajat mappaja: sosem felesleges elem
#
# Van, aki a takaritot magaba a letoltesi konyvtarba teszi ki. A mappaja
# egyetlen torrenthez sem tartozik, tehat "feleslegesnek" latszana - pedig
# eppen az a program (a beallitasaival, a naplojaval, a .venv-jevel).

sajat = share / "qbittorrent_clean"
sajat.mkdir()
(sajat / "qbt_cleanup.py").write_bytes(b"")
regi_program = q.PROGRAM_KONYVTAR
q.PROGRAM_KONYVTAR = sajat
sajat_terv = q._Terv.keszit(q.Beallitas(), [rss], q.Figyelo())
sajat_jeloltek = q.plan_toplevel(share, names, sajat_terv)
check("a program sajat mappajat nem ajanlja torlesre",
      [c for c in sajat_jeloltek if c.path.name == "qbittorrent_clean"], [])
q.PROGRAM_KONYVTAR = regi_program
sajat_terv = q._Terv.keszit(q.Beallitas(), [rss], q.Figyelo())
check("mashonnan futtatva viszont felesleges elem",
      [c.path.name for c in q.plan_toplevel(share, names, sajat_terv)
       if c.path.name == "qbittorrent_clean"], ["qbittorrent_clean"])
shutil.rmtree(sajat)

# --- melyebben fekvo vedett mappa: a szuloje sem torolheto egeszben
#
# Ha a masik vizsgalt konyvtar (vagy a kuka, vagy a program mappaja) nem
# kozvetlenul a vizsgalt konyvtarban van, hanem egy szinttel lejjebb
# (downloads/x/rss), akkor az "x" egyetlen torrenthez sem tartozik. Korabban
# ezt egeszben torlendonek latta a program - es vele a vedett mappat is.
melyen = Path(tempfile.mkdtemp(prefix="qbt-melyen-"))
(melyen / "tor1").mkdir()
(melyen / "x" / "rss").mkdir(parents=True)
(melyen / "x" / "rss" / "film.mkv").write_bytes(b"f")
(melyen / "x" / "kuka").mkdir()
(melyen / "x" / "idegen.txt").write_bytes(b"i")
melyen_tor = [{"hash": "m1", "name": "tor1", "save_path": str(melyen),
               "content_path": str(melyen / "tor1")}]
for mod in (q.Mod.FELSO, q.Mod.FA):
    jeloltek = q.plan_all(
        melyen_tor, {}, [melyen, melyen / "x" / "rss"],
        q.Beallitas(mode=mod, extra_protected=(melyen / "x" / "kuka",),
                    allow_empty=True))
    nevek_m = names_of(jeloltek, melyen)
    check(f"{mod} mod: a vedett mappa szulojet nem torli egeszben",
          "x" in nevek_m, False)
    check(f"{mod} mod: a vedett mappak tartalma megmarad",
          [n for n in nevek_m if n.startswith("x/kuka")], [])
    check(f"{mod} mod: a beagyazott konyvtar sajat talalata megvan",
          "x/rss/film.mkv" in nevek_m, True)
check("fa mod: a szulo idegen fajljat viszont megtalalja",
      "x/idegen.txt" in names_of(q.plan_all(
          melyen_tor, {}, [melyen, melyen / "x" / "rss"],
          q.Beallitas(mode=q.Mod.FA, allow_empty=True)), melyen), True)
shutil.rmtree(melyen)

# --- min-kor: a frissen modositott elemet meghagyja
cands = q.plan_toplevel(share, names, T(protected=[rss], min_age_days=1))
check("min-kor 1 nap: a friss elemeket meghagyja", names_of(cands, share), [])

# A konyvtar sajat ideje nem mutatja, ha MELYEBBEN valtozott benne valami.
regi_ido = time.time() - 30 * q.NAP_MP
regi_mappa = Path(tempfile.mkdtemp(prefix="qbt-kor-"))
(regi_mappa / "Sajat" / "2024").mkdir(parents=True)
(regi_mappa / "Sajat" / "2024" / "uj.mkv").write_bytes(b"u")
(regi_mappa / "Regi").mkdir()
(regi_mappa / "Regi" / "regi.mkv").write_bytes(b"r")
for ut in (regi_mappa / "Sajat" / "2024", regi_mappa / "Sajat",
           regi_mappa / "Regi" / "regi.mkv", regi_mappa / "Regi"):
    os.utime(ut, (regi_ido, regi_ido))
check("min-kor: a melyebben levo friss fajl is megved",
      names_of(q.plan_toplevel(regi_mappa, set(), T(min_age_days=7)),
               regi_mappa), ["Regi"])
check("min-kor: a 'fa' modban is",
      names_of(q.plan_tree(regi_mappa, set(), set(), T(min_age_days=7)),
               regi_mappa), ["Regi"])
check("min-kor nelkul mindketto felesleges",
      names_of(q.plan_toplevel(regi_mappa, set(), T()), regi_mappa),
      ["Regi", "Sajat"])
shutil.rmtree(regi_mappa)

# --- melyen agazo fa: a bejaras nem lehet rekurziv (RecursionError)
#
# A rekurzios korlatot ideiglenesen lejjebb vesszuk, kulonben a probahoz olyan
# melyen kellene konyvtarat gyartani, amit a fajlrendszer mar nem is birna
# (a teljes utvonal hossza korlatos).


def verem_melyseg():
    melyseg, keret = 0, sys._getframe()
    while keret is not None:
        melyseg += 1
        keret = keret.f_back
    return melyseg


melyfa = Path(tmp) / "melyfa"
kurzor = melyfa
for i in range(250):
    kurzor = kurzor / f"m{i:03d}"
kurzor.mkdir(parents=True)
(kurzor / "legalul.mkv").write_bytes(b"m" * 8)
melyfa_dirs = {q.path_key(p) for p in [kurzor, *kurzor.parents]}
regi_korlat = sys.getrecursionlimit()
sys.setrecursionlimit(verem_melyseg() + 120)  # keveseb, mint a fa melysege
try:
    melyfa_cands = q.plan_tree(melyfa, set(), melyfa_dirs, T())
    check("melyen agazo fat is bejar (nem rekurziv)",
          [Path(c.path).name for c in melyfa_cands], ["legalul.mkv"])
except RecursionError:
    check("melyen agazo fat is bejar (nem rekurziv)", "RecursionError",
          "nincs hiba")
finally:
    sys.setrecursionlimit(regi_korlat)
shutil.rmtree(str(melyfa))

# --- olvashatatlan alkonyvtar: azt az agat kihagyja, de nem all le
#
# A tesztet rootkent futtatva a jogosultsag nem korlatoz, ezert magat az
# os.scandir hivast csereljuk le arra a konyvtarra.
melyebb = share / "Film.Egy.2024"
tiltott_kulcs = q.path_key(melyebb)
eredeti_scandir = os.scandir


def tiltakozo_scandir(ut):
    if q.path_key(str(ut)) == tiltott_kulcs:
        raise PermissionError(13, "Hozzaferes megtagadva")
    return eredeti_scandir(ut)


share_maps2 = [("/downloads", str(share)), ("/downloads/rss", str(rss))]
roots2, dirs2 = q.owned_paths(TORRENTS, FAJLNEVEK, share_maps2, share)
os.scandir = tiltakozo_scandir
try:
    gondok = []
    cands = q.plan_tree(share, roots2, dirs2,
                        T(protected=[rss], on_warn=gondok.append))
    check("olvashatatlan alkonyvtar: a tobbi resz elkeszul",
          names_of(cands, share), ["Regi.Film.2011", "arvalt.mkv"])
    check("es szol rola", len(gondok), 1)
    check_true("a hibauzenetben ott a konyvtar",
               gondok and "Film.Egy.2024" in gondok[0], gondok)
    check_true("a tiltott konyvtar tartalma nem lett torlesre jelolve",
               all("Film.Egy.2024" not in str(c.path) for c in cands))
finally:
    os.scandir = eredeti_scandir

# magat a vizsgalt konyvtarat viszont tudnunk kell olvasni
tiltott_kulcs = q.path_key(share)
os.scandir = tiltakozo_scandir
try:
    q.plan_tree(share, roots2, dirs2, T())
    check("a vizsgalt konyvtar olvasasi hibaja megallit", "nem dobott hibat",
          "QbtError")
except q.QbtError:
    check("a vizsgalt konyvtar olvasasi hibaja megallit", "QbtError", "QbtError")
finally:
    os.scandir = eredeti_scandir

# --- force_remove: a konyvtarbol nem veheti el a belepesi (x) jogot, kulonben
#     a masodik torlesi probalkozas is elszallna
zart = Path(tmp) / "zart"
zart.mkdir()
(zart / "benne.txt").write_bytes(b"x")
os.chmod(str(zart), 0o500)
q.force_remove(lambda _p: None, str(zart))
check("force_remove: a konyvtar bejarhato marad",
      bool(stat.S_IMODE(os.stat(str(zart)).st_mode) & stat.S_IXUSR), True)
check("force_remove: es irhato is lett",
      bool(stat.S_IMODE(os.stat(str(zart)).st_mode) & stat.S_IWUSR), True)
shutil.rmtree(str(zart))

# --- olvashatatlan alkonyvtar a torolt konyvtarban
#
# Az shutil ilyenkor nem a torles, hanem az os.open() / os.scandir() hibajat
# jelzi. Az os.open()-t az utvonallal ujrahivva TypeError lett, ami az egesz
# takaritast megallitotta a felenel. A teszt rootkent is fut, ezert a hibat
# magunk idezzuk elo: az elso megnyitas "nem sikerul".
zart = Path(tmp) / "zart2"
(zart / "Subs").mkdir(parents=True)
(zart / "Subs" / "a.srt").write_bytes(b"x")
for hivas in (os.open, os.scandir, os.lstat):
    (zart / "Subs").mkdir(exist_ok=True)
    q.force_remove(hivas, str(zart / "Subs"),
                   PermissionError(13, "Hozzaferes megtagadva"))
    check(f"force_remove: {hivas.__name__} hibaja utan az agat ujrakezdi",
          (zart / "Subs").exists(), False)
check("force_remove: a mar eltunt elem nem hiba",
      q.force_remove(os.rmdir, str(zart / "Subs")), None)
celpont = zart / "celpont.txt"
celpont.write_bytes(b"c")
os.chmod(celpont, 0o400)
(zart / "link").symlink_to(celpont)
q.force_remove(os.unlink, str(zart / "link"))
check("force_remove: link torlesekor a cel jogai nem valtoznak",
      stat.S_IMODE(celpont.stat().st_mode), 0o400)
shutil.rmtree(str(zart))

# amit a torles hiba nelkul megis otthagyott, az nem "torolve"
maradek = Path(tmp) / "maradek"
maradek.mkdir()
eredeti_rmtree = q.rmtree
q.rmtree = lambda _ut: None
check("remove_entry: a megmaradt elemet nem jelenti toroltnek",
      q.remove_entry(q.Candidate(maradek, True, 0), tmp)[0], False)
q.rmtree = eredeti_rmtree
maradek.rmdir()

check("owner_target: ures konyvtarlista sem szall el",
      q.owner_target(Path("/a/b/c.mkv"), []), Path("/a/b"))
check("owner_target: a legkulso konyvtart valasztja",
      q.owner_target(Path("/a/b/c.mkv"), [Path("/a/b"), Path("/a")]), Path("/a"))

# --- gyoker-konyvtar nelkuli torrent (a "ne hozzon letre almappat" elrendezes)
#
# A qBittorrent ilyenkor a content_path mezoben MAGAT a mentesi konyvtarat
# kuldi (TorrentImpl::contentPath). Korabban ebbol a mentesi konyvtar neve
# latszott "gyoker-nevnek", a torrent sajat fajljai pedig feleslegesnek - a
# program letorolte volna a seedelt fajlokat.

gyokertelen = {"hash": "ggg", "name": "Ket.Fajl.Csomag",
               "save_path": "/downloads", "download_path": "",
               "content_path": "/downloads"}
check("gyokertelen torrent: nincs gyoker-neve", q.root_name(gyokertelen), "")
check("es a program eszreveszi", q.gyokertelen_torrentek([gyokertelen, *TORRENTS]),
      ["ggg"])
check("a rendes torrenteknek van gyoker-neve",
      q.gyokertelen_torrentek(TORRENTS), [])
check("fajllista nelkul semmit nem tud rola",
      q.owned_names([gyokertelen]), set())
check("a fajllistabol viszont a legfelso szintu neveket veszi",
      q.owned_names([gyokertelen], {"ggg": ["a.mkv", "Sub/b.srt"]}),
      {"a.mkv", "sub"})
check("a fajllista a 'felso' modban is kell hozza",
      q.kell_fajllista([gyokertelen, *TORRENTS], [share], q.Beallitas(), False),
      ["ggg"])

# ha a fajllista hianyzik, a program nem talalgat, hanem leall
try:
    q.plan_all([gyokertelen], {}, [share], q.Beallitas())
    check("fajllista nelkul biztonsagi fek", "nem allt le", "SafetyStop")
except q.SafetyStop as exc:
    check_true("fajllista nelkul biztonsagi fek",
               "gyoker-konyvtara" in str(exc), exc)

# fajllistaval viszont pontosan tudja, mit kell megtartania
gyoker_konyvtar = Path(tmp) / "gyokertelen"
gyoker_konyvtar.mkdir()
(gyoker_konyvtar / "a.mkv").write_bytes(b"a" * 8)
(gyoker_konyvtar / "b.mkv").write_bytes(b"b" * 8)
(gyoker_konyvtar / "szemet.mkv").write_bytes(b"x" * 8)
g_torrent = {"hash": "ggg", "name": "Ket.Fajl.Csomag",
             "save_path": str(gyoker_konyvtar), "download_path": "",
             "content_path": str(gyoker_konyvtar)}
g_fajlok = {"ggg": ["a.mkv", "b.mkv"]}
jeloltek = q.plan_all([g_torrent], g_fajlok, [gyoker_konyvtar], q.Beallitas())
check("felso mod: csak a valoban felesleges elem marad",
      [c.path.name for c in jeloltek], ["szemet.mkv"])
jeloltek = q.plan_all([g_torrent], g_fajlok, [gyoker_konyvtar],
                      q.Beallitas(mode=q.Mod.FA))
check("fa mod: ugyanez",
      [c.path.name for c in jeloltek], ["szemet.mkv"])
shutil.rmtree(str(gyoker_konyvtar))

# --- megszakitas: ket elem kozott all meg, nem a felenel
megszakito = q.Figyelo(megszakitva=lambda: True)
try:
    q.plan_toplevel(share, names, q._Terv.keszit(q.Beallitas(), [], megszakito))
    check("felso mod: megszakithato", "nem allt le", "Megszakitva")
except q.Megszakitva:
    check("felso mod: megszakithato", "Megszakitva", "Megszakitva")

# a fa modban ritkabban (JELZES_ELEMENKENT) nezzuk: sok elem kell hozza
sokfa = Path(tmp) / "sokfa"
sokfa.mkdir()
for i in range(q.JELZES_ELEMENKENT + 5):
    (sokfa / f"f{i:05d}.mkv").write_bytes(b"s")
try:
    q.plan_tree(sokfa, set(), set(),
                q._Terv.keszit(q.Beallitas(), [], megszakito))
    check("fa mod: megszakithato", "nem allt le", "Megszakitva")
except q.Megszakitva:
    check("fa mod: megszakithato", "Megszakitva", "Megszakitva")

haladas = []
q.plan_tree(sokfa, set(), set(), q._Terv.keszit(
    q.Beallitas(), [], q.Figyelo(on_progress=haladas.append)))
check_true("fa mod: kozben jelez a haladasrol", haladas, haladas)
shutil.rmtree(str(sokfa))

# --- erintett_torrentek: csak azokhoz kell fajllista, amik ide esnek
tavoli = [*TORRENTS, {"hash": "zzz", "name": "Mashol",
                      "save_path": "/media/egyeb", "download_path": "",
                      "content_path": "/media/egyeb/Mashol"}]
b_fa = q.Beallitas(mode=q.Mod.FA, maps=(("/downloads", str(share)),
                                        ("/downloads/rss", str(rss))))
check("erintett_torrentek: a mas konyvtarban levot kihagyja",
      q.erintett_torrentek(tavoli, [share, rss], b_fa), ["aaa", "bbb", "ccc"])
check("erintett_torrentek: csak az rss-t vizsgalva is megvan a szuloje",
      q.erintett_torrentek(TORRENTS, [rss], b_fa), ["aaa", "bbb", "ccc"])
check("erintett_torrentek: megfeleltetes nelkul sincs talalat mashol",
      q.erintett_torrentek(tavoli, [share], q.Beallitas(mode=q.Mod.FA)), [])

# --- csere_ujraprobalva: a Windows pillanatnyi zarolasat kivarja
forras = Path(tmp) / "uj.json"
cel = Path(tmp) / "regi.json"
forras.write_text("uj", encoding="utf-8")
cel.write_text("regi", encoding="utf-8")
eredeti_replace = os.replace
zarolas = [2]  # az elso ket probalkozas elszall


def akadozo_replace(a, b, **kw):
    if zarolas[0] > 0:
        zarolas[0] -= 1
        raise PermissionError(32, "A fajlt mas hasznalja")
    return eredeti_replace(a, b, **kw)


os.replace = akadozo_replace
try:
    q.csere_ujraprobalva(forras, cel, probak=5)
    check("csere: a zarolas utan sikerul", cel.read_text(encoding="utf-8"), "uj")
    zarolas[0] = 99
    forras.write_text("megujabb", encoding="utf-8")
    try:
        q.csere_ujraprobalva(forras, cel, probak=2)
        check("csere: vegleges zarolasnal hibat dob", "nem dobott",
              "PermissionError")
    except PermissionError:
        check("csere: vegleges zarolasnal hibat dob", "PermissionError",
              "PermissionError")
finally:
    os.replace = eredeti_replace

shutil.rmtree(str(tmp))

# ----------------------------------------------------- teljes futas (main)

def run_main(argv):
    out = io.StringIO()
    old_out, old_err = sys.stdout, sys.stderr
    sys.stdout = sys.stderr = out
    try:
        code = q.main(argv)
    finally:
        sys.stdout, sys.stderr = old_out, old_err
    return code, out.getvalue()


tmp = Path(tempfile.mkdtemp(prefix="qbt-teszt-"))
share, rss = build_tree(tmp)
base = ["--url", URL, "--user", USER, "--password", PASSWORD,
        "--konyvtar", str(share), "--konyvtar", str(rss)]

code, out = run_main(base)
check("main: proba futas visszateresi ertek", code, 0)
check_true("main: kiirja, hogy semmit nem torolt", "csak proba" in out, out)
check_true("main: felsorolja a felesleges elemeket",
           "Regi.Film.2011" in out and "tavalyi.mkv" in out, out)
check("main: proba futas nem torolt", (share / "Regi.Film.2011").exists(), True)

code, out = run_main(base + ["--torol", "--igen", "--max-torles", "1"])
check("main: max-torles hatar leallit", code, 2)
check("main: a hatar miatt nem torolt", (share / "arvalt.mkv").exists(), True)

code, out = run_main(base + ["--torol"])
check("main: --igen nelkul, nem interaktivan leall", code, 2)
check("main: es nem torolt", (share / "arvalt.mkv").exists(), True)

# kukaba mozgatas - a kuka most szandekosan a vizsgalt konyvtaron belul van,
# igy az is kiderul, hogy sajat magat nem eszi meg
kuka = share / ".kuka"
code, out = run_main(base + ["--torol", "--igen", "--kuka", str(kuka)])
check("main: kukas futas", code, 0)
check("main: az elem elkerult", (share / "arvalt.mkv").exists(), False)
check("main: a kukaban megvan", (kuka / "arvalt.mkv").exists(), True)
check("main: az rss-beli elem a kukaban is az rss ala kerult",
      (kuka / "rss" / "tavalyi.mkv").exists(), True)
check("main: a kuka megmaradt", kuka.is_dir(), True)
check("main: a torrentes fajlok megvannak",
      (share / "Film.Egy.2024" / "film.mkv").exists()
      and (rss / "hetivideo.mkv").exists(), True)
check("main: az rss konyvtar megvan", rss.exists(), True)

# tenyleges torles: uj szemet, a kuka pedig kivetel
(share / "ujabb.szemet.mkv").write_bytes(b"h" * 32)
(share / "Masik.Regi.2012").mkdir()
(share / "Masik.Regi.2012" / "x.mkv").write_bytes(b"i" * 128)
code, out = run_main(base + ["--torol", "--igen", "--kivetel", ".kuka"])
check("main: torles visszateresi ertek", code, 0)
check("main: a felesleges konyvtar eltunt", (share / "Masik.Regi.2012").exists(),
      False)
check("main: a felesleges fajl eltunt", (share / "ujabb.szemet.mkv").exists(),
      False)
check("main: a kivetelnek jelolt kuka megmaradt", kuka.is_dir(), True)
check("main: a torrentes tartalom megmaradt",
      sorted(p.name for p in share.iterdir()),
      [".kuka", "@eaDir", "Film.Egy.2024", "Sorozat S01", "rss"])

code, out = run_main(base + ["--kivetel", ".kuka"])
check_true("main: masodszorra mar nincs mit tenni", "Nincs felesleges" in out, out)

# hibas jelszo: semmit nem szabad torolni
(share / "szemet.mkv").write_bytes(b"x")
code, out = run_main(["--url", URL, "--user", USER, "--password", "rossz",
                      "--konyvtar", str(share), "--torol", "--igen"])
check("main: rossz jelszo -> hibakod", code, 1)
check("main: rossz jelszonal nem torol", (share / "szemet.mkv").exists(), True)

# elerhetetlen kiszolgalo
code, out = run_main(["--url", "http://127.0.0.1:1", "--user", "a",
                      "--password", "b", "--konyvtar", str(share),
                      "--torol", "--igen", "--idokorlat", "2"])
check("main: elerhetetlen WebUI -> hibakod", code, 1)
check("main: elerhetetlen WebUI-nal nem torol", (share / "szemet.mkv").exists(),
      True)

# nem letezo konyvtar
code, out = run_main(["--url", URL, "--user", USER, "--password", PASSWORD,
                      "--konyvtar", str(tmp / "nincs-ilyen")])
check("main: nem letezo konyvtar -> 2", code, 2)

# ertelmetlen szamok: az argparse alljon le (2-es kod), ne "sikeres" futas
for rossz in (["--min-kor", "-1"], ["--idokorlat", "0"], ["--max-torles", "-5"]):
    try:
        code, out = run_main(base + rossz)
    except SystemExit as exc:  # argparse igy jelez
        code = exc.code
    check(f"main: {' '.join(rossz)} visszautasitva", code, 2)

# a 'fa' mod kapcsoloi 'felso' modban nem csendben vesznek el
code, out = run_main(base + ["--pontos"])
check_true("main: szol, ha a --pontos nem szamit", "--pontos csak a 'fa'" in out,
           out)

# kuka: ket azonos nevu elem kulonbozo helyrol - a masodik nem irhatja felul az
# elsot (egy masodpercen belul is)
kuka2 = Path(tmp) / "kuka2"
kuka2.mkdir()
forras = Path(tmp) / "forras"
(forras / "alatta").mkdir(parents=True)
(forras / "x.mkv").write_bytes(b"1")
(forras / "alatta" / "x.mkv").write_bytes(b"22")
ok1, _ = q.remove_entry(q.Candidate(forras / "x.mkv", False, 1), forras, kuka2)
ok2, _ = q.remove_entry(q.Candidate(forras / "alatta" / "x.mkv", False, 2),
                        forras / "alatta", kuka2)
check("kuka: mindket athelyezes sikerult", (ok1, ok2), (True, True))
check("kuka: az azonos nevu elem nem irta felul az elsot",
      sorted(p.stat().st_size for p in kuka2.iterdir()), [1, 2])
shutil.rmtree(str(forras))
shutil.rmtree(str(kuka2))

# kuka masik koteten: masolas, majd torles - az irasvedett fajlokkal egyutt
mk = Path(tmp) / "masik-kotet"
(mk / "forras" / "Mappa").mkdir(parents=True)
(mk / "forras" / "Mappa" / "ro.mkv").write_bytes(b"r" * 5)
os.chmod(mk / "forras" / "Mappa" / "ro.mkv", 0o444)
(mk / "forras" / "egy.mkv").write_bytes(b"e")
eredeti_rename = os.rename


def masik_kotet(*_a, **_kw):
    raise OSError(18, "Invalid cross-device link")   # errno.EXDEV


os.rename = masik_kotet
try:
    ok1, _ = q.remove_entry(q.Candidate(mk / "forras" / "Mappa", True, 5),
                            mk / "forras", mk / "kuka")
    ok2, _ = q.remove_entry(q.Candidate(mk / "forras" / "egy.mkv", False, 1),
                            mk / "forras", mk / "kuka")
    check("kuka masik koteten: sikeres", (ok1, ok2), (True, True))
    check("kuka masik koteten: a forrasbol eltunt",
          list((mk / "forras").iterdir()), [])
    check("kuka masik koteten: a tartalom megvan",
          (mk / "kuka" / "Mappa" / "ro.mkv").read_bytes(), b"r" * 5)

    # tele a lemez: a csonka masolat nem maradhat a kukaban, a forras igen
    (mk / "forras" / "Teli").mkdir()
    (mk / "forras" / "Teli" / "x.mkv").write_bytes(b"x")
    eredeti_copytree = shutil.copytree

    def teli_lemez(_honnan, hova, **_kw):
        os.makedirs(hova)
        raise OSError(28, "No space left on device")

    shutil.copytree = teli_lemez
    try:
        ok3, uzenet = q.remove_entry(
            q.Candidate(mk / "forras" / "Teli", True, 1), mk / "forras",
            mk / "kuka")
    finally:
        shutil.copytree = eredeti_copytree
    check_true("tele lemez: sikertelennek jelenti",
               not ok3 and "SIKERTELEN" in uzenet, uzenet)
    check("tele lemez: a csonka masolat nem marad a kukaban",
          (mk / "kuka" / "Teli").exists(), False)
    check("tele lemez: a forras ep",
          (mk / "forras" / "Teli" / "x.mkv").exists(), True)
finally:
    os.rename = eredeti_rename
shutil.rmtree(str(mk))

# 'fa' mod megfeleltetes nelkul: nem talal torrent-elemet, ezert leall
code, out = run_main(base + ["--mod", "fa", "--torol", "--igen"])
check("main: fa mod rossz utvonallal leall", code, 2)
check("main: es nem torolt", (share / "szemet.mkv").exists(), True)

# 'fa' mod helyes megfeleltetessel
code, out = run_main(base + ["--mod", "fa", "--pontos",
                             "--utvonal", "/downloads=" + str(share),
                             "--utvonal", "/downloads/rss=" + str(rss),
                             "--torol", "--igen"])
check("main: fa mod helyes utvonallal", code, 0)
check("main: fa mod torolte a szemetet", (share / "szemet.mkv").exists(), False)
check("main: fa+pontos mod az idegen fajlt is torolte",
      (share / "Film.Egy.2024" / "mintakep.jpg").exists(), False)
check("main: fa+pontos mod a torrent fajljait meghagyta",
      (share / "Film.Egy.2024" / "film.mkv").exists()
      and (share / "Film.Egy.2024" / "film.srt").exists(), True)

# torlesi naplo: a valodi torlesrol keszuljon bejegyzes
naplo_fajl = tmp / "naplo" / "torlesek.log"
(share / "naplozando.mkv").write_bytes(b"n" * 24)
code, out = run_main(base + ["--torol", "--igen", "--kivetel", ".kuka",
                             "--naplo", str(naplo_fajl)])
naplo_sorok = naplo_fajl.read_text(encoding="utf-8").splitlines()
check("main: a naplo elkeszult", naplo_fajl.is_file(), True)
check_true("main: kiirja a naplo helyet", str(naplo_fajl) in out, out)
naplozott = [s.split("\t") for s in naplo_sorok[1:]]
check("main: a torolt fajl bekerult a naploba",
      [(m[1], m[5]) for m in naplozott], [("torolve", "naplozando.mkv")])
check("main: a konyvtar oszlop a fajl helye", naplozott[0][4], str(share))
check("main: a meret is megvan", naplozott[0][3], "24")

# az esemenynaplo a torlesi naplo melle kerul - de jelszo nelkul
esemeny_ut = naplo_fajl.parent / "esemenyek.log"
esemeny_szoveg = esemeny_ut.read_text(encoding="utf-8") if esemeny_ut.is_file() else ""
check("main: keszult esemenynaplo is", esemeny_ut.is_file(), True)
check_true("main: rogziti az indulast", "indul: qbt_cleanup" in esemeny_szoveg,
           esemeny_szoveg)
check_true("main: rogziti az eredmenyt is", "kesz:" in esemeny_szoveg,
           esemeny_szoveg)
check("main: a jelszo NEM kerul az esemenynaploba",
      PASSWORD in esemeny_szoveg, False)

# A vizsgalt konyvtarba iranyitott naplot a takaritas ne torolje le: se a
# mappajat, se - ha egyenesen a konyvtarban van - magat a fajlt.
(share / "naplok").mkdir()
(share / "torlesek-2026-08-14_172345_871204.log.gz").write_bytes(b"z")
(share / "esemenyek.log.1").write_bytes(b"e")
for hova in (share / "naplok" / "torlesek.log", share / "torlesek.log"):
    (share / "valodi.szemet.mkv").write_bytes(b"v")
    for _ in range(2):  # masodszorra a naplo mar a konyvtarban van
        code, out = run_main(base + ["--torol", "--igen", "--kivetel", ".kuka",
                                     "--naplo", str(hova)])
    check(f"main: a sajat naplojat meghagyja ({hova.parent.name})",
          (hova.is_file(), hova.with_name("esemenyek.log").is_file()),
          (True, True))
    check("main: a szemetet kozben letorli",
          (share / "valodi.szemet.mkv").exists(), False)
check("main: a lezart naplok is megmaradnak",
      ((share / "torlesek-2026-08-14_172345_871204.log.gz").exists(),
       (share / "esemenyek.log.1").exists()), (True, True))
shutil.rmtree(share / "naplok", ignore_errors=True)
for nev in ("torlesek.log", "esemenyek.log", "esemenyek.log.1",
            "torlesek-2026-08-14_172345_871204.log.gz"):
    (share / nev).unlink()

# --nincs-naplo eseten ne keszuljon semmi
(share / "naplo.nelkul.mkv").write_bytes(b"n" * 8)
elozo_meret = naplo_fajl.stat().st_size
code, out = run_main(base + ["--torol", "--igen", "--kivetel", ".kuka",
                             "--naplo", str(naplo_fajl), "--nincs-naplo"])
check("main: --nincs-naplo eseten nem ir a naploba",
      naplo_fajl.stat().st_size, elozo_meret)
check("main: de a torles megtortent", (share / "naplo.nelkul.mkv").exists(),
      False)

# proba futas (nem torol) ne hozzon letre naplot
proba_naplo = tmp / "proba-naplo" / "torlesek.log"
run_main(base + ["--kivetel", ".kuka", "--naplo", str(proba_naplo)])
check("main: a proba futas nem nyit naplot", proba_naplo.exists(), False)

# irasvedett fajl (Samban eloszeretettel fordul elo) + ugyanaz a konyvtar
# ketszer megadva
ro = share / "irasvedett.mkv"
ro.write_bytes(b"j" * 16)
os.chmod(str(ro), 0o444)
code, out = run_main(base + ["--konyvtar", str(share), "--torol", "--igen"])
check("main: ismetelt --konyvtar nem okoz hibat", code, 0)
check("main: az irasvedett fajl is torlodott", ro.exists(), False)
check_true("main: nem volt sikertelen torles", "SIKERTELEN" not in out, out)

shutil.rmtree(str(tmp), ignore_errors=True)
server.shutdown()

print()
print("MINDEN QBT TESZT SIKERES" if not fail else "VOLT HIBA")
sys.exit(fail)
