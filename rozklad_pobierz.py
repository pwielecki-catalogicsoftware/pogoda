#!/usr/bin/env python3
"""Pobiera rozkład dla naszych przystanków z portalu „Otwarte dane Warszawy”.

Wynik to wyciąg w `config.ROZKLAD_PLIK`, z którego czyta `rozklad.py`. Z crona
skrypt rusza co pół godziny, ale gdy dzisiejszy rozkład już leży na dysku,
kończy się od razu, bez pytania sieci. Nieudana próba nadrabia się więc sama.

API podaje rozkład na bieżący dzień. Wczorajszy zostaje w wyciągu, bo kursy po
północy należą do poprzedniego dnia.

    python rozklad_pobierz.py                    # pobierz, jeśli brakuje
    python rozklad_pobierz.py --force            # pobierz mimo wszystko
    python rozklad_pobierz.py --szukaj Wynalazek # słupki, linie i kierunki

Klucz (`UM_API_KEY` w `secret.py`) pochodzi z https://dane.um.warszawa.pl/key-api.
Nie działa w starym API pod api.um.warszawa.pl – to inny klucz. Idzie w nagłówku
i nie trafia ani do logu, ani do komunikatów.
"""

import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta

import requests

import config
import rozklad

API = "https://dane.um.warszawa.pl/api/action/"
PRZYSTANKI = "get_ztm_przystanki_komunikacji_miejskiej"
LINIE = "get_ztm_lista_linii_na_przystanku"
ODJAZDY = "get_ztm_odjazdy_linii_z_przystanku"

ZRODLO = "Zarząd Transportu Miejskiego, dane.um.warszawa.pl (CC BY)"
CZAS = re.compile(r"(\d{1,2}):(\d{2})(?::\d{2})?$")
# Zjazdy tramwajów API opisuje symbolem zajezdni, który nic nie mówi pasażerowi.
ZAJEZDNIE = {"R1(W)": "Zajezdnia Wola", "R2(P)": "Zajezdnia Praga",
             "R3(M)": "Zajezdnia Mokotów", "R4(Z)": "Zajezdnia Żoliborz",
             "R5(A)": "Zajezdnia Annopol"}
RODZAJE = ("kolej", "tramwaj", "autobus")     # kolejność na ekranie


def log(tekst):
    print(f"[rozklad] {datetime.now():%Y-%m-%d %H:%M:%S} {tekst}", flush=True)


def zapytaj(zasob, **parametry):
    """Wiersze odpowiedzi jako lista słowników. Przy niepowodzeniu rzuca wyjątkiem."""
    try:
        odpowiedz = requests.post(
            API + zasob, json=parametry,
            headers={"Authorization": rozklad.klucz()},
            timeout=config.ROZKLAD_LIMIT_S,
        )
        kod = odpowiedz.status_code
        dane = odpowiedz.json() if kod == 200 else None
    except (requests.RequestException, ValueError) as blad:
        raise RuntimeError(f"API miasta: {type(blad).__name__}") from None
    if kod in (401, 403):
        raise RuntimeError("API miasta odmówiło dostępu – sprawdź UM_API_KEY w secret.py")
    if kod != 200:
        raise RuntimeError(f"API miasta: kod {kod}")
    if dane is None:
        return []           # tak odpowiada na linię, której tu nie ma
    if not isinstance(dane, list):
        raise RuntimeError("API miasta: nieznany kształt odpowiedzi")
    # Linie i przystanki przychodzą jako {"values": [...]}, odjazdy jako gołe listy.
    return [
        {pole.get("key"): pole.get("value")
         for pole in (wiersz.get("values", []) if isinstance(wiersz, dict) else wiersz)}
        for wiersz in dane
    ]


def linie(zespol, slupek):
    return [w["linia"] for w in zapytaj(LINIE, busstopId=zespol, busstopNr=slupek)
            if w.get("linia")]


def kursy(zespol, slupek, linia):
    """Odjazdy linii: [(minuta od północy, kierunek)]. Po północy minuta > 1439."""
    wynik = []
    for w in zapytaj(ODJAZDY, busstopId=zespol, busstopNr=slupek, line=linia):
        czas = CZAS.match(str(w.get("czas", "")))
        if czas:
            wynik.append((int(czas[1]) * 60 + int(czas[2]), str(w.get("kierunek") or "")))
    return wynik


def rodzaj_linii(linia):
    if linia.startswith("S"):
        return "kolej"
    return "tramwaj" if linia.isdigit() and len(linia) < 3 else "autobus"


def pobierz_dzis():
    """(pozycje, {id pozycji: {kierunek: [minuty]}}) dla `config.ROZKLAD_SLUPKI`."""
    pozycje, minuty = [], {}
    for slupek in config.ROZKLAD_SLUPKI:
        zespol, nr = slupek["zespol"], slupek["slupek"]
        for linia in linie(zespol, nr):
            wedlug_kierunku = {}
            for minuta, kierunek in kursy(zespol, nr, linia):
                kierunek = ZAJEZDNIE.get(kierunek, kierunek)
                if kierunek in slupek.get("pomin", ()):
                    continue
                wedlug_kierunku.setdefault(kierunek, set()).add(minuta)
            if not wedlug_kierunku:
                continue
            id_pozycji = f"{zespol}-{nr}-{linia}"
            pozycje.append({"id": id_pozycji, "linia": linia,
                            "rodzaj": rodzaj_linii(linia), "przystanek": slupek["nazwa"]})
            minuty[id_pozycji] = {k: sorted(m) for k, m in wedlug_kierunku.items()}
    # Oba kierunki tej samej linii obok siebie; przy remisie decyduje kolejność słupków.
    pozycje.sort(key=lambda p: (RODZAJE.index(p["rodzaj"]),
                                int(re.sub(r"\D", "", p["linia"]) or 0), p["linia"]))
    return pozycje, minuty


def zapisz(pozycje, minuty, teraz):
    """Dokłada dzisiejszy dzień do wyciągu, zostawiając wczorajszy. Zapis atomowy."""
    stare = rozklad.wczytaj() or {}
    wczoraj = (teraz.date() - timedelta(days=1)).isoformat()
    odjazdy = {d: m for d, m in stare.get("odjazdy", {}).items() if d == wczoraj}
    odjazdy[teraz.date().isoformat()] = minuty
    # Linia, która dziś nie jeździ, mogła mieć nocne kursy wczoraj.
    znane = {p["id"] for p in pozycje}
    pozycje = pozycje + [p for p in stare.get("pozycje", [])
                         if p["id"] not in znane and p["id"] in odjazdy.get(wczoraj, {})]
    rozklad.PLIK.parent.mkdir(parents=True, exist_ok=True)
    tymczasowy = rozklad.PLIK.with_suffix(".json.tmp")
    tymczasowy.write_text(json.dumps({
        "zrodlo": ZRODLO, "pobrano": teraz.isoformat(timespec="seconds"),
        "pozycje": pozycje, "odjazdy": odjazdy,
    }, ensure_ascii=False), encoding="utf-8")
    tymczasowy.replace(rozklad.PLIK)


def szukaj(nazwa):
    """Wypisuje słupki, linie i kierunki – do uzupełnienia `ROZKLAD_SLUPKI`."""
    slupki = sorted((w["zespol"], w["slupek"], w["nazwa_zespolu"])
                    for w in zapytaj(PRZYSTANKI)
                    if nazwa.lower() in str(w.get("nazwa_zespolu", "")).lower())
    if not slupki:
        print(f"{nazwa}: brak takiego przystanku")
    for zespol, nr, pelna in slupki:
        for linia in linie(zespol, nr):
            odjazdy = kursy(zespol, nr, linia)
            kierunki = Counter(k for _, k in odjazdy).most_common(3)
            print(f"{pelna} {zespol} {nr}  {linia:>4}  {len(odjazdy):>3} kursów  "
                  + ", ".join(f"{k} ({n})" for k, n in kierunki))


def main():
    if not rozklad.klucz():
        log("brak UM_API_KEY w secret.py – nic nie pobieram")
        return 0
    try:
        if "--szukaj" in sys.argv:
            for nazwa in sys.argv[sys.argv.index("--szukaj") + 1:]:
                szukaj(nazwa)
            return 0
        teraz = datetime.now()
        if "--force" not in sys.argv and (
            teraz.hour < config.ROZKLAD_POCZATEK_DNIA or rozklad.ma_dzien(teraz.date())
        ):
            return 0
        pozycje, minuty = pobierz_dzis()
    except RuntimeError as blad:
        # Stary wyciąg zostaje nietknięty; cron spróbuje za pół godziny.
        log(f"nie udało się: {blad}")
        return 1
    if not pozycje:
        # Pusta lista to raczej awaria API niż dzień bez komunikacji.
        log("API nie zwróciło żadnych odjazdów – zostaje poprzedni wyciąg")
        return 1
    zapisz(pozycje, minuty, teraz)
    log(f"pobrano {len(pozycje)} pozycji")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
