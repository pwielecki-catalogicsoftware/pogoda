#!/usr/bin/env python3
"""Spis przepisów i gotowe strony z prywatnego repozytorium na GitHubie.

Ramka nie klonuje repozytorium przepisów – bierze z niego tylko dwie rzeczy:
**spis treści raz, przy starcie serwisu**, i pojedynczy obraz strony dopiero
wtedy, gdy ktoś naprawdę ją prześle. Całe repozytorium to skany zeszytów,
których na Pi nie ma po co trzymać.

Spis siedzi w pamięci procesu, a jego kopia leży w `output/spis_przepisow.json`.
Kopia jest po to, żeby zakładka działała po restarcie przy padniętej sieci –
Pi Zero uruchamia się szybciej, niż nawiązuje połączenie z Wi-Fi – z tego samego
powodu `git_autopull.py` czeka na sieć do trzech minut.

Strony przyjeżdżają gotowe: PNG 447 × 697 w skali szarości, złamane po częściach
przepisu. Robi je `npm run eksport:ramka` po stronie repozytorium przepisów –
ramka niczego nie renderuje i nie zna się na Markdownie.

Moduł nie importuje `inky` ani `PIL`: korzysta z niego serwis webowy, który
nigdy nie rysuje.
"""

import json
import re
from pathlib import Path
from urllib.parse import quote

import requests

import config

BASE_DIR = Path(__file__).resolve().parent
KOPIA_SPISU = BASE_DIR / "output" / "spis_przepisow.json"
KATALOG_STRON = BASE_DIR / "output" / "przepisy"

API = "https://api.github.com/repos/{repo}/contents/{sciezka}"

# Spis wczytany przy starcie serwisu. None = jeszcze nie udało się go zdobyć.
_spis = None
_ostatni_blad = ""


def _token():
    """Token do prywatnego repozytorium albo pusty łańcuch.

    Brak `secret.py` nie może wywrócić serwisu – na biurku tego pliku bywa brak,
    a zakładka ma wtedy po prostu powiedzieć, czego jej brakuje.
    """
    try:
        import secret
    except ImportError:
        return ""
    return (getattr(secret, "GITHUB_TOKEN", "") or "").strip()


def dostepne():
    """Czy w ogóle jest czym pukać do GitHuba."""
    return bool(_token())


def _sciezka_w_repo(wzgledna):
    """Ścieżka pliku w repozytorium, liczona od katalogu z eksportem.

    Spis przychodzi z sieci, więc traktujemy go jak dane, nie jak instrukcję:
    wychodzenie poza katalog eksportu jest odrzucane.
    """
    wzgledna = str(wzgledna).replace("\\", "/").lstrip("/")
    if not wzgledna or ".." in wzgledna.split("/"):
        raise RuntimeError(f"niedozwolona ścieżka w spisie: {wzgledna!r}")
    return f"{config.PRZEPISY_KATALOG}/{wzgledna}"


def _pobierz(sciezka):
    """Surowa zawartość pliku z repozytorium. Przy niepowodzeniu rzuca wyjątkiem.

    Token idzie w nagłówku i nigdzie go nie logujemy – ani tu, ani w komunikacie
    błędu, który trafia na stronę.
    """
    token = _token()
    if not token:
        raise RuntimeError("brak tokenu GitHuba w secret.py")

    odpowiedz = requests.get(
        API.format(repo=config.PRZEPISY_REPO, sciezka=quote(sciezka, safe="/")),
        params={"ref": config.PRZEPISY_GALAZ},
        headers={
            "Accept": "application/vnd.github.raw",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        timeout=config.PRZEPISY_LIMIT_S,
    )
    if odpowiedz.status_code == 404:
        raise RuntimeError(
            f"brak pliku {sciezka} w repozytorium {config.PRZEPISY_REPO} "
            f"(gałąź {config.PRZEPISY_GALAZ}); czy eksport został wypchnięty?"
        )
    if odpowiedz.status_code in (401, 403):
        raise RuntimeError("GitHub odmówił dostępu – sprawdź token w secret.py")
    odpowiedz.raise_for_status()

    tresc = odpowiedz.content
    if len(tresc) > config.PRZEPISY_MAX_BAJTOW:
        raise RuntimeError(f"plik {sciezka} przekracza dopuszczalny rozmiar")
    return tresc


def pobierz_spis():
    """Świeży spis z GitHuba. Sprawdzamy kształt, bo to dane z sieci."""
    spis = json.loads(_pobierz(_sciezka_w_repo(config.PRZEPISY_SPIS)).decode("utf-8"))
    if not isinstance(spis, dict) or not isinstance(spis.get("przepisy"), list):
        raise RuntimeError("spis.json ma nieoczekiwaną strukturę")
    return spis


def _zapisz_kopie(spis):
    """Kopia zapasowa. Nieudany zapis nie może zepsuć zakładki."""
    try:
        KOPIA_SPISU.parent.mkdir(parents=True, exist_ok=True)
        tymczasowy = KOPIA_SPISU.with_suffix(".json.tmp")
        tymczasowy.write_text(
            json.dumps(spis, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tymczasowy.replace(KOPIA_SPISU)
    except OSError:
        pass


def _wczytaj_kopie():
    try:
        kopia = json.loads(KOPIA_SPISU.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return kopia if isinstance(kopia, dict) else None


def wczytaj_spis(odswiez=False):
    """Zwraca `(spis, ostrzeżenie)`.

    Spis pobieramy **raz, przy starcie serwisu** – potem wraca ten z pamięci
    procesu. `odswiez=True` to ręczny guzik w zakładce, na wypadek gdyby przy
    starcie nie było jeszcze sieci albo doszedł nowy przepis.

    `spis` bywa None, gdy nie udało się go zdobyć ani z sieci, ani z kopii;
    wtedy ostrzeżenie mówi dlaczego.
    """
    global _spis, _ostatni_blad

    if _spis is not None and not odswiez:
        return _spis, ""

    try:
        _spis = pobierz_spis()
        _zapisz_kopie(_spis)
        _ostatni_blad = ""
        return _spis, ""
    except Exception as blad:
        _ostatni_blad = str(blad)

    if _spis is not None:
        # Odświeżenie się nie udało – lepszy spis sprzed chwili niż pusta strona.
        return _spis, f"{_ostatni_blad}; pozostaje poprzedni spis"

    kopia = _wczytaj_kopie()
    if kopia is not None:
        _spis = kopia
        return _spis, f"{_ostatni_blad}; pokazuję ostatnio pobrany spis"

    return None, _ostatni_blad


def znajdz_strone(spis, id_przepisu, nr):
    """Szuka strony w spisie. Zwraca `(przepis, strona)` albo `(None, None)`."""
    for przepis in (spis or {}).get("przepisy", []):
        if przepis.get("id") != id_przepisu:
            continue
        for strona in przepis.get("strony", []):
            if strona.get("nr") == nr:
                return przepis, strona
    return None, None


def opis_strony(przepis, strona):
    """Jednym zdaniem, co leci na ekran – do paska stanu i do komunikatu."""
    tytul = (przepis or {}).get("tytul", "przepis")
    podtytul = (strona or {}).get("podtytul", "")
    nr = (strona or {}).get("nr", 1)
    if len(((przepis or {}).get("strony")) or []) < 2:
        return tytul
    return f"{tytul} – strona {nr}" + (f" [{podtytul}]" if podtytul else "")


def _bezpieczna_nazwa(wzgledna):
    """Płaska nazwa pliku w pamięci podręcznej.

    Nazwa pochodzi ze spisu, czyli z sieci. Spłaszczamy całą ścieżkę do jednego
    członu i przepuszczamy przez filtr znaków: bez tego `..` zapisałoby obraz
    poza katalogiem, a dwa przepisy o tej samej nazwie pliku w różnych działach
    deptałyby sobie po plikach.
    """
    nazwa = re.sub(r"[^A-Za-z0-9._-]+", "-", str(wzgledna).replace("/", "-"))
    nazwa = nazwa.strip("-.")
    return nazwa if nazwa.lower().endswith(".png") else ""


def pobierz_strone(strona):
    """Ściąga PNG strony do `output/przepisy` i zwraca ścieżkę do pliku."""
    wzgledna = str((strona or {}).get("plik", ""))
    nazwa = _bezpieczna_nazwa(wzgledna)
    if not nazwa:
        raise RuntimeError("strona nie wskazuje pliku PNG")

    tresc = _pobierz(_sciezka_w_repo(wzgledna))

    KATALOG_STRON.mkdir(parents=True, exist_ok=True)
    cel = KATALOG_STRON / nazwa
    tymczasowy = cel.with_name(f"{nazwa}.tmp")
    tymczasowy.write_bytes(tresc)
    # Zapis atomowy: takt czyta ten plik bez żadnej blokady i nie ma prawa
    # trafić na połowę obrazu.
    tymczasowy.replace(cel)
    return cel
