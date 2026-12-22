#!/usr/bin/env python3
"""Jeden takt harmonogramu – uruchamiany z crona co minutę.

Skrypt sprawdza, czy bieżący krok sekwencji się wyczerpał. Jeśli nie, kończy się
po ułamku sekundy, nie dotykając ekranu ani nie importując ciężkich modułów.
Jeśli tak – rysuje następny krok.

Dlaczego takt z crona, a nie demon żyjący non stop: proces, który kończy się po
każdym takcie, nie ma jak spuchnąć na 512 MB pamięci, a gdy raz padnie, następna
minuta i tak go naprawi. Demon, który padłby w nocy, zostawiłby zamrożoną ramkę
do rana. Czasy trwania i tak nie mieszczą się w składni crontaba (cykl 35 minut
nie da się zapisać jako `*/35`), więc decyzja siedzi tutaj, a cron tylko tyka.

Uruchomienie z crona:
    * * * * * /home/piter/.virtualenvs/pimoroni/bin/python /home/piter/repo/pogoda/tick.py >> /tmp/tick.log 2>&1

Wymuszenie natychmiastowego przerysowania (użyje tego serwis webowy):
    python tick.py --force

Jednorazowy render zlecony z pilota (zegarka) – nie rusza harmonogramu:
    python tick.py --pokaz prognoza
"""

import sys
from datetime import datetime
from pathlib import Path

import display_schedule as ds
import komenda
import nadpisanie

BASE_DIR = Path(__file__).resolve().parent
LOCK_FILE = BASE_DIR / "output" / ".tick.lock"


def log(message):
    text = f"[tick] {datetime.now():%Y-%m-%d %H:%M:%S} {message}"
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        # konsola bez UTF-8 nie może wywrócić skryptu
        print(text.encode("ascii", "replace").decode("ascii"), flush=True)


class Blokada:
    """Gwarantuje, że tylko jeden takt naraz rysuje po ekranie.

    Render pogody bywa dłuższy niż minuta, a serwis webowy może wywołać takt
    poza kolejnością – dwa procesy piszące jednocześnie po SPI to artefakty
    albo zawieszony ekran.
    """

    def __init__(self, sciezka):
        self.sciezka = sciezka
        self.uchwyt = None
        self.powod = ""

    def __enter__(self):
        try:
            self.sciezka.parent.mkdir(parents=True, exist_ok=True)
            self.uchwyt = open(self.sciezka, "w")
        except OSError as blad:
            # Zwykle plik blokady należy do innego użytkownika: serwis webowy
            # chodzi jako root, cron jako piter albo odwrotnie. Bez tego takt
            # wywracał się tracebackiem, zanim cokolwiek zdążył zalogować.
            self.powod = f"blokada niedostępna ({blad.strerror or blad})"
            return False
        try:
            import fcntl
        except ImportError:
            return True          # Windows – i tak nie ma czym rysować
        try:
            fcntl.flock(self.uchwyt, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.uchwyt.close()
            self.uchwyt = None
            self.powod = "inny takt trwa"
            return False
        return True

    def __exit__(self, *wyjatek):
        if self.uchwyt:
            self.uchwyt.close()
        return False


def renderuj(typ):
    """Rysuje jeden krok. Ciężkie moduły importujemy dopiero tutaj."""
    if typ == "prognoza":
        from config import output_file_forecast, output_png_forecast
        from generate_forecast_html import generate_forecast_html
        from epaper_image_from_html import render_html_to_epaper

        generate_forecast_html(output_file_forecast)
        render_html_to_epaper(output_file_forecast, output_png_forecast)
        return True

    if typ == "zdjecie":
        from epaper_image_from_image import display_random_from_folder

        wyswietlone = display_random_from_folder()
        if wyswietlone is None:
            log("brak zdjęć w katalogu – nic nie pokazano")
            return False
        log(f"pokazano zdjęcie: {wyswietlone.name}")
        return True

    log(f"nieznany typ kroku: {typ}")
    return False


def rysuj_nadpisanie(dane):
    """Wrzuca na ekran obraz spoza harmonogramu: stronę przepisu albo rozkład jazdy.

    Po narysowaniu zostawiamy znacznik `narysowane`, żeby kolejne takty nie
    przerysowywały tego samego do końca nadpisania. Jedno przesłanie to jedno
    odświeżenie panelu, nie sześćdziesiąt. Zwraca, czy obraz trafił na ekran.
    """
    obraz = Path(dane.get("obraz", ""))
    opis = dane.get("opis", "") or obraz.name
    rozklad_jazdy = dane.get("rodzaj") == nadpisanie.ROZKLAD

    if not rozklad_jazdy and not obraz.is_file():
        log(f"nadpisanie: brak pliku {obraz} – usuwam zlecenie")
        nadpisanie.wyczysc()
        return False

    log(f"nadpisanie: {opis}")
    try:
        # Ciężkie moduły dopiero tutaj – takt bez roboty ma się kończyć
        # po ułamku sekundy.
        from epaper_image_from_image import display_on_epaper

        if rozklad_jazdy:
            # Rysowany teraz, a nie przy zleceniu: godzina odjazdów liczy się
            # od chwili wyświetlenia.
            import rozklad_obraz

            obraz = rozklad_obraz.narysuj()
            przygotuj = rozklad_obraz.wczytaj_na_panel
        else:
            from image_prep import prepare_recipe as przygotuj

        display_on_epaper(obraz, przygotuj=przygotuj)
    except Exception as blad:
        log(f"nadpisanie: render nie powiódł się: {blad}")
        # Usuwamy zlecenie zamiast powtarzać je co minutę: nieudany render
        # nie ma prawa ani zużywać panelu, ani blokować ramki na godzinę.
        nadpisanie.wyczysc()
        return False

    nadpisanie.oznacz_narysowane()
    return True


def pokaz_rozklad():
    """Rozkład jazdy zlecony z zegarka.

    Inaczej niż prognoza i zdjęcie nie znika przy najbliższym kroku: wisi przez
    `ROZKLAD_MINUTY`, tym samym mechanizmem co przepis.
    """
    import rozklad

    if not rozklad.dostepny():
        # Sprawdzamy, zanim ruszymy ekran – brak danych nie ma prawa zdjąć
        # przepisu, który właśnie wisi.
        log("pilot: brak danych rozkładu na dziś")
        komenda.zapisz_wynik(komenda.BLAD, "brak danych rozkładu")
        return 0

    nadpisanie.zapisz_rozklad()
    udalo_sie = rysuj_nadpisanie(nadpisanie.wczytaj())
    komenda.zapisz_wynik(komenda.GOTOWE if udalo_sie else komenda.BLAD,
                         "" if udalo_sie else "nie udało się narysować")
    return 0


def argument(nazwa):
    """Wartość stojąca w argv za przełącznikiem, albo None."""
    try:
        return sys.argv[sys.argv.index(nazwa) + 1]
    except (ValueError, IndexError):
        return None


def pokaz_z_pilota(typ):
    """Jednorazowy render zlecony z zegarka.

    Harmonogram zostaje nietknięty – stanu sekwencji nie zapisujemy, więc ramka
    wraca do swojego rytmu przy najbliższym takcie, który uzna bieżący krok za
    wyczerpany. Wynik zostaje w komenda.json, bo zegarek dawno zgasł i nie ma go
    komu podać od razu.
    """
    if typ not in ds.TYPY:
        log(f"pilot: nieznany rodzaj widoku: {typ}")
        komenda.zapisz_wynik(komenda.BLAD, "nieznany rodzaj widoku")
        return 0

    log(f"pilot: {typ}")
    try:
        udalo_sie = renderuj(typ)
    except Exception as blad:
        log(f"pilot: render nie powiódł się: {blad}")
        komenda.zapisz_wynik(komenda.BLAD, str(blad))
        return 0

    komenda.zapisz_wynik(komenda.GOTOWE if udalo_sie else komenda.BLAD,
                         "" if udalo_sie else "nie udało się narysować")
    return 0


def main():
    wymuszenie = "--force" in sys.argv
    pokaz = argument("--pokaz")

    blokada = Blokada(LOCK_FILE)
    with blokada as wolne:
        if not wolne:
            log(f"{blokada.powod} – pomijam")
            if pokaz:
                komenda.zapisz_wynik(komenda.BLAD, blokada.powod)
            return 0

        if pokaz == nadpisanie.ROZKLAD:
            return pokaz_rozklad()

        if pokaz:
            # Pilot prosi wprost o co innego, więc nadpisanie ustępuje. Inaczej
            # przepis wróciłby na ekran przy najbliższym takcie i zegarek
            # wyglądałby na zepsuty.
            nadpisanie.wyczysc()
            return pokaz_z_pilota(pokaz)

        trwajace = nadpisanie.aktywne()
        if trwajace:
            if trwajace.get("narysowane"):
                return 0  # wisi na ekranie i ma wisieć – nie dotykamy panelu
            rysuj_nadpisanie(trwajace)
            return 0

        if nadpisanie.wygaslo():
            # Czas minął: sprzątamy i wracamy do harmonogramu od razu, zamiast
            # czekać, aż wyczerpie się krok, który przeleżał pod spodem.
            # Przy kroku dłuższym niż godzina przepis wisiałby dalej.
            nadpisanie.wyczysc()
            log("nadpisanie: czas minął – wracam do harmonogramu")
            wymuszenie = True

        krok, indeks, sekwencja, powod = ds.co_teraz()

        if krok is None and not wymuszenie:
            return 0
        if krok is None:
            indeks = indeks % len(sekwencja)
            krok, powod = sekwencja[indeks], "wymuszone"

        log(f"krok {indeks + 1}/{len(sekwencja)}: {krok['typ']} "
            f"na {krok['minuty']} min ({powod})")

        # Stan zapisujemy niezależnie od wyniku renderu. Gdyby zapis zależał od
        # powodzenia, pusty katalog zdjęć zatrzymałby sekwencję na zawsze i ramka
        # nigdy nie doszłaby do prognozy.
        ds.zapisz_stan(indeks, sekwencja)

        try:
            renderuj(krok["typ"])
        except Exception as blad:
            log(f"render nie powiódł się: {blad}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
