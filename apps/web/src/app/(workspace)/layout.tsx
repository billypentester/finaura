import { Suspense } from "react";

import { ConversationProvider } from "@/components/analyst/conversation";
import { AppSidebar, AppSidebarPlaceholder } from "@/components/workspace/app-sidebar";

export default function WorkspaceLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex min-h-dvh flex-1 flex-col md:flex-row">
      <Suspense fallback={<AppSidebarPlaceholder />}>
        <AppSidebar />
      </Suspense>
      <main className="mx-auto flex w-full max-w-7xl min-w-0 flex-1 flex-col gap-6 px-4 py-6 sm:px-8 sm:py-8">
        {/* Here, not in the analyst page, so the conversation survives visiting a company's report. */}
        <ConversationProvider>{children}</ConversationProvider>
      </main>
    </div>
  );
}
