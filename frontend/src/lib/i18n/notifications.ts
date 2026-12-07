import type { Locale } from '../i18n';
const de = {
  title: 'Mitteilungen', empty: 'Es gibt noch keine Mitteilungen. Neue bestätigte Ereignisse zu Ihren gespeicherten Firmen erscheinen hier.',
  confirmed: 'Bestätigt',
  read: 'Als gelesen markieren', unread: 'Als ungelesen markieren', remove: 'Mitteilung entfernen', confirmRemove: 'Entfernen und ausstehende E-Mail abbrechen',
  removed: 'Mitteilung entfernt. Eine bereits begonnene E-Mail-Übertragung lässt sich nicht zurückrufen.',
  current: 'Aktuelle öffentliche Seite öffnen', stale: 'Die aktuelle Überprüfung ist überfällig. Prüfen Sie den Stand in den Quellen.',
  changed: 'Es gibt eine neuere Veröffentlichung. Diese Mitteilung bleibt eine historische Aufzeichnung; prüfen Sie die aktuelle Seite.',
  withdrawn: 'Dieses Material oder Ereignis wurde zurückgezogen. Frühere Nachrichten bleiben historisch.',
  duplicate: 'Nach einem unklaren Versandversuch wurde einmal wiederholt. Eine doppelte E-Mail ist möglich.',
  deadline: 'Frist laut Quelle', dateOnly: 'Nur ein Datum ist bestätigt; keine genaue Uhrzeit.', source: 'Quelle', more: 'Weitere Mitteilungen',
  unsubscribe: 'Diese E-Mails abbestellen', unsubscribeIntro: 'Prüfen Sie die Firmen und Arten von E-Mails. Erst Ihre Bestätigung ändert die Auswahl. Firmen und gespeicherte Prüfungen bleiben erhalten.',
  confirm: 'Abbestellung bestätigen', done: 'Die ausgewählten E-Mails sind abbestellt. Bereits begonnene Übertragungen können noch ankommen.',
  invalid: 'Dieser Link ist nicht mehr gültig. Öffnen Sie die E-Mail erneut oder ändern Sie die Auswahl im Radar.',
  loading: 'Auswahl wird geprüft…', retry: 'Erneut versuchen', cancel: 'Abbrechen', settings: 'Radar öffnen',
  states: { queued: 'Wartet auf Versand', retry: 'Erneuter Versuch geplant', sending: 'Übertragung begonnen', accepted: 'Vom Mailtransport angenommen; Zustellung nicht bestätigt', unknown: 'Ausgang der Übertragung unbekannt', failed: 'Versand fehlgeschlagen', cancelled: 'Versand abgebrochen', expired: 'Versandfenster abgelaufen', blocked: 'Versand vorübergehend blockiert', not_requested: 'Keine E-Mail angefordert' },
};
const en: typeof de = {
  title: 'Notifications', empty: 'There are no notifications yet. New confirmed events about your saved companies will appear here.',
  confirmed: 'Confirmed',
  read: 'Mark as read', unread: 'Mark as unread', remove: 'Remove notification', confirmRemove: 'Remove and cancel pending email',
  removed: 'Notification removed. An email transmission that has already started cannot be recalled.',
  current: 'Open the current public page', stale: 'The current review is overdue. Check the sources for the current status.',
  changed: 'A newer version has been published. This notification remains a historical record; check the current page.',
  withdrawn: 'This material or event has been withdrawn. Earlier messages remain historical.',
  duplicate: 'An uncertain send was retried once. A duplicate email is possible.',
  deadline: 'Deadline according to source', dateOnly: 'Only a date is confirmed; no exact time is known.', source: 'Source', more: 'More notifications',
  unsubscribe: 'Unsubscribe from these emails', unsubscribeIntro: 'Review the companies and email categories. Only your confirmation changes the selection. Companies and saved checks are retained.',
  confirm: 'Confirm unsubscribe', done: 'The selected emails are disabled. Transmissions that already started may still arrive.',
  invalid: 'This link is no longer valid. Reopen the email or change your choices in Radar.',
  loading: 'Checking the selection…', retry: 'Try again', cancel: 'Cancel', settings: 'Open Radar',
  states: { queued: 'Waiting to send', retry: 'Another attempt scheduled', sending: 'Transmission started', accepted: 'Accepted by mail transport; delivery is unconfirmed', unknown: 'Transmission outcome unknown', failed: 'Sending failed', cancelled: 'Sending cancelled', expired: 'Sending window expired', blocked: 'Sending temporarily blocked', not_requested: 'No email requested' },
};
export const notificationMessages = (locale: Locale) => locale === 'de' ? de : en;
