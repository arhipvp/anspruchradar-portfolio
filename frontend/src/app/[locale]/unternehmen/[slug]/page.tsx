import { CompanyPage, companyMetadata, type EntityProps } from "../../../../components/company-page";
export const generateMetadata = (props: EntityProps) => companyMetadata(props, 'de');
export default function Page(props: EntityProps) { return CompanyPage(props, 'de'); }
