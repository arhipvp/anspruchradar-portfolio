import type { Locale } from '../i18n';

const de = {
  title: 'Ihre Daten', export: 'Daten herunterladen', close: 'Konto schließen',
  intro: 'Laden Sie vor dem Schließen eine Kopie Ihrer Daten herunter. Das Schließen beendet alle Sitzungen und stoppt noch nicht begonnene E-Mails.',
  reauth: 'Bestätigen Sie zuerst oben Ihre Identität erneut. Die Bestätigung gilt fünf Minuten.',
  changed: 'Das angemeldete Konto passt nicht mehr zu dieser Bestätigung. Bitte laden Sie die Seite neu.',
  confirm: 'Ich möchte das Konto und seine gespeicherten Daten schließen und löschen lassen.',
  confirmButton: 'Schließen bestätigen', cancel: 'Abbrechen',
  closed: 'Der Kontozugriff ist gesperrt. Die Bereinigung wurde angefordert.',
  due: 'Vorgesehene Bereinigung bis', warning: 'Bereits begonnene E-Mail-Übertragungen lassen sich nicht zurückrufen.',
  editorial: 'Redaktionskonten benötigen einen gesonderten Betreiberprozess und können hier nicht geschlossen werden.',
  downloaded: 'Die Datendatei wurde für den Download bereitgestellt.', home: 'Zur Startseite',
  signal: 'Hinweis an die Redaktion', signalIntro: 'Melden Sie eine neue Quelle oder einen Fehler. Senden Sie keine persönlichen Daten oder Dokumente. Wir versprechen keine Antwort oder Bearbeitungsfrist.',
  url: 'Link zur Quelle', description: 'Kurze Beschreibung', submit: 'Hinweis senden',
  accepted: 'Der Hinweis wurde zur redaktionellen Prüfung angenommen. Er wird nicht automatisch veröffentlicht.',
  limits: 'Jeweils höchstens 2000 Zeichen. Keine Dateien oder Kontaktdaten erforderlich.',
  rate: 'Zu viele Versuche. Bitte warten Sie zehn Minuten; Ihre Eingaben bleiben erhalten.',
  invalid: 'Bitte prüfen Sie Link und Beschreibung. Links dürfen keine Zugangsdaten enthalten.',
};
const en: typeof de = {
  title: 'Your data', export: 'Download my data', close: 'Close account',
  intro: 'Download a copy of your data before closing. Closing ends all sessions and stops emails that have not started.',
  reauth: 'First confirm your identity again in the form above. Confirmation lasts five minutes.',
  changed: 'The current account no longer matches this confirmation. Reload the page.',
  confirm: 'I want to close the account and have its saved data deleted.',
  confirmButton: 'Confirm closure', cancel: 'Cancel',
  closed: 'Account access is revoked. Cleanup has been requested.',
  due: 'Scheduled cleanup by', warning: 'Email transmissions that have already started cannot be recalled.',
  editorial: 'Editorial accounts require a separate operator process and cannot be closed here.',
  downloaded: 'The data file has been prepared for download.', home: 'Back to home',
  signal: 'Report to the editorial team', signalIntro: 'Report a new source or an error. Do not send personal data or documents. We do not promise a reply or processing deadline.',
  url: 'Source link', description: 'Short description', submit: 'Send report',
  accepted: 'The report was accepted for editorial review. It will not be published automatically.',
  limits: 'Up to 2000 characters each. No files or contact details required.',
  rate: 'Too many attempts. Please wait ten minutes; your input is retained.',
  invalid: 'Please check the link and description. Links must not contain login credentials.',
};
export const privacyMessages = (locale: Locale) => locale === 'de' ? de : en;
export const signalPaths = { de: '/de/hinweis-melden/', en: '/en/report/' };
