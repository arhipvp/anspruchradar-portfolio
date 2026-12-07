import { CheckEntryPage, checkMetadata } from '../../../../../components/check-entry-page';
import type { EntityProps } from '../../../../../components/company-page';
export const generateMetadata = (props: EntityProps) => checkMetadata(props, 'de');
export default function Page(props: EntityProps) { return CheckEntryPage(props, 'de'); }
