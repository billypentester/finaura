import { Suspense } from "react";

import { CompanyReport } from "@/components/company/company-report";
import { Loading } from "@/components/loading";

export default function CompanyPage() {
  return (
    <Suspense fallback={<Loading />}>
      <CompanyReport />
    </Suspense>
  );
}
