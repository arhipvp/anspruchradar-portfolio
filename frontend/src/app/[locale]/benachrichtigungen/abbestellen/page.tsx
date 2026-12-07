import { UnsubscribePage, unsubscribeMetadata } from '../../../../components/unsubscribe-page';
export const dynamic = 'force-dynamic';
export const generateMetadata = () => unsubscribeMetadata('de');
export default function Page({ params }: { params: Promise<{ locale: string }> }) { return <UnsubscribePage params={params} locale="de" />; }
