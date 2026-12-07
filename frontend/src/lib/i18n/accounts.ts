import type { Locale } from '../i18n';

const de = {
  radar: 'Mein Radar', companies: 'Unternehmen', checks: 'Gespeicherte Prüfungen', settings: 'Einstellungen', notifications: 'Mitteilungen',
  login: 'Anmelden', signup: 'Konto erstellen', verify: 'E-Mail bestätigen', reset: 'Passwort zurücksetzen', logout: 'Abmelden',
  email: 'E-Mail', password: 'Passwort', confirmPassword: 'Passwort wiederholen', newPassword: 'Neues Passwort', code: 'Bestätigungscode',
  submit: 'Fortfahren', resend: 'Bestätigung erneut anfordern', sent: 'Anfrage angenommen. Wenn die Adresse verwendet werden kann, wird eine E-Mail gesendet. Der Versand kann sich verzögern. Prüfen Sie auch den Spamordner.',
  verifyIntro: 'Öffnen Sie den Link aus der Bestätigungs-E-Mail. Bestätigen Sie erst dann ausdrücklich.',
  verified: 'E-Mail bestätigt. Kehren Sie zur ursprünglichen Registerkarte zurück, um dort Ihre Angaben zu speichern, oder melden Sie sich an.',
  authIntro: 'Ihr Konto speichert nur Prüfungen und Unternehmen, die Sie ausdrücklich auswählen.',
  synthetic: 'Geschlossene Testumgebung: nur synthetische .test-Adressen verwenden.',
  adultDeclaration: 'Ich bin mindestens 18 Jahre alt und akzeptiere die', terms: 'Nutzungsbedingungen', privacy: 'Datenschutzhinweise', privacyRead: 'Die Verarbeitung meiner Kontodaten ist in den Datenschutzhinweisen beschrieben.',
  noJs: 'Für Anmeldung und Änderungen ist JavaScript erforderlich. Die öffentlichen Informationen bleiben zugänglich.',
  error: 'Der Dienst ist vorübergehend nicht erreichbar. Ihre Eingabe bleibt erhalten.', invalid: 'Bitte prüfen Sie Ihre Angaben oder beginnen Sie den Anmeldevorgang erneut.',
  security: 'Die Sicherheitsprüfung ist fehlgeschlagen. Laden Sie die Seite erneut.', rate: 'Zu viele Versuche. Bitte warten Sie und versuchen Sie es später erneut.',
  conflict: 'Die Angaben wurden inzwischen geändert. Laden Sie die aktuelle Version, bevor Sie sie ersetzen.', rules: 'Die veröffentlichten Bedingungen haben sich geändert. Prüfen Sie die aktuelle Version.',
  retry: 'Erneut versuchen', cancel: 'Abbrechen', save: 'Prüfung speichern', saveCompany: 'Im Radar speichern', remove: 'Entfernen',
  savingIntro: 'Prüfen Sie, was gespeichert werden soll. Erst Ihre Bestätigung erstellt oder ändert die private Aufzeichnung.',
  savePrivacy: 'Beim Speichern bleiben die Angaben für die Anmeldung höchstens 24 Stunden in dieser Registerkarte erhalten. Erst nach Ihrer Bestätigung werden sie im Konto gespeichert.',
  confirmSave: 'Als neue Prüfung speichern', updateSave: 'Diese Aufzeichnung aktualisieren', saved: 'Gespeichert', draft: 'Entwurf', completed: 'Ergebnis',
  expired: 'Die vorübergehenden Angaben sind nicht mehr verfügbar. Öffnen Sie die Prüfung erneut.',
  emptyChecks: 'Sie haben noch keine Prüfungen gespeichert.', emptyCompanies: 'Sie haben noch keine Unternehmen im Radar.',
  companyLimit: 'Ein gespeichertes Unternehmen bestätigt keinen Vertrag oder Anspruch. Unsere Datenbank kann noch keine passenden Fälle enthalten.',
  events: 'E-Mails zu bestätigten Ereignissen', reminders: 'E-Mails zu bestätigten Fristen', deliveryOff: 'E-Mails sind freiwillig. Mitteilungen bleiben im Konto verfügbar. Eine gespeicherte Firma bestätigt keinen Vertrag. E-Mails können verzögert werden oder scheitern und ersetzen keine eigene Fristenkontrolle.',
  language: 'Sprache des Kontos', saveSettings: 'Einstellungen speichern', currentPassword: 'Aktuelles Passwort', changePassword: 'Passwort ändern', changeEmail: 'Neue E-Mail anfordern',
  reauthenticate: 'Identität erneut bestätigen',
  historic: 'Gespeicherter Stand', historicIntro: 'Dies ist eine historische Aufzeichnung. Sie bestätigt keine aktuell verfügbaren Ansprüche oder Handlungen.',
  changed: 'Die Bedingungen oder der Katalog haben sich geändert. Die alte Aufzeichnung bleibt unverändert.', unavailable: 'Das zugehörige Material ist derzeit nicht verfügbar.',
  continue: 'Fortsetzen / Antworten ändern', recheck: 'Mit aktuellen Bedingungen erneut prüfen', delete: 'Prüfung löschen', confirmDelete: 'Löschen bestätigen',
  reviewTransfer: 'Antworten vor der neuen Prüfung ansehen', confirmTransfer: 'Auswahl bestätigen und beginnen', withoutTransfer: 'Ohne Übernahme beginnen',
  noTransfer: 'Es wurden keine ausdrücklich kompatiblen Antworten gefunden. Die Fragen werden erneut gestellt.',
  replaceWork: 'Eine andere Prüfung ist in dieser Registerkarte geöffnet. Mit der Bestätigung ersetzen Sie deren nicht gespeicherten Arbeitsstand.',
  openPublic: 'Aktuelle öffentliche Seite öffnen', back: 'Zur Übersicht', notFound: 'Diese Aufzeichnung ist nicht verfügbar.',
  savedAnswers: 'Gespeicherte Antworten', source: 'Quelle', currentState: 'Aktueller Stand', checkUnavailable: 'Der aktuelle Beitrag bietet keine interaktive Prüfung an.', notInFinder: 'Dieser historische Kandidat ist aktuell nicht im allgemeinen Finder enthalten.', unknown: 'Weiß ich nicht', none: 'Keine Auswahl',
};
const en: typeof de = {
  radar: 'My Radar', companies: 'Companies', checks: 'Saved checks', settings: 'Settings', notifications: 'Notifications',
  login: 'Sign in', signup: 'Create account', verify: 'Verify email', reset: 'Reset password', logout: 'Sign out',
  email: 'Email', password: 'Password', confirmPassword: 'Confirm password', newPassword: 'New password', code: 'Verification code',
  submit: 'Continue', resend: 'Request another confirmation', sent: 'Request accepted. If this address can be used, an email will be sent. Sending may be delayed. Please also check your spam folder.',
  verifyIntro: 'Open the link from your confirmation email, then explicitly confirm it.',
  verified: 'Email verified. Return to the original tab to save its answers, or sign in.',
  authIntro: 'Your account stores only the checks and companies that you explicitly choose.',
  synthetic: 'Closed test environment: use synthetic .test addresses only.',
  adultDeclaration: 'I am at least 18 years old and accept the', terms: 'terms of use', privacy: 'privacy notice', privacyRead: 'The privacy notice describes how my account data is processed.',
  noJs: 'JavaScript is required for signing in and making changes. Public information remains accessible.',
  error: 'The service is temporarily unavailable. Your input is retained.', invalid: 'Please check your input or restart the sign-in process.',
  security: 'The security check failed. Reload the page.', rate: 'Too many attempts. Please wait and try again later.',
  conflict: 'These details have changed elsewhere. Load the current version before replacing them.', rules: 'The published rules have changed. Check the current version.',
  retry: 'Try again', cancel: 'Cancel', save: 'Save check', saveCompany: 'Save to Radar', remove: 'Remove',
  savingIntro: 'Review what will be saved. Only your confirmation creates or changes the private record.',
  savePrivacy: 'Saving keeps a temporary handoff in this tab for up to 24 hours during sign-in. Only your confirmation stores the answers in your account.',
  confirmSave: 'Save as a new check', updateSave: 'Update this record', saved: 'Saved', draft: 'Draft', completed: 'Result',
  expired: 'The temporary answers are no longer available. Open the check again.',
  emptyChecks: 'You have not saved any checks yet.', emptyCompanies: 'You have not saved any companies to Radar yet.',
  companyLimit: 'Saving a company does not confirm a contract or entitlement. Our database may not contain suitable cases yet.',
  events: 'Emails about confirmed events', reminders: 'Emails about confirmed deadlines', deliveryOff: 'Emails are optional. Notifications remain available in your account. Saving a company does not confirm a contract. Email may be delayed or fail and does not replace your own deadline monitoring.',
  language: 'Account language', saveSettings: 'Save settings', currentPassword: 'Current password', changePassword: 'Change password', changeEmail: 'Request new email',
  reauthenticate: 'Confirm identity again',
  historic: 'Saved snapshot', historicIntro: 'This is a historical record. It does not confirm currently available entitlements or actions.',
  changed: 'The rules or catalogue have changed. The old record remains unchanged.', unavailable: 'The related material is currently unavailable.',
  continue: 'Continue / change answers', recheck: 'Check again with current rules', delete: 'Delete check', confirmDelete: 'Confirm deletion',
  reviewTransfer: 'Review answers before the new check', confirmTransfer: 'Confirm selection and start', withoutTransfer: 'Start without transfer',
  noTransfer: 'No explicitly compatible answers were found. The questions will be asked again.',
  replaceWork: 'Another check is open in this tab. Confirming replaces its unsaved working state.',
  openPublic: 'Open the current public page', back: 'Back to overview', notFound: 'This record is unavailable.',
  savedAnswers: 'Saved answers', source: 'Source', currentState: 'Current status', checkUnavailable: 'The current material does not offer an interactive check.', notInFinder: 'This historical candidate is no longer included in the general finder.', unknown: 'I do not know', none: 'No selection',
};
export const accountMessages = (locale: Locale) => locale === 'de' ? de : en;
export type AuthPageKind = 'login' | 'signup' | 'verify' | 'reset';
export function accountPath(locale: Locale, kind: AuthPageKind) {
  const leaves = { login: ['anmelden', 'sign-in'], signup: ['registrieren', 'sign-up'], verify: ['bestaetigen', 'verify'], reset: ['passwort-zuruecksetzen', 'reset-password'] };
  return `/${locale}/${locale === 'de' ? 'konto' : 'account'}/${leaves[kind][locale === 'de' ? 0 : 1]}/`;
}
export function radarPath(locale: Locale, section: 'companies' | 'checks' | 'settings' | 'notifications' = 'companies', id = '') {
  const leaf = section === 'companies' ? '' : section === 'checks' ? (locale === 'de' ? 'pruefungen/' : 'checks/') : section === 'notifications' ? (locale === 'de' ? 'mitteilungen/' : 'notifications/') : (locale === 'de' ? 'einstellungen/' : 'settings/');
  return `/${locale}/radar/${leaf}${id ? `${id}/` : ''}`;
}
export function safeReturn(value: string | null | undefined, locale: Locale) {
  if (!value || !value.startsWith('/') || value.startsWith('//') || value.includes('\\') || value.includes('%')) return radarPath(locale);
  const url = new URL(value, 'https://return.invalid');
  const publicOrRadar = /^\/(?:de|en)\/(?:$|radar\/(?:[a-z0-9/-]*)$|(?:unternehmen|companies|faelle|cases)\/[a-z0-9-]+\/(?:pruefen\/|check\/)?$|(?:fallfinder|find-cases)\/$)/;
  return publicOrRadar.test(url.pathname) || /^\/staff\/[a-zA-Z0-9_/-]*$/.test(url.pathname) ? url.pathname : radarPath(locale);
}
