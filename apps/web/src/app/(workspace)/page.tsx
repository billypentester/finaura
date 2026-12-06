import { Suspense } from "react";

import { AnalystPage } from "@/components/analyst/analyst-page";
import { Loading } from "@/components/loading";

export default function Page() {
  // The analyst reads the address (`?company=`), which is only known when the page is requested.
  return (
    <Suspense fallback={<Loading />}>
      <AnalystPage />
    </Suspense>
  );
}
