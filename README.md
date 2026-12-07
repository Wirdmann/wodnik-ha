# Wodnik HA

Nieoficjalna integracja PWiK WODNIK w Jeleniej Górze z Home Assistant, korzystająca z Internetowego Biura Obsługi (IBO).

**Status: w przygotowaniu. Nie jest jeszcze gotowa do instalacji.**

## Planowane funkcje

- Saldo, nierozliczone należności, faktury i historia wpłat.
- Automatyczne wykrywanie posesji i usług, stan i historia odczytów wodomierzy.
- Zużycie wody między odczytami, taryfy i analizy kosztów.
- Konfiguracja przez interfejs Home Assistant, przypomnienia oraz powiadomienia.
- Opcjonalne przypomnienia o samodzielnym zgłoszeniu odczytu (domyślnie wyłączone): wybór dnia, godziny, odbiorców i częstotliwości ponawiania. Po wykryciu nowego odczytu przypomnienia mogą zostać wstrzymane do kolejnego okresu. Powiadomienia mają kierować do portalu IBO, bez wysyłania stanu licznika przez integrację.

## Bezpieczeństwo

Integracja jest projektowana jako narzędzie odczytowe. Nie wykonuje płatności, nie zgłasza odczytów ani nie zmienia danych konta. Dane uwierzytelniające nie mogą trafiać do repozytorium, logów i zgłoszeń błędów. Komunikacja ma odbywać się wyłącznie przez HTTPS z portalem IBO.

Dane zużycia pochodzą z okresowych odczytów dostępnych w portalu, a nie z pomiaru na żywo. Analizy kosztów portalu mają charakter informacyjny.

Projekt niezależny, niepowiązany z PWiK WODNIK. Instrukcja instalacji pojawi się po zakończeniu testów integracji.

## Funkcje eksperymentalne

- Komunikaty o awariach i pracach planowanych: opcjonalny odczyt publicznej strony Wodnika co 30 minut, z filtrem nazw ulic lub osiedli. Nowy komunikat nie oznacza potwierdzenia trwającej awarii. Pierwsze pobranie nie generuje powiadomień o starych wpisach.
- Import do Recorder: opcjonalny, domyślnie wyłączony. Statystyki obejmują różnice pomiędzy rzeczywistymi odczytami. Godzina odczytu jest nieznana; przypisujemy początek dnia odczytu. Nie należy interpretować tych danych jako zużycia dziennego ani godzinowego. Przy niejednoznacznych okresach i zmianie wcześniej importowanej historii import jest wstrzymywany.
- Diagnostyka nie zawiera danych logowania, identyfikatorów usług ani treści rozliczeń.

Te funkcje wymagają potwierdzenia w działającym Home Assistant. Testy offline nie potwierdzają zapisu w Recorder ani dostarczenia powiadomień na urządzenia.
