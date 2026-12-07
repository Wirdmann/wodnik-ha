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
