import { DiscoveryEntryPage, discoveryMetadata } from '../../../components/discovery-entry-page';
export const generateMetadata = () => discoveryMetadata('en');
export default function Page(props: Parameters<typeof DiscoveryEntryPage>[0]) { return DiscoveryEntryPage(props, 'en'); }
