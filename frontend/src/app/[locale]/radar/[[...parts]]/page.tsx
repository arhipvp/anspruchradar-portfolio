import { RadarPage, type AccountRouteProps } from '../../../../components/account-pages';
export const dynamic = 'force-dynamic';
export const metadata = { title: 'Radar | AnspruchRadar', robots: { index: false, follow: false } };
export default function Page(props: AccountRouteProps) { return RadarPage(props); }
