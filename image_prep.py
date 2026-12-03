"""Przygotowanie zdjęcia do wyświetlenia na e-papierze osadzonym w ramce.

Moduł celowo nie importuje `inky`, żeby dało się go uruchomić i obejrzeć wynik
na zwykłym komputerze – patrz blok `__main__` na końcu pliku.
"""

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

import config


def okno_blendy(panel_size=None):
    """Zwraca `(panel_size, (left, top), window)` – gdzie na panelu widać obraz.

    Wyliczenie siedzi osobno, bo korzystają z niego dwie drogi: zdjęcia
    (kadrowane „cover”) i strony przepisów (obracane na sztorc). Offsety blendy
    dobrano doświadczalnie na sprzęcie – patrz `BLEND_*` w `config.py`.
    """
    panel_size = tuple(panel_size or config.PANEL_SIZE)
    left, top = config.BLEND_LEFT, config.BLEND_TOP

    if panel_size != tuple(config.PANEL_SIZE):
        # Inny model ekranu niż ten, na którym mierzono blendę – przeskaluj offsety,
        # żeby zdjęcie nie wyszło poza panel. Wartości i tak trzeba zmierzyć na nowo.
        sx = panel_size[0] / config.PANEL_SIZE[0]
        sy = panel_size[1] / config.PANEL_SIZE[1]
        left, top = round(left * sx), round(top * sy)
        window = (
            panel_size[0] - left - round(config.BLEND_RIGHT * sx),
            panel_size[1] - top - round(config.BLEND_BOTTOM * sy),
        )
    else:
        window = config.VISIBLE_SIZE

    return panel_size, (left, top), window


def prepare_photo(path, panel_size=None):
    """Zwraca obraz w rozmiarze panelu, ze zdjęciem wkadrowanym w okno blendy.

    Zdjęcie jest kadrowane metodą "cover": wypełnia całe widoczne okno, a nadmiar
    zostaje obcięty – bez czarnych pasów i bez rozciągania proporcji. Obszar pod
    blendą zostaje czarny, bo i tak go nie widać.
    """
    panel_size, (left, top), window = okno_blendy(panel_size)

    image = Image.open(path)

    # Każe libjpeg zdekodować JPEG od razu w zmniejszonej skali. Bez tego zdjęcie
    # 6000x4000 zajmuje 72 MB w pamięci, a Pi Zero 2 W ma jej 512 MB.
    image.draft("RGB", window)

    # Aparat zapisuje orientację w EXIF zamiast obracać piksele.
    image = ImageOps.exif_transpose(image)
    image = image.convert("RGB")

    image = ImageOps.fit(
        image, window, method=Image.LANCZOS, centering=config.PHOTO_CENTERING
    )

    # Po tak dużej redukcji obraz jest miękki; e-papier dodatkowo zjada detal.
    radius, percent, threshold = config.PHOTO_UNSHARP
    image = image.filter(ImageFilter.UnsharpMask(radius, percent, threshold))

    if config.PHOTO_CONTRAST != 1.0:
        image = ImageEnhance.Contrast(image).enhance(config.PHOTO_CONTRAST)

    canvas = Image.new("RGB", panel_size, (0, 0, 0))
    canvas.paste(image, (left, top))
    return canvas


def prepare_recipe(path, panel_size=None):
    """Zwraca obraz w rozmiarze panelu ze stroną przepisu postawioną na sztorc.

    Przepis jest jedyną rzeczą, którą ramka pokazuje w pionie – normalnie
    pracuje poziomo. Strona przyjeżdża z repozytorium przepisów już gotowa:
    447 × 697 pikseli, czyli okno blendy przekręcone o ćwierć obrotu. Zostaje
    ją tylko obrócić i wstawić na miejsce.

    W odróżnieniu od zdjęć **niczego nie kadrujemy i nie wyostrzamy**: ucięty
    wiersz przepisu to ucięty składnik, a unsharp na piśmie robi obwódki.
    Tło jest białe, nie czarne – strona to biała kartka, więc gdyby blenda
    odsłoniła skrawek panelu, nikt tego nie zauważy.
    """
    panel_size, (left, top), window = okno_blendy(panel_size)

    image = Image.open(path)
    image = image.convert("RGB")
    # Dodatni kąt to w PIL obrót przeciwnie do ruchu wskazówek zegara.
    image = image.rotate(config.PRZEPIS_OBROT, expand=True)

    if image.size != tuple(window):
        # Rozjazd rozmiarów: albo eksport po drugiej stronie zmienił format
        # strony, albo ekran jest inny niż ten, na którym mierzono blendę.
        # Wpisujemy całość w okno z zachowaniem proporcji – lepiej mniejsze
        # pismo niż ucięty wiersz.
        image = ImageOps.contain(image, window, method=Image.LANCZOS)

    canvas = Image.new("RGB", panel_size, (255, 255, 255))
    canvas.paste(
        image,
        (
            left + (window[0] - image.size[0]) // 2,
            top + (window[1] - image.size[1]) // 2,
        ),
    )
    return canvas


if __name__ == "__main__":
    import sys
    from pathlib import Path

    argumenty = [a for a in sys.argv[1:] if not a.startswith("--")]
    przepis = "--przepis" in sys.argv

    if not argumenty:
        print("Uzycie: python image_prep.py <obraz> [plik_wynikowy.png] [--przepis]")
        print("  --przepis: strona przepisu obracana na sztorc, zamiast zdjecia")
        raise SystemExit(1)

    source = Path(argumenty[0])
    target = Path(argumenty[1]) if len(argumenty) > 1 else source.with_name(
        f"{source.stem}_podglad.png"
    )
    # Podglad dokladnie tego, co pojdzie na panel – na Pi nie ma jak tego obejrzec.
    (prepare_recipe if przepis else prepare_photo)(source).save(target)
    print(f"Zapisano podglad: {target}")
