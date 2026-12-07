import { AuthPage, authMetadata, type AccountRouteProps } from '../../../../components/account-pages';
export const dynamic = 'force-dynamic';
export const generateMetadata = (props: AccountRouteProps) => authMetadata(props, 'de');
export default function Page(props: AccountRouteProps) { return AuthPage(props, 'de'); }
