# plik konfiguracyjny zawierający postawowe stałe stosowane w projekcie

import os

# lokalizacja folderu, w którym jest ten plik config.py
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# lokalizacja pliku docelowego
output_file_current = f"{BASE_DIR}{os.sep}output{os.sep}pogoda_teraz.html"
output_file_forecast = f"{BASE_DIR}{os.sep}output{os.sep}pogoda_potem.html"

output_png_current = f"{BASE_DIR}{os.sep}output{os.sep}pogoda_teraz.png"
output_png_forecast = f"{BASE_DIR}{os.sep}output{os.sep}pogoda_potem.png"


# Współrzędne dla Komputerowej 8 w Warszawie
LAT = "52.2091"
LON = "20.9835"

UNITS = "metric"
LANG = "pl"

BASE_URL = "https://api.openweathermap.org/data/2.5/"



# --- Blenda ramki -------------------------------------------------------------
# Ekran jest przyklejony do płytki niesymetrycznie, więc po osadzeniu w ramce
# passe-partout zasłania nierówno: z lewej więcej niż z prawej, u góry sporo,
# u dołu nic. Wartości dobrane doświadczalnie na sprzęcie.
#
# Wartości nie są przeliczone z CSS-a "na papierze", tylko ZMIERZONE na gotowym
# renderze pogody (output/pogoda_potem.png): prostokąt tła zajmuje tam dokładnie
# x 55..751, y 33..479. Zdjęcia mają trafiać w ten sam prostokąt co do piksela.
#
# UWAGA: te same offsety są zapisane procentowo w static/style.css
# (`margin: 4.1% 6% 0% 6.875%`) dla ekranów pogody. CSS nie czyta tego pliku –
# zmieniając jedno, popraw drugie i przepuść check_frame_geometry.py.

PANEL_SIZE = (800, 480)          # natywna rozdzielczość Inky Impression 7.3"

BLEND_LEFT = 55                  # 6.875% z 800
BLEND_RIGHT = 48                 # 6% z 800
BLEND_TOP = 33                   # 4.1% z 800 – w CSS margin % liczy się od szerokości
BLEND_BOTTOM = 0                 # ekran sięga dolnej krawędzi okna ramki

# Widoczne okno: 697 x 447 px, proporcja 1.559 (panel ma 1.667, zdjęcia 3:2 – 1.500)
VISIBLE_SIZE = (
    PANEL_SIZE[0] - BLEND_LEFT - BLEND_RIGHT,
    PANEL_SIZE[1] - BLEND_TOP - BLEND_BOTTOM,
)

# --- Przygotowanie zdjęć pod e-papier -----------------------------------------
# Kadrowanie "cover": zdjęcie wypełnia całe okno, nadmiar jest obcinany.
# Pion centrujemy powyżej środka, bo twarze rzadko wypadają w połowie kadru.
PHOTO_CENTERING = (0.5, 0.4)

# Parametry dobrane na oko – do przetestowania na ramce i podkręcenia.
PHOTO_UNSHARP = (1.2, 80, 3)     # promień, siła %, próg – po redukcji 6000 -> 800 px
PHOTO_CONTRAST = 1.15            # 1.0 = bez zmian; paleta e-papieru spłaszcza kontrast
PHOTO_SATURATION = 0.5           # przekazywane do inky.set_image()

# Ile ostatnio pokazanych zdjęć omijamy przy losowaniu. Bez tego ta sama
# fotografia potrafi wrócić na ekran zaraz po tym, jak z niego zeszła.
ZDJECIA_BEZ_POWTORKI = 10

# --- Pilot: komendy z zegarka -------------------------------------------------
# Zegarek wysyła jednorazowe zlecenie „pokaż to teraz". Render nie rusza
# harmonogramu – sekwencja odzyskuje ekran przy najbliższym takcie, który uzna
# bieżący krok za wyczerpany.

POKAZ_ODSTEP_S = 60        # minimalny odstęp między zleceniami: każde z nich to
                           # pełne odświeżenie panelu, a pilot kusi do klikania
POKAZ_MAX_CZAS_S = 180     # po tylu sekundach zlecenie bez wyniku uznajemy za
                           # przepadłe – inaczej zabity render blokowałby pilota

# --- Takt odpalany z serwisu webowego -----------------------------------------
# Serwis sam nigdy nie rysuje – odpala tick.py w osobnym procesie. Musi to zrobić
# TYM SAMYM interpreterem, co cron: `inky` i reszta sprzętowych bibliotek siedzą
# w wirtualnym środowisku, a serwis bywa uruchamiany systemowym pythonem. Wtedy
# render z przycisku wywracał się na imporcie, podczas gdy takt z crona rysował
# normalnie – przycisk wyglądał na martwy.
#
# Ścieżka obowiązuje tylko wtedy, gdy istnieje. Na biurku jej nie ma, więc tam
# zadziała interpreter, którym uruchomiono serwis.

PYTHON_BIN = "/home/piter/.virtualenvs/pimoroni/bin/python"

# Dokąd trafia to, co takt wypisze. Ten sam plik, do którego loguje cron –
# inaczej takt z przycisku padałby bez śladu. Pusta wartość = do kosza.
TICK_LOG = "/tmp/tick.log"

# Po tylu sekundach bez taktu serwis ostrzega, że cron nie działa. Takt idzie co minutę.
TAKT_MAX_CISZA_S = 300

# --- Przepisy z repozytorium na GitHubie ---------------------------------------
# Zakładka „Przepisy” w serwisie pokazuje spis przepisów rodzinnych i pozwala
# wrzucić wybraną stronę na ekran. Źródłem jest osobne, prywatne repozytorium,
# w którym eksport (`npm run eksport:ramka`) zostawia gotowe strony w katalogu
# `ramka/`: `spis.json` oraz PNG-i 447 x 697 w skali szarości.
#
# Ramka NIE klonuje tego repozytorium – pobiera przez API GitHuba sam spis
# (raz, przy starcie serwisu) i pojedynczy obraz przy każdym przesłaniu.

PRZEPISY_REPO = "pwielecki-catalogicsoftware/przepisy"
PRZEPISY_GALAZ = "main"
PRZEPISY_KATALOG = "ramka"          # katalog w repozytorium z wynikiem eksportu
PRZEPISY_SPIS = "spis.json"         # plik spisu wewnątrz tego katalogu
PRZEPISY_LIMIT_S = 15               # czas na odpowiedź GitHuba
PRZEPISY_MAX_BAJTOW = 8 * 1024 * 1024   # zapora na wypadek niespodzianki w repo

# Na ile minut przesłany przepis nadpisuje ekran. Po tym czasie ramka wraca do
# swojego harmonogramu – i robi to od razu, nie dopiero po wyczerpaniu kroku,
# na którym stanęła sekwencja.
PRZEPIS_MINUTY = 60

# Przepis jest jedyną rzeczą, którą ramka pokazuje w pionie, więc obraz trzeba
# obrócić. 90 stopni to obrót przeciwnie do ruchu wskazówek zegara (PIL): góra
# strony ląduje przy LEWEJ krawędzi ekranu, czyli ramkę czyta się przekręconą
# w prawo. Jeśli na sprzęcie wyjdzie odwrotnie, niż chcesz, wpisz tu 270 –
# to jedyne miejsce, które o tym decyduje.
PRZEPIS_OBROT = 90

# --- Rozkład jazdy ------------------------------------------------------------
# Odjazdy z najbliższej okolicy, wyświetlane na żądanie z zegarka i ze strony.

ROZKLAD_MINUTY = 30          # jak długo rozkład nadpisuje ekran
ROZKLAD_OKNO_MINUTY = 60     # odjazdy w ciągu tylu minut od chwili wyświetlenia

ROZKLAD_LIMIT_S = 15         # czas na odpowiedź API miasta

# Do tej godziny obowiązuje jeszcze wczorajszy dzień kursowania (kursy 24:xx),
# a nowego nie pobieramy, bo API mogłoby oddać stary.
ROZKLAD_POCZATEK_DNIA = 3

# Słupki, z których pokazujemy odjazdy – z każdego wszystkie linie. Przystanek
# przy ulicy ma osobny słupek na każdy kierunek, więc to wybór słupka decyduje,
# dokąd jadą pokazane linie. `pomin` odsiewa kierunki, których nie chcemy: peron
# SKM jest wspólny, więc wypada wszystko, co jedzie na południe, a z tramwajów
# zjazdy na Mokotów, bo nie docierają do centrum. Pozostałe zjazdy zostają –
# wieczorem to one są ostatnimi kursami przez śródmieście.
# Numery podaje `rozklad_pobierz.py --szukaj <nazwa przystanku>`.
ROZKLAD_SLUPKI = [
    {"nazwa": "Służewiec", "zespol": "3901", "slupek": "80",
     "pomin": ("Warszawa Lotnisko Chopina", "Piaseczno")},
    {"nazwa": "Wynalazek", "zespol": "3251", "slupek": "01",         # tramwaje, centrum
     "pomin": ("Zajezdnia Mokotów",)},
    {"nazwa": "Postępu", "zespol": "3250", "slupek": "02"},         # autobusy, centrum
    {"nazwa": "Wynalazek", "zespol": "3251", "slupek": "03"},       # autobusy, południe
    {"nazwa": "Komputerowa", "zespol": "3383", "slupek": "01"},     # 317, Wilanów
    {"nazwa": "Komputerowa", "zespol": "3383", "slupek": "02"},     # 317, Al. Krakowska
]

# Gotowy wyciąg dla naszych przystanków – z niego rysuje się ekran, bez sieci.
ROZKLAD_PLIK = f"{BASE_DIR}{os.sep}output{os.sep}rozklad.json"
ROZKLAD_PNG = f"{BASE_DIR}{os.sep}output{os.sep}rozklad.png"
