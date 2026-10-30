import { Suspense } from "react";

import { DocumentDetail } from "@/components/documents/document-detail";
import { Loading } from "@/components/loading";

export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <DocumentDetail />
    </Suspense>
  );
}
