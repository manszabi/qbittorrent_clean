# Átnézés – 2026. december 31.

- **Branch:** `claude/atnezes-2026-12-31` (a `main` 496a532 állapotából). PR nincs, semmi nincs beolvasztva.
- **Verzió:** 2.3 → 2.4
- **Röviden:** a legsúlyosabb hibák azok voltak, amiknél a program *élő* torrent fájljait ajánlotta törlésre. Ezeket mind előidéztem a régi kódon, javítottam, és mindegyikhez került teszt.

A változtatásokat így tudod egyben megnézni:
`https://github.com/manszabi/qbittorrent_clean/compare/main...claude/atnezes-2026-12-31`

---

## 1. Javított hibák

### Élő torrent fájljait törölte volna

| # | Mi volt a baj | Mikor jön elő | Javítás |
|---|---|---|---|
| 1 | A félkész torrent gyökerét a **végleges** mentési helyhez mérte | Ha a qBittorrentben külön mappa van a félkész letöltéseknek. Ilyenkor a `Mappa/film.mkv` alakú, illetve a gyökérmappa nélküli torrent éppen töltődő fájljai törlendőnek látszottak – mindkét módban. | A `download_path`-hoz is méri. Ha a tartalom egyik helyen sincs (áthelyezés alatt áll), nem találgat, hanem lekéri a fájllistát. |
| 2 | A `.<azonosító>.parts` segédfájlokat szemétnek nézte | Ha egy torrentből nem minden fájl van kijelölve. A libtorrent ebben őrzi a határon átnyúló darabokat, de a fájllistában nem szerepel. A törlése után a torrent újra hiányos. | Az élő torrentek `.parts` fájljait megtartja, a gazdátlanokat továbbra is törli. |
| 3 | Felsorolatlan almappa az élő torrentekkel együtt mehetett | `felso` módban, ha egy torrent pl. a `/downloads/filmek` alá tölt, de csak a `downloads` van megadva. | A torrentek mentési útjában szereplő mappaneveket megtartja. |
| 4 | A `--min-kor` csak a mappa saját idejét nézte | Egy mappa ideje nem változik, ha *mélyebben* írnak bele: egy tegnap módosult fájl is mehetett a régi mappájával. | A mappában lévő legfrissebb fájl számít, bármilyen mélyen van. |

### Megállt vagy félrevezetett

| # | Mi volt a baj | Mikor jön elő | Javítás |
|---|---|---|---|
| 5 | **qBittorrent 5.2-vel nem tudott bejelentkezni** | Az 5.2 óta a sikeres belépés válasza üres (204), a rossz jelszóé 401. A program az üres választ hibának vette. | Mindkét viselkedést ismeri. |
| 6 | Egy olvashatatlan almappa **`TypeError`-ral leállította** a takarítást, a felénél | Ha a törlendő mappában van olyan, amihez nincs jogod. | Pótolja a jogot és újrakezdi azt az ágat; ha nem megy, sikertelennek jegyzi fel, és folytatja a többivel. |
| 7 | Félbeszakadt válasz és elgépelt cím kezeletlen kivétel volt | Újrainduló kiszolgáló; `http://nas:port` alakú cím. | Az elsőt újrapróbálja, a másodikra érthető beállítási hibát ad. |
| 8 | A `qbt_takaritas.bat` ütemezve **örökre „Fut" állapotban ragadt** | A végén mindig billentyűre várt. A Feladatütemező ilyenkor a következő indításokat is kihagyja. | Új `/utemezve` argumentum. A kilépési kód is a programé (eddig minden hiba 1 volt). |
| 9 | Kuka másik köteten: írásvédett fájlnál **félig törölt mappa**, tele lemeznél csonka másolat maradt | Hálózati megosztás takarítása helyi kukába. | Saját áthelyezés: hiánytalan másolat után töröl, a csonkát eltakarítja. |
| 10 | „Hiba – semmit nem töröltem" akkor is, ha már törölt | Törlés közben fellépő váratlan hiba a felületen. | Ilyenkor a törlési naplóhoz irányít. |
| 11 | Hibás kódolású fájlnév törlése kimaradt a naplóból | Linuxon, régi (pl. latin-2) csomagokból származó neveknél. | `\udcXX` alakban bekerül. |
| 12 | A `--naplo` saját magát törölte | Ha a napló egy vizsgált könyvtárban van. | A napló mappája és fájljai védettek. |
| 13 | Törlés után nem ellenőrizte az eredményt | Ha az elem hiba nélkül mégis ott maradt, „törölve" került a naplóba. | Megnézi, és sikertelennek jelenti. |
| 14 | Szimbolikus link törlésekor a **cél** jogait írta át | Írásvédett helyen lévő linkek. | Linknél nem nyúl a jogokhoz. |

---

## 2. Viselkedésváltozások – ezekre figyelj

1. **Kevesebbet töröl.** A 3. pont miatt egy régi, felesleges mappa is megmarad, ha a neve megegyezik egy élő torrent mentési útjának valamelyik elemével. Ezt szándékosan a biztonság javára döntöttem el.
2. **`--min-kor`:** egy mappa akkor is „friss", ha csak mélyen van benne új fájl.
3. **Felület:** ha a találati lista 10 percnél régebbi, a törlés előtti kérdés figyelmeztet rá. (Az azóta felvett torrentek fájljai a régi listában még feleslegesnek látszanak.)
4. **Ütemezett futás:** ha a `.bat`-ot a Feladatütemezőben használod, **vedd fel az `/utemezve` argumentumot**. Enélkül a régi módon vár a végén.

---

## 3. Modernizálás, rendbetétel

- CI: a feladatok csak olvasási jogot kapnak (`permissions: contents: read`), és a `ruff` verziója is rögzített, ahogy a `mypy`-é már az volt.
- README: a fenti viselkedések, az ütemezett `.bat` használata, és egy kettétört táblázatsor javítása.

---

## 4. Amit nem változtattam meg, de érdemes eldöntened

1. **A felület törlés előtt nem kérdezi le újra a torrentlistát.** Most csak figyelmeztet a régi listára. Biztosabb lenne automatikusan újra lekérni és a közben felvett torrenteket kivenni – ez viszont a törlést is hálózatfüggővé teszi.
2. **A `--kivetel` csak nevekre illeszkedik**, útvonalra nem (`rss/*.nfo` nem működik). Ha kell, külön kapcsolóval érdemes.
3. **`http` → `https` átirányítás:** ha a WebUI átirányít, a belépés GET-té alakul és sikertelen lesz. Megoldás most: a `https` címet add meg. A program ezt külön is kimondhatná.
4. **A jelszó sima szövegként mentődik**, ha bepipálod. A Windows hitelesítő-tárához külső csomag (`keyring`) kellene, ami a „nincs külső csomag" elvvel ütközik.
5. **Az alapértelmezett cím (`192.168.1.38:30024`) a te hálózatod**, és be van égetve a programba. Ha másnak is adod a programot, jobb lenne üresen hagyni.

---

## 5. Ellenőrzés

| Mi | Eredmény |
|---|---|
| `qbt_test.py` Python 3.11, 3.12 és 3.13 alatt | sikeres |
| `gui_test`, `naplo_test`, `bat_test`, `indit_test`, `kornyezet_test`, `windows_test`, `terheles_test` (3.12) | sikeres |
| `ruff check .`, `mypy` (1.19.1, a CI-ben rögzített) | tiszta |
| A hibák a régi (2.3) kódon | az 1–9., 11., 12. és 14. pontot ténylegesen elő is idéztem; a 10. és a 13. a kód olvasásából derült ki |
| `qbt_takaritas.bat` Wine alatt, valódi Windows Python 3.12.8-cal, hamis WebUI-val | a régi a végén várt; az új `/utemezve` argumentummal azonnal kilépett, 0 / 1 / 2 kóddal |

**Amit nem tudtam kipróbálni:** valódi Windowst, valódi Samba megosztást és valódi qBittorrent 5.2-t. Az 5.2-es bejelentkezést és a `.parts` fájlok nevét a qBittorrent, illetve a libtorrent forráskódjából ellenőriztem.
