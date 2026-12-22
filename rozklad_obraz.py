#!/usr/bin/env python3
"""Rysuje rozkład jazdy w oknie blendy.

Obraz ma paletę z dokładnie sześciu czystych tuszy. Sterownik Inky rozpoznaje
taki plik i nie rozprasza go, więc litery są ostre, bez ziarna, które dostałyby
po drodze przewidzianej dla zdjęć.

Moduł nie importuje `inky`. Podgląd na PC:
    python rozklad_obraz.py [RRRR-MM-DDTHH:MM] [plik.png]
"""

from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import config
import rozklad

CZCIONKI = Path(config.BASE_DIR) / "static" / "fonts"

# Kolejność i wartości jak DESATURATED_PALETTE w sterowniku Inky.
CZARNY, BIALY, ZOLTY, CZERWONY, NIEBIESKI, ZIELONY = range(6)
TUSZE = (0, 0, 0, 255, 255, 255, 255, 255, 0, 255, 0, 0, 0, 0, 255, 0, 255, 0)

# Barwy WTP (`rozklad.BARWY`) przełożone na tusze: (tło, cyfry). Fioletu ramka nie
# ma, więc zwykłe autobusy dostają szachownicę czerwonego z niebieskim.
FIOLET = (CZERWONY, NIEBIESKI)
TUSZE_TYPU = {
    "tramwaj": (CZERWONY, BIALY),
    "zwykla": (FIOLET, BIALY),
    "przyspieszona": (CZERWONY, BIALY),
    "strefowa": (ZIELONY, BIALY),
    "lokalna": (NIEBIESKI, BIALY),
    "nocna": (CZARNY, BIALY),
    "S1": (CZERWONY, BIALY),
    "S2": (NIEBIESKI, BIALY),
    "S3": (ZOLTY, CZARNY),
    "S4": (ZIELONY, BIALY),
    "S40": (ZIELONY, BIALY),
    "kolej": (ZIELONY, BIALY),
}

MARGINES = 16
NAGLOWEK_H = 48
ODSTEP_KOLUMN = 22
PISMO_MAX, PISMO_MIN = 25, 11
JEDNA_KOLUMNA_DO = 7        # od ośmiu linii pismo w jednej kolumnie robi się za małe


def czcionka(odmiana, rozmiar):
    return ImageFont.truetype(str(CZCIONKI / f"Nunito-{odmiana}.ttf"), int(rozmiar))


def przytnij(rysuj, tekst, font, szerokosc):
    """Skraca napis wielokropkiem, żeby kierunek nie wjechał w godziny."""
    if rysuj.textlength(tekst, font=font) <= szerokosc:
        return tekst
    while tekst and rysuj.textlength(tekst + "…", font=font) > szerokosc:
        tekst = tekst[:-1]
    return tekst.rstrip() + "…"


def uloz_godziny(rysuj, czasy, zjazdy, rozmiar, szerokosc):
    """Pełna godzina raz, potem same minuty: „14:52 57  15:04 11z”.
    Litera „z” to zjazd do zajezdni, jak w rozkładach na przystankach.

    Co się nie mieści, przechodzi do następnego wiersza – ucięty kurs byłby
    kursem, o którym nikt się nie dowie. Zwraca `[(x, wiersz, napis, czcionka, czas)]`.
    """
    zwykla, gruba = czcionka("SemiBold", rozmiar), czcionka("ExtraBold", rozmiar)
    napisy, x, rzad, poprzednia = [], 0, 0, None
    for czas in czasy:
        nowa = czas.hour != poprzednia
        napis, font = (f"{czas:%H:%M}", gruba) if nowa else (f"{czas:%M}", zwykla)
        if czas in zjazdy:
            napis += "z"
        if napisy:
            x += rozmiar * (0.7 if nowa else 0.4)
        dlugosc = rysuj.textlength(napis, font=font)
        if x and x + dlugosc > szerokosc:
            x, rzad = 0, rzad + 1
        napisy.append((x, rzad, napis, font, czas))
        x += dlugosc
        poprzednia = czas.hour
    return napisy


def dopisz_dalsze(rysuj, p, napisy, rozmiar, szerokosc):
    """Rzadka linia: za jedynym odjazdem w oknie dopisuje następne.

    Tylko tyle, ile wejdzie w ten sam wiersz tym samym pismem – układ ekranu jest
    już policzony i nie ma prawa się przez to zmienić. Zwraca `(kierunek, napisy)`.
    """
    kursy = list(p["kursy"])
    for kurs in p["dalsze"]:
        proba = uloz_godziny(rysuj, sorted({c for c, _ in kursy + [kurs]}),
                             p["zjazdy"], rozmiar, szerokosc)
        if proba[-1][1] > 0:
            break
        kursy.append(kurs)
        napisy = proba
    return rozklad.opis_kierunku(kursy), napisy


def plytka(plotno, prostokat, tlo):
    """Zaokrąglone tło pod numer. Dwa tusze w `tlo` mieszają się w szachownicę."""
    x0, y0, x1, y1 = (int(v) for v in prostokat)
    w, h = x1 - x0 + 1, y1 - y0 + 1
    a, b = tlo if isinstance(tlo, tuple) else (tlo, tlo)
    wzor = Image.frombytes("P", (w, h), bytes(
        b if (i + j) % 2 else a for j in range(h) for i in range(w)))
    maska = Image.new("1", (w, h))
    ImageDraw.Draw(maska).rounded_rectangle((0, 0, w - 1, h - 1), 5, fill=1)
    plotno.paste(wzor, (x0, y0), maska)


def ramka(rysuj, x, y, napis, font, rozmiar):
    """Obwódka wokół godziny – tak oznaczamy ostatni kurs dnia."""
    rysuj.rounded_rectangle(
        (x - 4, y - rozmiar * 0.5, x + rysuj.textlength(napis, font=font) + 3,
         y + rozmiar * 0.5), 4, outline=CZARNY, width=2)


def uloz(rysuj, pozycje, szerokosc, wysokosc, kolumn):
    """Największe pismo, przy którym wszystkie pozycje mieszczą się w kolumnach.

    Zwraca `(rozmiar, szerokość numeru, [(kolumna, y, wysokość, godziny)])`.
    """
    rozmiar = PISMO_MAX
    while True:
        numer = czcionka("ExtraBold", rozmiar * 1.1)
        numer_w = max(rysuj.textlength(p["linia"], font=numer) for p in pozycje) + 12
        uklad, kolumna, y = [], 0, 0
        for p in pozycje:
            napisy = uloz_godziny(rysuj, p["czasy"], p["zjazdy"], rozmiar,
                                  szerokosc - numer_w - 8)
            h = round(rozmiar * (2.2 + napisy[-1][1] * 1.05))
            if y and y + h > wysokosc:
                kolumna, y = kolumna + 1, 0
            uklad.append((kolumna, y, h, napisy))
            y += h
        if kolumna < kolumn or rozmiar <= PISMO_MIN:
            return rozmiar, numer_w, uklad
        rozmiar -= 0.5


def obraz(teraz=None, dane=None):
    """Gotowy obraz w rozmiarze panelu, w palecie sześciu tuszy."""
    teraz = teraz or datetime.now()
    pozycje = rozklad.odjazdy(teraz, dane=dane)

    plotno = Image.new("P", tuple(config.PANEL_SIZE), BIALY)
    plotno.putpalette(TUSZE)
    rysuj = ImageDraw.Draw(plotno)
    rysuj.fontmode = "1"        # bez wygładzania: półtony i tak nie mają tuszu

    lewa = config.BLEND_LEFT + MARGINES
    prawa = config.BLEND_LEFT + config.VISIBLE_SIZE[0] - MARGINES
    gora = config.BLEND_TOP
    dol = config.BLEND_TOP + config.VISIBLE_SIZE[1]

    srodek = gora + NAGLOWEK_H // 2 + 2
    rysuj.text((lewa, srodek), "Odjazdy", font=czcionka("Bold", 28),
               fill=CZARNY, anchor="lm")
    rysuj.text((prawa, srodek), f"od {teraz:%H:%M}, {config.ROZKLAD_OKNO_MINUTY} min",
               font=czcionka("SemiBold", 20), fill=CZARNY, anchor="rm")
    rysuj.line((lewa, gora + NAGLOWEK_H, prawa, gora + NAGLOWEK_H), fill=CZARNY, width=2)

    if not pozycje:
        rysuj.text(((lewa + prawa) // 2, (gora + dol) // 2),
                   "W ciągu najbliższej godziny nic nie odjeżdża",
                   font=czcionka("SemiBold", 24), fill=CZARNY, anchor="mm")
        return plotno

    kolumn = 1 if len(pozycje) <= JEDNA_KOLUMNA_DO else 2
    poczatek = gora + NAGLOWEK_H + 5
    szerokosc = (prawa - lewa - ODSTEP_KOLUMN * (kolumn - 1)) // kolumn
    rozmiar, numer_w, uklad = uloz(rysuj, pozycje, szerokosc, dol - poczatek - 4, kolumn)

    sa_ostatnie = sa_zjazdy = False
    for pozycja, (kolumna, y, h, napisy) in zip(pozycje, uklad):
        kierunek, napisy = dopisz_dalsze(rysuj, pozycja, napisy, rozmiar,
                                         szerokosc - numer_w - 8)
        pozycja = {**pozycja, "kierunek": kierunek}
        sa_ostatnie |= any(n[4] in pozycja["ostatnie"] for n in napisy)
        sa_zjazdy |= any(n[4] in pozycja["zjazdy"] for n in napisy)
        x = lewa + kolumna * (szerokosc + ODSTEP_KOLUMN)
        rysuj_pozycje(plotno, rysuj, pozycja, x, poczatek + y, x + szerokosc, h,
                      rozmiar, numer_w, napisy)

    # Objaśnienia tylko wtedy, gdy jest co objaśniać.
    font = czcionka("SemiBold", 16)
    x = lewa + 150
    if sa_ostatnie:
        ramka(rysuj, x, srodek, "ostatni kurs", font, 20)
        rysuj.text((x, srodek), "ostatni kurs", font=font, fill=CZARNY, anchor="lm")
        x += rysuj.textlength("ostatni kurs", font=font) + 20
    if sa_zjazdy:
        rysuj.text((x, srodek), "z – do zajezdni", font=font, fill=CZARNY, anchor="lm")
    return plotno


def rysuj_pozycje(plotno, rysuj, p, x, y, prawa, h, rozmiar, numer_w, napisy):
    """Jedna linia: numer w kolorze, obok kierunek z przystankiem, pod nim godziny."""
    tlo, cyfry = TUSZE_TYPU[p["typ"]]
    plytka(plotno, (x, y + 3, x + numer_w, y + h - 3), tlo)
    rysuj.text((x + numer_w / 2, y + h / 2), p["linia"],
               font=czcionka("ExtraBold", rozmiar * 1.1), fill=cyfry, anchor="mm")

    tekst_x = x + numer_w + 8
    opis = czcionka("SemiBold", max(12, rozmiar * 0.84))
    gorny = y + rozmiar * 0.6
    kierunek = przytnij(rysuj, p["kierunek"], opis, prawa - tekst_x)
    rysuj.text((tekst_x, gorny), kierunek, font=opis, fill=CZARNY, anchor="lm")
    # Przystanek tylko wtedy, gdy zostało miejsce – kierunek jest ważniejszy.
    if rysuj.textlength(kierunek + "   " + p["przystanek"], font=opis) <= prawa - tekst_x:
        rysuj.text((prawa, gorny), p["przystanek"], font=opis, fill=CZARNY, anchor="rm")

    for przesuniecie, rzad, napis, font, czas in napisy:
        gdzie = (tekst_x + przesuniecie, y + rozmiar * (1.57 + rzad * 1.05))
        if czas in p["ostatnie"]:
            ramka(rysuj, *gdzie, napis, font, rozmiar)
        rysuj.text(gdzie, napis, font=font, fill=CZARNY, anchor="lm")


def narysuj(teraz=None, plik=None, dane=None):
    """Zapisuje obraz do pliku i zwraca jego ścieżkę."""
    plik = Path(plik or config.ROZKLAD_PNG)
    plik.parent.mkdir(parents=True, exist_ok=True)
    obraz(teraz, dane).save(plik)
    return plik


def wczytaj_na_panel(plik, rozdzielczosc=None):
    """Podaje obraz sterownikowi bez przeróbek – konwersja do RGB zgubiłaby
    paletę, a z nią ostre litery."""
    gotowy = Image.open(plik)
    gotowy.load()
    return gotowy


if __name__ == "__main__":
    import sys

    kiedy = datetime.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else None
    print(narysuj(kiedy, sys.argv[2] if len(sys.argv) > 2 else None))
