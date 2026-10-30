import { Suspense } from "react";

import { AppSidebar, AppSidebarPlaceholder } from "@/components/workspace/app-sidebar";

export default function WorkspaceLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex min-h-dvh flex-1 flex-col md:flex-row">
      <Suspense fallback={<AppSidebarPlaceholder />}>
        <AppSidebar />
      </Suspense>
      <main className="flex min-w-0 flex-1 flex-col gap-6 px-4 py-6 sm:px-8">{children}</main>
    </div>
  );
}
