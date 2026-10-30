import type { Metadata } from "next";
import { Suspense } from "react";

import { SignInForm } from "./sign-in-form";

export const metadata: Metadata = { title: "Sign in · Finura" };

export default function SignInPage() {
  return (
    <main className="mx-auto flex w-full max-w-md flex-1 flex-col justify-center gap-6 px-4 py-12">
      <header className="flex flex-col gap-2">
        <h1 className="text-2xl font-semibold tracking-tight">Sign in to Finura</h1>
        <p className="text-sm text-muted-foreground">
          Use an API token from <code className="font-mono">FINURA_API_PRINCIPALS</code>. It is kept
          in an httpOnly cookie on this device and is never readable by page scripts.
        </p>
      </header>
      <Suspense>
        <SignInForm />
      </Suspense>
      <p className="text-xs text-muted-foreground">
        No token yet? In <code className="font-mono">services/api</code> run{" "}
        <code className="font-mono">
          uv run python -m finura.cli token --name you --roles ingest,review
        </code>
        , add the printed line to <code className="font-mono">.env</code> and restart the API.
      </p>
    </main>
  );
}
