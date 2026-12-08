# Wodnik HA

Nieoficjalna integracja PWiK WODNIK w Jeleniej Górze z Home Assistant, korzystająca z Internetowego Biura Obsługi (IBO).

**Status: wczesna wersja v0.1.3. Klient API zaliczył 12/12 testów na jednym rzeczywistym koncie IBO, a v0.1.0 poprawnie uruchomiła się w Home Assistant i utworzyła 32 encje. Potwierdzono działanie powiadomienia testowego na jednym telefonie i rejestrację statystyki w Recorder. Pełna zgodność wartości historycznych oraz automatyczne przypomnienia nadal wymagają weryfikacji.**

## Funkcje

- Saldo, nierozliczone należności, faktury i historia wpłat.
- Automatyczne wykrywanie posesji i usług, stan i historia odczytów wodomierzy.
- Zużycie wody między odczytami, taryfy i analizy kosztów.
- Konfiguracja przez interfejs Home Assistant, przypomnienia oraz powiadomienia.
- Opcjonalne przypomnienia o samodzielnym zgłoszeniu odczytu (domyślnie wyłączone): wybór dnia, godziny, odbiorców i częstotliwości ponawiania. Po wykryciu nowego odczytu przypomnienia mogą zostać wstrzymane do kolejnego okresu. Powiadomienia mają kierować do portalu IBO, bez wysyłania stanu licznika przez integrację.

## Bezpieczeństwo

Integracja jest projektowana jako narzędzie odczytowe. Nie wykonuje płatności, nie zgłasza odczytów ani nie zmienia danych konta. Dane uwierzytelniające nie mogą trafiać do repozytorium, logów i zgłoszeń błędów. Komunikacja odbywa się przez HTTPS z portalem IBO; opcjonalne komunikaty publiczne są pobierane oddzielną sesją z oficjalnej strony Wodnika. Hasło jest przechowywane lokalnie przez mechanizm wpisów konfiguracji Home Assistant; chroń kopie zapasowe.

Dane zużycia pochodzą z okresowych odczytów dostępnych w portalu, a nie z pomiaru na żywo. Analizy kosztów portalu mają charakter informacyjny.

Projekt niezależny, niepowiązany z PWiK WODNIK. Integracja nie jest jeszcze częścią domyślnego katalogu HACS/Marketplace.

## Funkcje eksperymentalne

- Komunikaty o awariach i pracach planowanych: opcjonalny odczyt publicznej strony Wodnika co 30 minut, z filtrem nazw ulic lub osiedli. Nowy komunikat nie oznacza potwierdzenia trwającej awarii. Pierwsze pobranie nie generuje powiadomień o starych wpisach.
- Import do Recorder: opcjonalny, domyślnie wyłączony. Statystyki obejmują różnice pomiędzy rzeczywistymi odczytami. Godzina odczytu jest nieznana; przypisujemy początek dnia odczytu. Nie należy interpretować tych danych jako zużycia dziennego ani godzinowego. Przy niejednoznacznych okresach i zmianie wcześniej importowanej historii import jest wstrzymywany.
- Diagnostyka nie zawiera danych logowania, identyfikatorów usług ani treści rozliczeń.

Te funkcje wymagają potwierdzenia w działającym Home Assistant. Testy offline nie potwierdzają zapisu w Recorder ani dostarczenia powiadomień na urządzenia.

## Instalacja testowa

Wymagana deklarowana wersja Home Assistant Core: 2026.12.0 lub nowsza. Zrób kopię zapasową przed instalacją. Dodaj repozytorium `https://github.com/Wirdmann/wodnik-ha` jako niestandardowe repozytorium integracji w HACS/Marketplace (jeśli ta funkcja jest dostępna). Alternatywnie skopiuj katalog `custom_components/wodnik` z wydania do katalogu konfiguracji HA i uruchom HA ponownie. Następnie wybierz Ustawienia → Urządzenia i usługi → Dodaj integrację → Wodnik HA i podaj kod klienta oraz hasło do IBO.

Domyślnie odświeżanie co 6 godzin; przypomnienia, komunikaty i import statystyk są wyłączone. Ustawienia są podzielone na sekcje ogólne, kanały powiadomień, płatności, odczyty, komunikaty i statystyki. Najpierw sprawdź podstawowe encje, później włączaj dodatkowe funkcje osobno. Przy zgłaszaniu błędów nie publikuj haseł, cookies, identyfikatorów ani pełnych odpowiedzi portalu.

## Testy lokalne

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python -m tools.live_check
```

W Windows można użyć `py` zamiast `python`. Ostatnie polecenie wymaga konta IBO i nie zapisuje danych na dysku.

## Historia zmian

### v0.1.3

- Czytelna nazwa statystyki `Wodnik – zużycie wody`, bez technicznego skrótu identyfikatora; przy wielu wodomierzach numeracja.
- Przy kolejnym poprawnym imporcie aktualizowane są metadane dotychczasowej statystyki, bez zmiany jej identyfikatora, jednostki, wartości ani dat. Nie trzeba usuwać historii ani ponownie dodawać integracji.
- Testy nazw i ponownego importu z zachowaniem identyfikatora. Import pozostaje opcjonalny i eksperymentalny.

### v0.1.2

- Nowy przycisk `Wyślij powiadomienie testowe` w urządzeniu Wodnik – Rozliczenia. Korzysta wyłącznie z zapisanych kanałów i wybranych odbiorców. Nie wysyła żądań do IBO, nie zmienia historii rozliczeń ani stanu przypomnień.
- Informacja o nieudanych lub niedostępnych wywołaniach usług powiadomień. Przyjęcie wywołania nie stanowi potwierdzenia dostarczenia wiadomości na telefon.
- Ograniczenie ręcznych testów do jednego na 15 sekund; oddzielny identyfikator powiadomienia testowego.
- Testy automatyczne kanałów, nieudanych wywołań i zachowania historii. Liczba encji dla jednego wodomierza wzrasta do 38. Aktualizacja bez usuwania integracji.

### v0.1.1

- Domyślne urządzenia: Wodnik – Rozliczenia i Wodnik – Wodomierz; przy wielu wodomierzach numeracja. Zachowano dotychczasowe identyfikatory urządzeń i encji oraz płaski format zapisanych opcji.
- Pięć nowych encji: najbliższy termin płatności, dni do terminu (wartość ujemna po terminie), liczba niezapłaconych dokumentów, kwota przeterminowanych należności oraz czujnik zaległości. Przy nieuzgodnionej liście należności wartości są nieznane, nie zerowe. Dni do terminu aktualizowane są przy synchronizacji.
- Zwykła należność nie jest już oznaczona klasą problemu. Problem oznacza wyłącznie przeterminowaną należność.
- Średnie zużycie dobowe zaokrąglone do jednego miejsca, jednostki taryf na podstawie rozpoznanej jednostki IBO; bez przeliczania VAT.
- Zwijane sekcje ustawień, wybór interwału i ponawiania z opisami, godzina bez sekund oraz wybór urządzeń do powiadomień.
- Autorska ikona integracji, standardowe numerowane wydania GitHub oraz dodatkowe testy zgodności z bibliotekami HA.
- Aktualizacja nie wymaga usuwania integracji. Istniejące nazwy nadane ręcznie pozostają w rejestrze HA. Wartości historyczne nie są przeliczane. Import statystyk pozostaje eksperymentalny i domyślnie wyłączony.

### v0.1.0

- Pierwsze wydanie eksperymentalne: saldo, faktury, wpłaty, należności, usługi, odczyty wodomierza, taryfy i analizy kosztów.
- Konfiguracja UI, automatyczne odświeżanie, ponowne uwierzytelnianie, powiadomienia i przycisk odświeżania.
- Opcjonalne komunikaty o awariach oraz eksperymentalny import historii do Recorder.
- Diagnostyka bez danych konta, tłumaczenia PL/EN oraz ograniczony transport HTTPS.
- Test klienta API na jednym rzeczywistym koncie: 12/12. Testy integracji w działającym HA pozostają do wykonania.
