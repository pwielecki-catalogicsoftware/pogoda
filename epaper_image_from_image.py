from pathlib import Path

from inky.auto import auto

import config
import historia_zdjec
from image_prep import prepare_photo, rozloz_na_tusze

# Bazowy katalog skryptu — to zapewni poprawne działanie, gdy cron uruchamia skrypt
BASE_DIR = Path(__file__).resolve().parent
img_folder = BASE_DIR / "static" / "images"

def display_on_epaper(png_path, saturation=None, przygotuj=None):
    """
    Wyświetla obraz na Inky Impression (auto-detekcja modelu),
    wpasowany w okno widoczne spod blendy ramki.

    `przygotuj` decyduje, jak obraz trafia w to okno. Domyślnie `prepare_photo`,
    czyli kadrowanie „cover” dla zdjęć. Strony przepisów podstawiają tu
    `prepare_recipe` – obracają stronę na sztorc, niczego nie obcinając.
    """
    if saturation is None:
        saturation = config.PHOTO_SATURATION

    inky = auto(ask_user=False, verbose=True)  # wykrywa Twój ekran
    inky.set_border(inky.BLACK)

    image = (przygotuj or prepare_photo)(png_path, inky.resolution)
    if przygotuj is None and type(inky).__module__.endswith("inky_e673"):
        # Tylko Spectra 6 – na innym panelu numery tuszy znaczą co innego.
        image = rozloz_na_tusze(image)

    try:
        inky.set_image(image, saturation=saturation)
    except TypeError:
        # starsze wersje biblioteki nie mają parametru saturation
        inky.set_image(image)

    inky.show()

def pick_random_image(folder=img_folder, exts=(".png", ".jpg", ".jpeg")):
    """Zwraca losowy plik obrazu z folderu lub None jeśli folder nie istnieje / jest pusty.

    Losowanie omija ostatnio pokazane zdjęcia – patrz historia_zdjec.
    """
    p = Path(folder)
    if not p.exists() or not p.is_dir():
        # Folder nie istnieje — nie nadpisujemy wygenerowanego obrazu
        return None
    images = [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in exts]
    if not images:
        # Brak plików — nic nie robimy
        return None
    return historia_zdjec.wybierz(images, historia_zdjec.wczytaj())


def display_random_from_folder(folder=img_folder, exts=(".png", ".jpg", ".jpeg"), saturation=None):
    """Wybiera losowy obraz i wyświetla go. Zwraca ścieżkę do wyświetlonego pliku albo None, jeśli pominięto."""
    png_path = pick_random_image(folder, exts)
    if png_path is None:
        return None
    try:
        display_on_epaper(png_path, saturation=saturation)
        # zapamiętujemy dopiero to, co naprawdę trafiło na ekran
        historia_zdjec.zapamietaj(png_path.name)
        return png_path
    except Exception as e:
        print(f"Nie udało się wyświetlić {png_path}: {e}")
        return None


if __name__ == "__main__":
    displayed = display_random_from_folder()
    if displayed is None:
        print(f"Brak obrazów w katalogu {img_folder}; pomijam wyświetlenie (cron).")
    else:
        print(f"Wybrano i wyświetlono obraz: {displayed}")
