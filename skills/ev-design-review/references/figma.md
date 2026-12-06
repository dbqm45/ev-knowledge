# Przegląd ekranów z Figmy (scenariusz C)

Ekrany pobierasz serwerem Figma po stronie klienta. Treść projektów jest poufna: do serwera wiedzy przekazujesz tylko
terminy.

## Pobranie
1. Z adresu Figmy odczytaj klucz pliku i identyfikator węzła (węzeł z `node-id`, gdzie `-` zamieniasz na `:`).
2. Serwer Figma wymaga `create_session` z kluczem pliku i krótkim opisem zadania przed pozostałymi narzędziami pliku.
3. `get_metadata` (struktura i nazwy), `get_screenshot` (wygląd) i, gdy potrzebujesz tekstów i stanów komponentów,
   `get_design_context`. Narzędzi zapisujących do Figmy nie używasz.
4. Dla zestawu ekranów przejrzyj kolejno ekran startowy, stany (ładowanie, błąd, brak połączenia) i ekrany końcowe
   (podsumowanie sesji).

## Twierdzenia
Z ekranu wypisz twierdzenia w tych grupach, każde z nazwą ekranu i węzła:
- **ceny i jednostki:** co jest pokazane, w jakiej jednostce, w jakiej walucie, czy składniki są osobno;
- **statusy złączy i sesji:** nazwy i kolory stanów oraz mapowanie na statusy protokołu;
- **komunikaty błędów:** co widzi kierowca, gdy autoryzacja zostanie odrzucona, stacja nie odpowie albo ładowanie
  zostanie przerwane;
- **metody płatności i autoryzacji:** karta, aplikacja, RFID, Plug & Charge;
- **stany brzegowe:** brak łączności, sesja przerwana, rezerwacja wygasła, token niezaakceptowany po starcie.

## Wiedza
`ev_requirements` z `artifact` równym `design` dla tematu, `ev_process` dla wariantów i stanów, `ev_message` dla
nazw i statusów, które ekran ma odwzorować. Wymagań dla ekranów jest w bazie mało; brak wymagania to
`baza tego nie obejmuje`, a nie zgodność.

## Czego Figma nie rozstrzyga
Projekt pokazuje wygląd, nie zachowanie. Reguły zależne od logiki (kiedy ekran się pokazuje, po jakim czasie, co
wywołuje przejście, jak liczona jest cena) nie są niezgodnością: zapisz je jako `niedookreślone w projekcie` i dodaj
pytanie do projektanta. Niezgodnością jest to, co ekran pokazuje wprost, a przeczy źródłu (np. nazwa statusu spoza
enumeracji, cena bez wymaganego składnika, brak stanu, który wymaganie nakazuje obsłużyć).

## Wynik
Tabela według `references/raport.md`, z miejscem „ekran, węzeł”. Zrzuty ekranu zostają w sesji i nie trafiają do
narzędzi wiedzy. Zmian w pliku Figmy nie wprowadzasz.