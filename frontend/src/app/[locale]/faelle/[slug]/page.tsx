import { CasePage, caseMetadata } from "../../../../components/case-page";
import type { EntityProps } from "../../../../components/company-page";
export const generateMetadata = (props: EntityProps) => caseMetadata(props, 'de');
export default function Page(props: EntityProps) { return CasePage(props, 'de'); }
