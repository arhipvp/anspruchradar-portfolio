import 'server-only';
import { cookies } from 'next/headers';
import { accountRead } from './account-server';
import { emptyMeasurement, type MeasurementConsent } from './measurement';
import type { Locale } from './i18n';

export async function initialMeasurement(enabled: boolean, locale: Locale): Promise<MeasurementConsent> {
  const jar = await cookies();
  if (!enabled || !jar.has('sessionid') && !jar.has('ar_analytics')) return emptyMeasurement(enabled);
  try { return await accountRead<MeasurementConsent>('analytics/consent/?csrf=0', locale); }
  catch { return emptyMeasurement(enabled); }
}
