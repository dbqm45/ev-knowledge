# Raport z przeglądu: statusy i format

## Pierwsze zdanie
Jeśli którekolwiek twierdzenie zależy od normy płatnej albo dokumentu niedostępnego (pole `unavailable` lub `notice` w
wyniku narzędzia), pierwsze zdanie odpowiedzi mówi, której normy nie da się sprawdzić, dlaczego i że projekt nie
przewiduje jej zakupu. Dopiero potem podsumowanie i tabela.

## Statusy
| Status | Kiedy |
|---|---|
| `zgodne` | twierdzenie artefaktu spełnia wymaganie o sile `must` albo opisuje zachowanie z karty akcji i z procesu |
| `niezgodne` | twierdzenie przeczy wymaganiu `must`, polu, statusowi albo wartości z `ev_message` lub z enumeracji w źródle |
| `niedookreślone` | artefakt nie rozstrzyga sprawy (np. projekt ekranu nie mówi, kiedy pokazać cenę) albo źródło siły wymagania nie określa (`kind: undefined`) |
| `luka` | wymaganie `must` albo `should` nakazuje zachowanie, o którym artefakt milczy (np. brak obsługi statusu, brak ścieżki offline) |
| `baza tego nie obejmuje` | narzędzia nie mają wariantu protokołu, wersji, wymagania albo tematu (wynik `error`, `similar`, pusta lista, `note`); nie oceniasz i nie uzupełniasz z pamięci |
| `NIEDOSTĘPNE` | twierdzenie zależy od normy płatnej lub dokumentu niedostępnego; nie oceniasz go ani na plus, ani na minus |

Wymagania `may` i `should` nigdy nie dają statusu `niezgodne` z powodu braku opcji; brak `should` to najwyżej `luka` z
uwagą, że to zalecenie.

## Tabela
| Artefakt | Twierdzenie | Status | Wymaganie i znacznik | Wniosek |
|---|---|---|---|---|
| miejsce: `plik:linia`, klucz zadania i numer kryterium albo ekran i węzeł | A1: co artefakt robi albo obiecuje | jeden ze statusów | opis wymagania słowami i znacznik z pola `sources` | co zmienić albo doprecyzować |

Zasady:
- Jedno twierdzenie, jeden wiersz. Wymaganie bez twierdzenia (artefakt milczy) to wiersz ze statusem `luka` i
  miejscem „brak w artefakcie”.
- Kolejność: `niezgodne`, `luka`, `niedookreślone`, `NIEDOSTĘPNE`, `baza tego nie obejmuje`, `zgodne`.
- Znacznik zawsze ze słowami rodzaju dokumentu (zob. akapit **Cytowanie w odpowiedzi** w `SKILL.md`).
- Nie przepisuj treści artefaktu do raportu więcej, niż trzeba do wskazania miejsca; to dane poufne.

## Po tabeli
1. **Podsumowanie:** liczby wierszy według statusów, jedno zdanie o największym ryzyku.
2. **Wniosek:** rekomendacje wyprowadzone z faktów, każda z odwołaniem do wiersza (A1, A2…). Rzeczy spoza źródeł (UX,
   rynek, praktyka) oznacz jako propozycję i powiedz, że baza ich nie obejmuje.
3. **Pytania do autora artefaktu:** to, czego nie da się ustalić z samego artefaktu.
4. **Zakres:** jakiej wersji protokołu użyłeś, jakie tematy sprawdziłeś, czego nie (np. wymagania tylko dla kodu, nie
   dla ekranów).

## Kontrola znaczników
Zbierz wszystkie znaczniki z raportu w jeden tekst i wywołaj `ev_check` na nim, np. `[201-E §2.14] [201-P2 F02.FR.15]
[201-P2 §3.71]`. Przekazujesz **tylko znaczniki**, bez zdań z artefaktu. Znacznik ze statusem `UNKNOWN_DOCUMENT` albo
`SECTION_NOT_FOUND` popraw albo usuń z raportu przed wysłaniem. `NO_TEXT` oznacza brak lokalnej kopii dokumentu na
serwerze i nie jest błędem raportu.