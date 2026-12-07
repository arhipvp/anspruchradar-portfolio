import { DiscoveryEntryPage, discoveryMetadata } from '../../../components/discovery-entry-page';
export const generateMetadata = () => discoveryMetadata('de');
export default function Page(props: Parameters<typeof DiscoveryEntryPage>[0]) { return DiscoveryEntryPage(props, 'de'); }
