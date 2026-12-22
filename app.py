from pathlib import Path
import subprocess
import sys
import time

from flask import (
    Flask, jsonify, redirect, render_template, request, send_from_directory, url_for
)
from PIL import Image
from werkzeug.utils import secure_filename

import config
import display_schedule as ds
import komenda
import nadpisanie
import przepisy
import rozklad

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
PHOTOS_DIR = BASE_DIR / "static" / "images"
THUMBS_DIR = BASE_DIR / "static" / "thumbs"
ALLOWED = {"jpg", "jpeg", "png", "gif", "webp"}


def allowed(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED


def interpreter():
    """Wskazuje pythona, który ma odpalić takt – patrz PYTHON_BIN w config.py."""
    wskazany = getattr(config, "PYTHON_BIN", "")
    if wskazany and Path(wskazany).exists():
        return wskazany
    return sys.executable


def dziennik():
    """Otwiera plik, do którego takt dopisze swoje wypisy.

    Zwraca uchwyt albo DEVNULL, gdy pisać nie ma gdzie – brak logu nie może
    powstrzymać renderu.
    """
    sciezka = getattr(config, "TICK_LOG", "")
    if not sciezka:
        return subprocess.DEVNULL
    try:
        return open(sciezka, "a", encoding="utf-8")
    except OSError as blad:
        app.logger.warning("nie mogę pisać do %s: %s", sciezka, blad)
        return subprocess.DEVNULL


def wywolaj_tick(argumenty=("--force",)):
    """Odpala takt poza kolejnością, żeby zmiana zadziałała od razu.

    Blokada w tick.py pilnuje, żeby nie wszedł w drogę taktowi z crona. Serwis
    nie czeka na wynik – render e-papieru trwa kilkadziesiąt sekund, a strona
    ma się odświeżyć natychmiast. Dlatego jedynym śladem po tym, co się
    wydarzyło, jest log: wszystko, co takt wypisze, idzie do TICK_LOG.
    """
    log = dziennik()
    try:
        subprocess.Popen(
            [interpreter(), str(BASE_DIR / "tick.py"), *argumenty],
            stdout=log, stderr=subprocess.STDOUT,
        )
    except OSError as blad:
        app.logger.warning("nie udało się uruchomić taktu: %s", blad)
    finally:
        # Dziecko dostało własną kopię uchwytu – nasza jest już niepotrzebna.
        if log is not subprocess.DEVNULL:
            log.close()


def takt_dziala():
    """Czy tick.py odzywał się ostatnio. Każdy takt otwiera plik blokady do zapisu,
    więc data pliku mówi, kiedy był ostatni.

    Bez taktu ekranem rządzą stare wpisy crona: harmonogram nie działa, a przepis
    znika po kilku minutach. Strona musi to powiedzieć, bo sama wygląda normalnie.
    """
    try:
        cisza = time.time() - (BASE_DIR / "output" / ".tick.lock").stat().st_mtime
    except OSError:
        return False
    return cisza < config.TAKT_MAX_CISZA_S


@app.context_processor
def wspolne_dla_stron():
    return {"takt_dziala": takt_dziala()}


# ---------------------------------------------------------------- zdjęcia

@app.route("/")
def index():
    photos = sorted(f.name for f in PHOTOS_DIR.iterdir() if allowed(f.name))
    return render_template("index.html", photos=photos, zakladka="zdjecia")


@app.route("/upload", methods=["POST"])
def upload():
    for file in request.files.getlist("photos"):
        if not file or not allowed(file.filename):
            continue
        # nazwa przychodzi od klienta – bez tego "../" zapisałby plik poza katalogiem
        nazwa = secure_filename(file.filename)
        if not nazwa:
            continue
        sciezka = PHOTOS_DIR / nazwa
        file.save(sciezka)
        miniatura = Image.open(sciezka)
        miniatura.thumbnail((300, 300))
        miniatura.save(THUMBS_DIR / nazwa, optimize=True, quality=75)
    return redirect("/")


@app.route("/thumbs/<filename>")
def thumb(filename):
    return send_from_directory(THUMBS_DIR, secure_filename(filename))


@app.route("/photos/<filename>")
def photo(filename):
    return send_from_directory(PHOTOS_DIR, secure_filename(filename))


@app.route("/delete/<filename>", methods=["POST"])
def delete(filename):
    nazwa = secure_filename(filename)
    for katalog in (PHOTOS_DIR, THUMBS_DIR):
        plik = katalog / nazwa
        if plik.exists():
            plik.unlink()
    return redirect("/")


# ---------------------------------------------------------------- harmonogram

@app.route("/harmonogram")
def harmonogram():
    ustawienia = ds.wczytaj_ustawienia()
    presety = [
        {"id": klucz, "nazwa": p["nazwa"], "opis": p["opis"], "kroki": p["kroki"],
         "odswiezen": ds.odswiezen_na_dobe(p["kroki"]),
         "rozwiniete": ds.rozwin(p["kroki"])}
        for klucz, p in ds.PRESETY.items()
    ]
    return render_template(
        "harmonogram.html", zakladka="harmonogram", presety=presety,
        ustawienia=ustawienia, min_minuty=ds.MIN_MINUTY,
        wlasny_odswiezen=ds.odswiezen_na_dobe(ustawienia["wlasny"]),
    )


@app.route("/harmonogram/zapisz", methods=["POST"])
def zapisz_harmonogram():
    dane = request.get_json(silent=True) or {}
    ustawienia = ds.wczytaj_ustawienia()

    aktywny = dane.get("aktywny")
    if aktywny in ds.PRESETY or aktywny == "wlasny":
        ustawienia["aktywny"] = aktywny
    if dane.get("wlasny"):
        ustawienia["wlasny"] = dane["wlasny"]

    # zapisujemy to, co przeszło walidację – nie to, co przyszło z przeglądarki
    ustawienia["wlasny"] = ds._popraw_kroki(ustawienia["wlasny"]) or ds.USTAWIENIA_AWARYJNE["wlasny"]
    ds.zapisz_ustawienia(ustawienia)
    # Przestawienie harmonogramu to prośba o inny ekran – nadpisanie ustępuje.
    nadpisanie.wyczysc()
    wywolaj_tick()
    return jsonify(stan_harmonogramu(ustawienia))


@app.route("/akcja/nastepny", methods=["POST"])
def nastepny():
    """Skraca bieżący krok do zera – najbliższy takt przejdzie dalej."""
    nadpisanie.wyczysc()
    ds.wymus_nastepny()
    wywolaj_tick()
    return jsonify(stan_harmonogramu())


@app.route("/akcja/pogoda", methods=["POST"])
def pokaz_pogode():
    """Przewija sekwencję do najbliższego kroku z prognozą.

    Nie wstawia kroku spoza sekwencji – po prostu zaczyna od niego, więc po
    upływie jego czasu ramka wraca do normalnego rytmu bez żadnej pamięci
    o tym, że ktoś ją popchnął.
    """
    indeks = ds.indeks_typu("prognoza")
    if indeks is None:
        return jsonify({"blad": "Bieżący harmonogram nie zawiera prognozy."}), 400
    nadpisanie.wyczysc()
    ds.ustaw_krok(indeks)
    wywolaj_tick()
    return jsonify(stan_harmonogramu())


@app.route("/akcja/pokaz", methods=["POST"])
def pokaz():
    """Pilot (zegarek): pokaż to teraz, jeden raz.

    Wyjątkiem jest rozkład jazdy, który zostaje na ekranie przez pół godziny –
    tym zajmuje się takt, zlecenie wygląda tak samo.

    W odróżnieniu od /akcja/pogoda nie przestawia sekwencji. Rysujemy raz, a
    harmonogram odzyskuje ekran przy najbliższym takcie, który uzna bieżący krok
    za wyczerpany – pilot niczego nie zapamiętuje i niczego nie psuje.

    Odpowiedź wraca natychmiast, bo render trwa kilkadziesiąt sekund i zegarek
    zdąży zgasnąć. Wynik odczyta z /stan przy następnym wejściu na ekran ramki.
    """
    co = (request.get_json(silent=True) or {}).get("co")
    if co not in ds.TYPY_PILOTA:
        return jsonify({"blad": "Nieznany rodzaj widoku."}), 400
    if komenda.trwa():
        return jsonify({"blad": "Ramka właśnie rysuje."}), 409
    zostalo = komenda.za_wczesnie()
    if zostalo:
        # każde zlecenie to pełne odświeżenie panelu, a pilot kusi do klikania
        return jsonify({"blad": "Za wcześnie na kolejne odświeżenie.",
                        "za_ile_s": zostalo}), 429

    komenda.zapisz_zlecenie(co)
    wywolaj_tick(["--pokaz", co])
    return jsonify(stan_harmonogramu())


# ---------------------------------------------------------------- przepisy

@app.route("/przepisy")
def lista_przepisow():
    """Spis przepisów rodzinnych – do wyboru strona, którą ramka ma pokazać."""
    spis, ostrzezenie = przepisy.wczytaj_spis()
    return render_template(
        "przepisy.html",
        zakladka="przepisy",
        spis=spis,
        jest_token=przepisy.dostepne(),
        repo=config.PRZEPISY_REPO,
        minuty=config.PRZEPIS_MINUTY,
        trwa=nadpisanie.podsumowanie(),
        komunikat=request.args.get("k", ""),
        blad=request.args.get("b", "") or ostrzezenie,
    )


@app.route("/przepisy/przeslij", methods=["POST"])
def przeslij_przepis():
    """Wrzuca wybraną stronę na ramkę i zostawia ją tam na godzinę.

    Serwis, jak wszędzie indziej, sam nie rysuje: pobiera obraz, zapisuje
    nadpisanie i odpala takt, który zajmie się ekranem.
    """
    id_przepisu, _, numer = (request.form.get("strona") or "").strip().rpartition("#")
    try:
        nr = int(numer)
    except ValueError:
        return redirect(url_for("lista_przepisow", b="Nie wybrano strony."))

    spis, _ = przepisy.wczytaj_spis()
    przepis, strona = przepisy.znajdz_strone(spis, id_przepisu, nr)
    if strona is None:
        return redirect(
            url_for("lista_przepisow", b="Nie ma takiej strony w spisie.")
        )

    try:
        obraz = przepisy.pobierz_strone(strona)
    except Exception as blad:
        return redirect(
            url_for("lista_przepisow", b=f"Nie udało się pobrać strony: {blad}")
        )

    nadpisanie.zapisz(obraz, przepisy.opis_strony(przepis, strona))
    wywolaj_tick()
    return redirect(url_for("lista_przepisow", k="przeslano"))


@app.route("/przepisy/odswiez", methods=["POST"])
def odswiez_przepisy():
    """Ręczne pobranie spisu. Przy starcie Pi bywa jeszcze bez Wi-Fi."""
    _, ostrzezenie = przepisy.wczytaj_spis(odswiez=True)
    if ostrzezenie:
        return redirect(url_for("lista_przepisow", b=ostrzezenie))
    return redirect(url_for("lista_przepisow", k="odswiezono"))


@app.route("/przepisy/odwolaj", methods=["POST"])
def odwolaj_przepis():
    """Zdejmuje przepis przed czasem – ramka wraca do swojego cyklu od razu."""
    nadpisanie.wyczysc()
    wywolaj_tick()
    return redirect(url_for("lista_przepisow", k="odwolano"))


# ---------------------------------------------------------------- rozkład jazdy

@app.route("/rozklad")
def rozklad_jazdy():
    """Najbliższe odjazdy – na stronie i, na żądanie, na ramce."""
    return render_template(
        "rozklad.html",
        zakladka="rozklad",
        jest_klucz=bool(rozklad.klucz()),
        odjazdy=rozklad.odjazdy() if rozklad.dostepny() else None,
        okno=config.ROZKLAD_OKNO_MINUTY,
        minuty=config.ROZKLAD_MINUTY,
        zrodlo=rozklad.o_danych(),
        barwy=rozklad.BARWY,
        trwa=nadpisanie.podsumowanie(),
        komunikat=request.args.get("k", ""),
        blad=request.args.get("b", ""),
    )


@app.route("/rozklad/pokaz", methods=["POST"])
def pokaz_rozklad():
    """Rozkład na ramkę na pół godziny. Rysuje takt, jak przy przepisach."""
    if not rozklad.dostepny():
        return redirect(url_for("rozklad_jazdy", b="Brak rozkładu na dziś."))
    nadpisanie.zapisz_rozklad()
    wywolaj_tick()
    return redirect(url_for("rozklad_jazdy", k="przeslano"))


@app.route("/rozklad/odwolaj", methods=["POST"])
def odwolaj_rozklad():
    """Zdejmuje rozkład przed czasem – ramka wraca do swojego cyklu od razu."""
    nadpisanie.wyczysc()
    wywolaj_tick()
    return redirect(url_for("rozklad_jazdy", k="odwolano"))


@app.route("/stan")
def stan():
    return jsonify(stan_harmonogramu())


def stan_harmonogramu(ustawienia=None):
    """Co jest na ekranie i ile zostało do zmiany – dla paska stanu."""
    ustawienia = ustawienia or ds.wczytaj_ustawienia()
    sekwencja = ds.rozwin(ds.aktywna_sekwencja(ustawienia))
    krok, indeks, _, _ = ds.co_teraz(ustawienia=ustawienia)
    biezacy = sekwencja[indeks % len(sekwencja)]
    # Przepis albo rozkład nadpisuje ekran, więc pasek stanu ma mówić o nim, a nie o kroku,
    # który przeleżał pod spodem i tak czy owak nie jest widoczny.
    trwa = nadpisanie.podsumowanie()
    return {
        "typ": trwa["rodzaj"] if trwa else biezacy["typ"],
        "indeks": indeks % len(sekwencja),
        "ile_krokow": len(sekwencja),
        "sekund_do_zmiany": (
            trwa["zostalo_s"] if trwa else ds.sekund_do_zmiany(ustawienia)
        ),
        "odswiezen": ds.odswiezen_na_dobe(ds.aktywna_sekwencja(ustawienia)),
        # ostatnia komenda z pilota: None, dopóki zegarek o nic nie poprosił
        "komenda": komenda.podsumowanie(),
        # co nadpisuje ekran: None, gdy ramka chodzi swoim rytmem
        "nadpisanie": trwa,
    }


def wczytaj_spis_na_starcie():
    """Jedyne automatyczne pobranie spisu przepisów – przy starcie serwisu.

    Potem spis siedzi w pamięci procesu. Nie odpytujemy GitHuba przy każdym
    wejściu na zakładkę: spis zmienia się wtedy, gdy ktoś wypchnie nowy eksport,
    czyli rzadko, a nie przy każdym odświeżeniu strony. Gdyby przy starcie nie było
    jeszcze sieci, w zakładce jest przycisk „Odśwież spis treści”.

    Cokolwiek by się tu wydarzyło, serwis ma się uruchomić – zdjęcia i harmonogram
    działają bez przepisów.
    """
    if not przepisy.dostepne():
        app.logger.info("przepisy: brak tokenu w secret.py – zakładka nieaktywna")
        return
    _, ostrzezenie = przepisy.wczytaj_spis()
    if ostrzezenie:
        app.logger.warning("przepisy: %s", ostrzezenie)


wczytaj_spis_na_starcie()


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
