#!/usr/bin/env python3
"""Rozkład jazdy: co odjeżdża z okolicy w ciągu najbliższej godziny.

Czyta gotowy wyciąg z `config.ROZKLAD_PLIK`, który przygotowuje
`rozklad_pobierz.py` z API miasta. Dzięki temu pokazanie rozkładu nie potrzebuje sieci,
a pobieranie może się nie udać kilka razy z rzędu, zanim ktoś to zauważy.

Wyciąg trzyma odjazdy osobno dla każdej daty kursowania i kierunku, w minutach
od północy tej daty. Kurs o 0:20 w nocy z soboty na niedzielę należy do soboty i ma
minutę 1460, więc zaraz po północy trzeba zajrzeć także do wczoraj.

Moduł nie importuje `inky` ani `PIL` – czytają go i serwis, i takt.
"""

import json
from collections import Counter
from datetime import datetime, time, timedelta
from pathlib import Path

import config

PLIK = Path(config.ROZKLAD_PLIK)

# Barwy typów linii w Warszawie, (tło, cyfry). Wzięte z kodu WarsawGTFS
# (`load_json/routes.py`), bo miasto nie podaje ich w API.
BARWY = {
    "tramwaj": ("#B60000", "#FFFFFF"),
    "zwykla": ("#880077", "#FFFFFF"),
    "przyspieszona": ("#B60000", "#FFFFFF"),
    "strefowa": ("#006800", "#FFFFFF"),
    "lokalna": ("#000088", "#FFFFFF"),
    "nocna": ("#000000", "#FFFFFF"),
    "S1": ("#E84A4B", "#FFFFFF"),
    "S2": ("#2E8EC8", "#FFFFFF"),
    "S3": ("#FFAC01", "#000000"),
    "S4": ("#2F7B20", "#FFFFFF"),
    "S40": ("#70AD46", "#FFFFFF"),
    "kolej": ("#009955", "#FFFFFF"),
}


def wczytaj():
    """Wyciąg albo None. Uszkodzony plik nie może wywrócić serwisu."""
    try:
        dane = json.loads(PLIK.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(dane, dict) or not isinstance(dane.get("odjazdy"), dict):
        return None
    return dane


def klucz():
    """Klucz do API miasta albo pusty łańcuch. Pusty wyłącza widok komunikatem.

    Brak `secret.py` nie może wywrócić serwisu. Klucza nigdzie nie wypisujemy.
    """
    try:
        import secret
    except ImportError:
        return ""
    return (getattr(secret, "UM_API_KEY", "") or "").strip()


def ma_dzien(dzien):
    dane = wczytaj()
    return bool(dane) and dzien.isoformat() in dane["odjazdy"]


def dostepny(teraz=None):
    """Czy jest co pokazać: klucz i wyciąg na dziś. Bez tego pusta tablica
    wyglądałaby jak „nic nie jeździ”, a prawdą jest „nie wiemy”.

    Tuż po północy wystarczy wczorajszy dzień: nocne kursy należą do niego,
    a dzisiejszy rozkład może się jeszcze nie pobrać.
    """
    teraz = teraz or datetime.now()
    if not klucz():
        return False
    return ma_dzien(teraz.date()) or (
        teraz.hour < config.ROZKLAD_POCZATEK_DNIA and ma_dzien(teraz.date() - timedelta(days=1)))


def o_danych():
    """Skąd i z kiedy są dane – dla strony i stopki na ekranie."""
    dane = wczytaj()
    if not dane:
        return None
    return {"zrodlo": dane.get("zrodlo", ""), "pobrano": dane.get("pobrano", ""),
            "do": max(dane["odjazdy"], default="")}


def opis_kierunku(kursy):
    """Pętle, do których jadą te kursy, od najczęstszej: „Winnica / Metro Marymont”.

    Zajezdnia trafia do opisu tylko wtedy, gdy innych kursów nie ma – poza tym
    zjazdy są oznaczone przy samych godzinach.
    """
    kierunki = [k for _, k in kursy]
    zwykle = [k for k in kierunki if not do_zajezdni(k)]
    return " / ".join(k for k, _ in Counter(zwykle or kierunki).most_common())


def typ_linii(linia):
    """Klucz do `BARWY`. W Warszawie typ linii wynika z jej numeru."""
    if linia in BARWY:
        return linia                # SKM: każda linia ma własną barwę
    if linia.isdigit():
        if len(linia) < 3:
            return "tramwaj"
        return {"4": "przyspieszona", "5": "przyspieszona",
                "7": "strefowa", "8": "strefowa"}.get(linia[0], "zwykla")
    return {"S": "kolej", "N": "nocna", "E": "przyspieszona",
            "L": "lokalna"}.get(linia[:1], "zwykla")


def do_zajezdni(kierunek):
    return kierunek.startswith("Zajezdnia")


def odjazdy(teraz=None, okno=None, dane=None):
    """Lista pozycji z odjazdami w oknie, w kolejności z wyciągu.

    Każda pozycja to linia z jednego słupka. Linia bez odjazdu w oknie nie pojawia
    się wcale. Do pól z wyciągu dochodzą:

    - `kursy` – odjazdy w oknie jako `(datetime, kierunek)`, a `czasy` to same godziny;
    - `kierunek` – opis złożony z tych kursów, bo ta sama linia miewa kilka pętli;
    - `dalsze` – gdy w oknie jest tylko jeden odjazd: następne, do końca dnia
      kursowania. Ile z nich pokazać, decyduje widok, bo on zna wolne miejsce;
    - `zjazdy` – godziny (także z `dalsze`), o których jedzie się tylko do zajezdni;
    - `ostatnie` – godziny ostatnich kursów dnia kursowania (dwie tylko na styku dni).
    """
    teraz = (teraz or datetime.now()).replace(second=0, microsecond=0)
    koniec = teraz + timedelta(minutes=okno or config.ROZKLAD_OKNO_MINUTY)
    dane = dane or wczytaj()
    if not dane:
        return []

    kursy, dalsze, ostatnie = {}, {}, {}
    # Okno zaczęte przed północą sięga do jutra, zaczęte po niej – do wczoraj.
    for dzien in (teraz.date() - timedelta(days=1), teraz.date(),
                  teraz.date() + timedelta(days=1)):
        polnoc = datetime.combine(dzien, time())
        for id_pozycji, dokad in dane["odjazdy"].get(dzien.isoformat(), {}).items():
            dnia = sorted((polnoc + timedelta(minutes=m), kierunek)
                          for kierunek, minuty in dokad.items() for m in minuty)
            w_oknie = [k for k in dnia if teraz <= k[0] <= koniec]
            if w_oknie:
                kursy.setdefault(id_pozycji, []).extend(w_oknie)
                # Dzień, do którego należy ostatni kurs w oknie, wygrywa.
                dalsze[id_pozycji] = [k for k in dnia if k[0] > koniec]
                ostatnie.setdefault(id_pozycji, set()).add(dnia[-1][0])

    wynik = []
    for pozycja in dane.get("pozycje", []):
        moje = kursy.get(pozycja["id"])
        if moje:
            czasy = sorted({czas for czas, _ in moje})
            wszystkie = moje + dalsze[pozycja["id"]]
            zwykle = {czas for czas, kierunek in wszystkie if not do_zajezdni(kierunek)}
            wynik.append({
                **pozycja, "typ": typ_linii(pozycja["linia"]), "kursy": moje, "czasy": czasy,
                "kierunek": opis_kierunku(moje),
                "dalsze": dalsze[pozycja["id"]] if len(czasy) == 1 else [],
                "zjazdy": {czas for czas, _ in wszystkie} - zwykle,
                "ostatnie": ostatnie[pozycja["id"]],
            })
    return wynik


if __name__ == "__main__":
    for p in odjazdy():
        print(f"{p['linia']:>4} {p['kierunek']:<28} {p['przystanek']:<20}",
              " ".join(f"{c:%H:%M}" for c in p["czasy"]))
