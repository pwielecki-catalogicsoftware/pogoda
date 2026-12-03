#!/usr/bin/env python3
"""Nadpisanie ekranu na czas określony.

Zakładka „Przepisy” wrzuca stronę przepisu na ramkę i trzyma ją tam przez
godzinę (`config.PRZEPIS_MINUTY`). To nie jest ani krok harmonogramu, ani
komenda z pilota, tylko trzeci stan: sekwencja biegnie dalej swoim rytmem,
ale przez ten czas nie dostaje ekranu.

Czym to się różni od pilota (`komenda.py`): pilot rysuje **raz** i oddaje ekran
przy najbliższym wyczerpanym kroku. Nadpisanie trzyma ekran do wyznaczonej
godziny – przepis przestaje być potrzebny dopiero wtedy, gdy ciasto jest
w piekarniku, a nie po dwóch minutach kroku ze zdjęciem.

Pole `narysowane` jest tu najważniejsze. Bez niego takt przerysowywałby ten sam
przepis co minutę: sześćdziesiąt pełnych odświeżeń panelu zamiast jednego.

Stan leży w `output/nadpisanie.json`, poza gitem, jak cała reszta `output/`.
Moduł nie importuje `inky` ani `PIL` – czytają go i serwis, i takt.
"""

import json
from datetime import datetime, timedelta
from pathlib import Path

import config

BASE_DIR = Path(__file__).resolve().parent
PLIK = BASE_DIR / "output" / "nadpisanie.json"


def _zapisz(dane):
    """Zapis atomowy – takt i serwis czytają ten plik bez żadnej blokady."""
    PLIK.parent.mkdir(parents=True, exist_ok=True)
    tymczasowy = PLIK.with_suffix(".json.tmp")
    tymczasowy.write_text(
        json.dumps(dane, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tymczasowy.replace(PLIK)


def wczytaj():
    """Ostatni zapis albo None. Uszkodzony plik nie może wywrócić serwisu."""
    try:
        dane = json.loads(PLIK.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return dane if isinstance(dane, dict) else None


def zapisz(obraz, opis, minuty=None, teraz=None):
    """Zgłasza, co ma wisieć na ekranie i do kiedy. Rysuje dopiero takt."""
    teraz = teraz or datetime.now()
    minuty = config.PRZEPIS_MINUTY if minuty is None else minuty
    _zapisz(
        {
            "obraz": str(obraz),
            "opis": opis,
            "od": teraz.isoformat(timespec="seconds"),
            "do": (teraz + timedelta(minutes=minuty)).isoformat(timespec="seconds"),
            "narysowane": False,
        }
    )


def _chwila(dane, pole):
    try:
        return datetime.fromisoformat(dane[pole])
    except (KeyError, TypeError, ValueError):
        return None


def aktywne(teraz=None):
    """Nadpisanie, które wciąż obowiązuje, albo None.

    Zapis sprzed własnej godziny rozpoczęcia uznajemy za nieważny: Pi Zero nie
    ma zegara podtrzymywanego bateryjnie, więc po starcie czas potrafi skoczyć
    wstecz, a nadpisanie nie ma prawa przez to wisieć pół dnia.
    """
    dane = wczytaj()
    if not dane:
        return None
    koniec, poczatek = _chwila(dane, "do"), _chwila(dane, "od")
    if koniec is None:
        return None
    teraz = teraz or datetime.now()
    if poczatek is not None and teraz < poczatek:
        return None
    return dane if teraz < koniec else None


def wygaslo(teraz=None):
    """Czy leży zapis, który już nie obowiązuje – czas wrócić do harmonogramu."""
    return wczytaj() is not None and aktywne(teraz) is None


def oznacz_narysowane():
    """Takt melduje, że przepis jest już na ekranie i nie trzeba go odświeżać."""
    dane = wczytaj()
    if dane:
        _zapisz({**dane, "narysowane": True})


def wyczysc():
    """Zdejmuje nadpisanie. Brak pliku to też poprawny stan."""
    try:
        PLIK.unlink()
    except OSError:
        pass


def zostalo_s(teraz=None):
    """Ile sekund przepis jeszcze zostaje na ekranie (0, gdy nic nie nadpisuje)."""
    dane = aktywne(teraz)
    if not dane:
        return 0
    koniec = _chwila(dane, "do")
    zostalo = int((koniec - (teraz or datetime.now())).total_seconds())
    # Przycięcie do pełnego czasu nadpisania, żeby przestawiony zegar nie
    # wyświetlił licznika na pół doby.
    return max(0, min(zostalo, config.PRZEPIS_MINUTY * 60))


def podsumowanie(teraz=None):
    """Co powiedzieć pytającemu o `/stan`. None, gdy ekran należy do harmonogramu."""
    dane = aktywne(teraz)
    if not dane:
        return None
    return {
        "opis": dane.get("opis", ""),
        "narysowane": bool(dane.get("narysowane")),
        "zostalo_s": zostalo_s(teraz),
    }
