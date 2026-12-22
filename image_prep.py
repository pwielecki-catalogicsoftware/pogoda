"""Przygotowanie zdjęcia do wyświetlenia na e-papierze osadzonym w ramce.

Moduł celowo nie importuje `inky`, żeby dało się go uruchomić i obejrzeć wynik
na zwykłym komputerze – patrz blok `__main__` na końcu pliku.
"""

import io

import numpy
from PIL import Image, ImageCms, ImageEnhance, ImageFilter, ImageOps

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


def do_srgb(image, profil):
    """Przelicza zdjęcie na sRGB według wbudowanego profilu.

    iPhone zapisuje zdjęcia w Display P3. Bez przeliczenia te same liczby czytane
    jako sRGB dają kolory bledsze niż w oryginale. Uszkodzony profil ignorujemy.
    """
    if profil:
        try:
            return ImageCms.profileToProfile(
                image, ImageCms.ImageCmsProfile(io.BytesIO(profil)),
                ImageCms.createProfile("sRGB"), outputMode="RGB",
            )
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass
    return image.convert("RGB")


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
    # Prosimy o dwukrotność okna, żeby właściwe zmniejszanie zrobił LANCZOS.
    image.draft("RGB", (window[0] * 2, window[1] * 2))
    profil = image.info.get("icc_profile")

    # Aparat zapisuje orientację w EXIF zamiast obracać piksele.
    image = ImageOps.exif_transpose(image)
    image = do_srgb(image, profil)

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


# Czyste kolory, po których inky.set_image() rozpoznaje tusze – kolejność jak w TUSZE.
KOLORY_INKY = (0, 0, 0, 255, 255, 255, 255, 255, 0, 255, 0, 0, 0, 0, 255, 0, 255, 0)


def _liniowo(srgb):
    """sRGB 0–255 na natężenie światła 0–1."""
    c = numpy.asarray(srgb, dtype="float32") / 255
    return numpy.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _do_dyfuzji(swiatlo):
    """Światło na (jasność, Cb, Cr), z jasnością ściśniętą o PHOTO_WAGA_JASNOSCI.

    Pillow wybiera tusz o najmniejszej odległości w podanych trzech kanałach.
    Ściśnięta jasność sprawia, że o wyborze mocniej decyduje barwa, więc szarość
    składa się z czerni i bieli, a nie z zieleni i niebieskiego.
    """
    x = swiatlo ** (1 / config.PHOTO_GAMMA)
    y = x @ numpy.array([0.299, 0.587, 0.114], dtype="float32")
    kanaly = numpy.stack([
        127.5 + 255 * config.PHOTO_WAGA_JASNOSCI * (y - 0.5),
        127.5 + 127.5 * (x[..., 2] - y) / 0.886,
        127.5 + 127.5 * (x[..., 0] - y) / 0.701,
    ], axis=-1)
    return numpy.rint(kanaly.clip(0, 255)).astype("uint8")


def czarno_biale(image):
    barwa = numpy.asarray(image.resize((100, 60)).convert("YCbCr"), dtype="float32")
    return numpy.abs(barwa[..., 1:] - 128).mean() < config.PHOTO_PROG_CZARNO_BIALE


def rozloz_na_tusze(image):
    """Rozkłada obraz RGB na sześć tuszy Spectra 6, gotowy dla inky.set_image().

    Zastępuje rozkład z biblioteki, która liczy na wyidealizowanych kolorach.
    Wynik ma tryb "P" i dokładnie sześć czystych kolorów, więc biblioteka tylko
    przepisuje numery tuszy i niczego już nie rozprasza.
    """
    tusze = _liniowo(config.TUSZE)
    czern = float(tusze[0].mean())
    if czarno_biale(image):
        tusze = tusze[:2]

    # Czerń panelu nie jest zerem: ściskamy zakres, żeby cienie nie zlały się w plamę.
    swiatlo = _liniowo(numpy.asarray(image.convert("RGB"))) * (1 - czern) + czern

    paleta = Image.new("P", (1, 1))
    paleta.putpalette(_do_dyfuzji(tusze).tobytes())
    wynik = Image.fromarray(_do_dyfuzji(swiatlo)).quantize(
        len(tusze), palette=paleta, dither=Image.Dither.FLOYDSTEINBERG
    )
    wynik.putpalette(KOLORY_INKY)
    return wynik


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
    if przepis:
        podglad = prepare_recipe(source)
    else:
        # Kolory tuszy zamiast czystych – tak zdjęcie wygląda na panelu.
        podglad = rozloz_na_tusze(prepare_photo(source))
        podglad.putpalette([k for tusz in config.TUSZE for k in tusz])
    podglad.save(target)
    print(f"Zapisano podglad: {target}")
