"use client";

import { Building2, FileText, LogIn, LogOut, MessageSquareText } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "cn";
import type { ReactNode } from "react";

import { signOut } from "@/app/sign-in/actions";
import { ApiStatus } from "@/components/api-status";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { useCompanies, useMe } from "@/lib/queries";

function NavLink({ href, children, active }: { href: string; children: ReactNode; active: boolean }) {
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex items-center gap-2 rounded-md px-2 py-1.5 text-sm transition-colors hover:bg-sidebar-accent",
        active && "bg-sidebar-accent font-medium text-sidebar-accent-foreground",
      )}
    >
      {children}
    </Link>
  );
}

function CompanyLinks({ pathname }: { pathname: string }) {
  const { data } = useCompanies();
  if (!data) return null;
  return (
    <ul className="flex flex-col gap-0.5">
      {data.items.map((company) => {
        const href = `/companies/${company.symbol}`;
        return (
          <li key={company.id}>
            <NavLink href={href} active={pathname.startsWith(href)}>
              <span className="w-14 font-mono text-xs">{company.symbol}</span>
              <span className="truncate text-muted-foreground">{company.name}</span>
            </NavLink>
          </li>
        );
      })}
    </ul>
  );
}

function SessionPanel() {
  const { data: me, isPending } = useMe();
  if (isPending) return null;
  if (!me) {
    return (
      <Link href="/sign-in" className={buttonVariants({ variant: "outline", size: "sm" })}>
        <LogIn data-icon="inline-start" />
        Sign in
      </Link>
    );
  }
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-1.5 text-sm">
        <span className="font-medium">{me.name}</span>
        {me.roles.map((role) => (
          <Badge key={role} variant="secondary">
            {role}
          </Badge>
        ))}
      </div>
      <form action={signOut}>
        <Button type="submit" variant="ghost" size="sm">
          <LogOut data-icon="inline-start" />
          Sign out
        </Button>
      </form>
    </div>
  );
}

const SIDEBAR_CLASS =
  "flex w-full shrink-0 flex-col gap-6 border-b bg-sidebar p-4 text-sidebar-foreground md:sticky md:top-0 md:h-dvh md:w-64 md:overflow-y-auto md:border-r md:border-b-0";

/** Shown while the current path is resolved (it is not known when prerendering). */
export function AppSidebarPlaceholder() {
  return (
    <aside className={SIDEBAR_CLASS}>
      <span className="text-lg font-semibold tracking-tight">Finura</span>
    </aside>
  );
}

export function AppSidebar() {
  const pathname = usePathname();
  return (
    <aside className={SIDEBAR_CLASS}>
      <Link href="/" className="text-lg font-semibold tracking-tight">
        Finura
      </Link>
      <nav aria-label="Workspace" className="flex flex-col gap-4">
        <div className="flex flex-col gap-0.5">
          <NavLink href="/" active={pathname === "/"}>
            <MessageSquareText className="size-4" aria-hidden />
            Analyst
          </NavLink>
          <NavLink href="/documents" active={pathname.startsWith("/documents") || pathname.startsWith("/review")}>
            <FileText className="size-4" aria-hidden />
            Documents and review
          </NavLink>
        </div>
        <div className="flex flex-col gap-1">
          <h2 className="flex items-center gap-2 px-2 text-xs font-medium text-muted-foreground">
            <Building2 className="size-3.5" aria-hidden />
            Companies
          </h2>
          <CompanyLinks pathname={pathname} />
        </div>
      </nav>
      <div className="mt-auto flex flex-col gap-4">
        <SessionPanel />
        <ApiStatus />
      </div>
    </aside>
  );
}
