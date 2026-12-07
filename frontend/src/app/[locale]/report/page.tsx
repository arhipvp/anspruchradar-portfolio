import { SignalPage, signalMetadata } from '../../../components/signal-page';
export const generateMetadata = () => signalMetadata('en');
export default function Page(props: { params: Promise<{ locale: string }> }) { return <SignalPage {...props} locale="en" />; }
