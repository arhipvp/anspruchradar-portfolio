import type { Locale } from '../i18n';
const de = {
  title: 'Nutzungsstatistik', intro: 'Freiwillige eigene Statistik hilft uns zu verstehen, ob die Prüfungen nützlich sind. Antworten, E-Mail-Adressen und Beträge gehen nicht an den Statistikempfänger. Die Nutzung funktioniert auch ohne Statistik.',
  browser: 'Diese Auswahl gilt für diesen Browser.', account: 'Diese Auswahl gilt für das angemeldete Konto. Eine frühere Gasthistorie wird nicht verbunden.',
  off: 'Die Nutzungsstatistik ist ausgeschaltet.', on: 'Die Nutzungsstatistik ist erlaubt.', paused: 'Neue Messungen sind derzeit ausgesetzt.',
  allow: 'Statistik erlauben', deny: 'Nicht erlauben', revoke: 'Erlaubnis widerrufen und Messdaten löschen lassen', retry: 'Auswahl erneut laden',
  pending: 'Auf diesem Gerät ist die Übertragung gestoppt. Die serverseitige Bestätigung steht noch aus; bitte versuchen Sie den Widerruf erneut.',
  erasure: 'Die Löschung früherer Messdaten ist vorgemerkt. Ihre Bestätigung steht noch aus. Bereits begonnene Übertragungen können vorher noch abgeschlossen werden.',
  future: 'Eine neue Erlaubnis gilt ab der nächsten neu begonnenen Prüfung.',
  adult: 'Ich bin mindestens 18 Jahre alt.',
  unavailable: 'Die Auswahl konnte nicht bestätigt werden. Die Prüfungen können Sie weiterhin verwenden.',
  changed: 'Das angemeldete Konto hat sich geändert. Prüfen Sie die aktuelle Auswahl und wählen Sie erneut.',
  consentChanged: 'Die Auswahl hat sich inzwischen geändert. Prüfen Sie die aktuelle Auswahl und wählen Sie erneut.',
  noticeChanged: 'Die Hinweise wurden geändert. Laden Sie die Seite neu und lesen Sie die aktuellen Hinweise, bevor Sie Statistik erlauben. Ein Widerruf bleibt möglich.', reload: 'Seite neu laden',
};
const en: typeof de = {
  title: 'Usage statistics', intro: 'Optional first-party statistics help us understand whether the checks are useful. Answers, email addresses and amounts are not sent to the statistics receiver. You can use the service without statistics.',
  browser: 'This choice applies to this browser.', account: 'This choice applies to the signed-in account. Earlier guest history is not linked.',
  off: 'Usage statistics are off.', on: 'Usage statistics are permitted.', paused: 'New measurements are currently paused.',
  allow: 'Allow statistics', deny: 'Do not allow', revoke: 'Withdraw permission and request deletion of measurements', retry: 'Reload the current choice',
  pending: 'Transmission has stopped on this device. Server confirmation is still pending; please retry the withdrawal.',
  erasure: 'Deletion of earlier measurements is queued and confirmation is pending. Already-started transfers may finish before deletion.',
  future: 'New permission applies from the next newly started check.',
  adult: 'I am at least 18 years old.',
  unavailable: 'Your choice could not be confirmed. You can continue using the checks.',
  changed: 'The signed-in account changed. Review the current choice and choose again.',
  consentChanged: 'The choice has changed since it was displayed. Review the current choice and choose again.',
  noticeChanged: 'The notice changed. Reload the page and read the current notice before allowing statistics. You can still withdraw permission.', reload: 'Reload page',
};
export const measurementMessages = (locale: Locale) => locale === 'de' ? de : en;
