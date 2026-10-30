import { Suspense } from "react";

import { Loading } from "@/components/loading";
import { ReviewPage } from "@/components/review/review-page";

export default function Page() {
  return (
    <Suspense fallback={<Loading />}>
      <ReviewPage />
    </Suspense>
  );
}
