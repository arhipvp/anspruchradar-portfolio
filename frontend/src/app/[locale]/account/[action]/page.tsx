import { AuthPage, authMetadata, type AccountRouteProps } from '../../../../components/account-pages';
export const dynamic = 'force-dynamic';
export const generateMetadata = (props: AccountRouteProps) => authMetadata(props, 'en');
export default function Page(props: AccountRouteProps) { return AuthPage(props, 'en'); }
