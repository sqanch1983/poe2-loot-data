# poe2-loot-data

Automatycznie budowana baza dla aplikacji PoE2 Loot. GitHub Actions dwa razy dziennie pobiera źródła, buduje `db.json`,
sprawdza go i publikuje tylko wtedy, gdy dane się zmieniły. Aplikacja czyta `version.json`, a nową bazę pobiera w razie potrzeby.

| Plik | Rola |
|---|---|
| `db.json` | gotowa baza |
| `version.json` | patch, data budowy i wersja schematu |
| `build_db.py` | pobieranie, przetwarzanie, walidacja |
| `rules.json` | **jedyny plik edytowany ręcznie**: sloty, kluczowe mody, próg breakpointu, skróty wyszukiwania, dane do ulepszania (`craft`: lista walut, minimalne poziomy modów, klasy dla run) |

Gdy uruchomienie w zakładce Actions jest czerwone, źródło zmieniło format. Aplikacja zostaje wtedy na ostatniej dobrej bazie.

## Źródła

- [RePoE (PoE2)](https://github.com/repoe-fork/poe2): bazy, mody, nazwy klas, opisy walut, runy
- [Path of Building PoE2](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2) (MIT): unikaty, esencje
- [NeverSink Filter for PoE2](https://github.com/NeverSinkDev/NeverSink-Filter-for-PoE2) (MIT, (c) 2026 NeverSink): tiery baz i unikatów

Dane gry (c) Grinding Gear Games. Projekt fanowski, niepowiązany z GGG.

## Ceny

`prices.py` (workflow „Ceny”, co godzinę) pobiera z [poe2scout.com](https://poe2scout.com) ceny w Divine Orbach dla bieżącej ligi softcore i zapisuje `prices.json` w osobnej gałęzi `prices`, która ma zawsze jeden commit. Gdy pobieranie się nie uda, zostaje poprzedni plik.
