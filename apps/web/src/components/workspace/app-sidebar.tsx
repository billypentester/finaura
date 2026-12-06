"use client";

import { Dialog } from "@base-ui/react/dialog";
import type { Company } from "@finura/shared-types";
import { FileText, Menu, MessageSquareText, PanelLeftClose, PanelLeftOpen, Search, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "cn";
import { type ReactNode, type RefObject, useRef, useState } from "react";

import { ApiStatus } from "@/components/api-status";
import { Button } from "@/components/ui/button";
import { useCompanies } from "@/lib/queries";
import { useSidebarCollapsed } from "@/lib/use-sidebar-collapsed";

interface NavProps {
  pathname: string;
  collapsed: boolean;
  /** Called when a link is followed (closes the mobile drawer). */
  onNavigate?: () => void;
}

function NavLink({
  href,
  active,
  collapsed,
  label,
  icon,
  onNavigate,
  children,
}: {
  href: string;
  active: boolean;
  collapsed: boolean;
  label: string;
  icon: ReactNode;
  onNavigate?: () => void;
  children?: ReactNode;
}) {
  return (
    <Link
      href={href}
      onClick={onNavigate}
      aria-current={active ? "page" : undefined}
      title={collapsed ? label : undefined}
      className={cn(
        "relative flex h-8 items-center gap-2.5 rounded-md px-2 text-sm text-sidebar-foreground/80 transition-colors",
        "hover:bg-sidebar-accent hover:text-sidebar-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
        active &&
          "bg-sidebar-accent font-medium text-sidebar-accent-foreground before:absolute before:inset-y-1.5 before:-left-2 before:w-0.5 before:rounded-full before:bg-foreground",
        collapsed && "justify-center px-0",
      )}
    >
      {icon}
      {collapsed ? <span className="sr-only">{label}</span> : (children ?? label)}
    </Link>
  );
}

function SectionLabel({ children, collapsed }: { children: ReactNode; collapsed: boolean }) {
  if (collapsed) return <div aria-hidden className="mx-2 my-1 border-t" />;
  return <h2 className="eyebrow px-2 pb-1">{children}</h2>;
}

/** Companies by sector, filtered by symbol or name. */
function groupBySector(companies: Company[], filter: string): [string, Company[]][] {
  const needle = filter.trim().toLowerCase();
  const groups = new Map<string, Company[]>();
  for (const company of companies) {
    if (needle && !company.symbol.toLowerCase().includes(needle) && !company.name.toLowerCase().includes(needle)) {
      continue;
    }
    const sector = company.sector.name;
    groups.set(sector, [...(groups.get(sector) ?? []), company]);
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

function CompanyNav({
  pathname,
  collapsed,
  onNavigate,
  searchRef,
}: NavProps & { searchRef: RefObject<HTMLInputElement | null> }) {
  const companies = useCompanies();
  const [filter, setFilter] = useState("");
  const items = companies.data?.items ?? [];
  // The rail has no search box, so a filter typed before collapsing does not hide companies.
  const groups = groupBySector(items, collapsed ? "" : filter);

  if (companies.isPending) {
    return (
      <div role="status" aria-label="Loading companies" className="flex flex-col gap-1.5 px-2">
        {Array.from({ length: 4 }, (_, i) => (
          <span key={i} className="h-6 animate-pulse rounded bg-sidebar-accent" />
        ))}
      </div>
    );
  }
  if (companies.isError) {
    return collapsed ? null : <p className="px-2 text-xs text-muted-foreground">Companies could not be loaded.</p>;
  }

  return (
    <div className="flex flex-col gap-2">
      {collapsed ? null : (
        <label className="relative mx-0.5 block">
          <span className="sr-only">Search companies</span>
          <Search aria-hidden className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground" />
          <input
            ref={searchRef}
            type="search"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setFilter("");
            }}
            placeholder="Symbol or name"
            className="h-8 w-full rounded-md border border-sidebar-border bg-background pr-2 pl-7 text-sm outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/40"
          />
        </label>
      )}
      {groups.length === 0 ? (
        <p className="px-2 text-xs text-muted-foreground">No company matches &ldquo;{filter}&rdquo;.</p>
      ) : (
        groups.map(([sector, companies]) => (
          <div key={sector} className="flex flex-col gap-0.5">
            {collapsed ? null : <h3 className="truncate px-2 pt-1 text-xs text-muted-foreground">{sector}</h3>}
            <ul className="flex flex-col gap-0.5">
              {companies.map((company) => {
                const href = `/companies/${company.symbol}`;
                return (
                  <li key={company.id}>
                    <NavLink
                      href={href}
                      active={pathname.startsWith(href)}
                      collapsed={collapsed}
                      label={`${company.symbol} · ${company.name}`}
                      onNavigate={onNavigate}
                      icon={
                        collapsed ? (
                          <span aria-hidden className="text-[0.625rem] font-semibold tracking-tight">
                            {company.symbol}
                          </span>
                        ) : null
                      }
                    >
                      <span className="w-12 shrink-0 text-xs font-semibold tracking-wide">{company.symbol}</span>
                      <span className="truncate text-muted-foreground" title={company.name}>
                        {company.name}
                      </span>
                    </NavLink>
                  </li>
                );
              })}
            </ul>
          </div>
        ))
      )}
    </div>
  );
}

function Brand({ collapsed }: { collapsed: boolean }) {
  return (
    <Link href="/" className="flex min-w-0 items-baseline gap-2 rounded-md focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none">
      <span className="font-editorial text-xl leading-none">{collapsed ? "F" : "Finura"}</span>
      {collapsed ? <span className="sr-only">Finura</span> : <span className="eyebrow truncate">PSX research</span>}
    </Link>
  );
}

/** The navigation shared by the desktop sidebar and the mobile drawer. */
function SidebarNav({
  pathname,
  collapsed,
  onNavigate,
  onSearch,
  searchRef,
}: NavProps & { onSearch?: () => void; searchRef: RefObject<HTMLInputElement | null> }) {
  const iconClass = "size-4 shrink-0";
  return (
    <nav aria-label="Main" className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-3 py-2">
      <div className="flex flex-col gap-0.5">
        <SectionLabel collapsed={collapsed}>Workspace</SectionLabel>
        <NavLink
          href="/"
          active={pathname === "/"}
          collapsed={collapsed}
          label="Analyst"
          icon={<MessageSquareText className={iconClass} aria-hidden />}
          onNavigate={onNavigate}
        />
        <NavLink
          href="/documents"
          active={pathname.startsWith("/documents") || pathname.startsWith("/review")}
          collapsed={collapsed}
          label="Documents & review"
          icon={<FileText className={iconClass} aria-hidden />}
          onNavigate={onNavigate}
        />
      </div>
      <div className="flex flex-col gap-0.5">
        <SectionLabel collapsed={collapsed}>Research</SectionLabel>
        {collapsed && onSearch ? (
          <Button variant="ghost" size="icon-sm" className="mx-auto" onClick={onSearch} title="Search companies">
            <Search aria-hidden />
            <span className="sr-only">Search companies</span>
          </Button>
        ) : null}
        <CompanyNav pathname={pathname} collapsed={collapsed} onNavigate={onNavigate} searchRef={searchRef} />
      </div>
    </nav>
  );
}

const DESKTOP_CLASS =
  "sticky top-0 hidden h-dvh shrink-0 flex-col border-r bg-sidebar text-sidebar-foreground transition-[width] duration-200 md:flex";

/** Shown while the current path is resolved (it is not known when prerendering). */
export function AppSidebarPlaceholder() {
  return (
    <>
      <div className="flex h-12 items-center border-b px-4 md:hidden">
        <span className="font-editorial text-lg">Finura</span>
      </div>
      <aside className={cn(DESKTOP_CLASS, "w-64 px-5 py-4")}>
        <span className="font-editorial text-xl">Finura</span>
      </aside>
    </>
  );
}

function MobileNav({ pathname }: { pathname: string }) {
  const [open, setOpen] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);
  const close = () => setOpen(false);
  return (
    <div className="sticky top-0 z-30 flex h-12 items-center justify-between gap-2 border-b bg-background/95 px-4 backdrop-blur md:hidden">
      <Brand collapsed={false} />
      <Dialog.Root open={open} onOpenChange={setOpen}>
        <Dialog.Trigger render={<Button variant="ghost" size="icon" aria-label="Open navigation" />}>
          <Menu />
        </Dialog.Trigger>
        <Dialog.Portal>
          <Dialog.Backdrop className="fixed inset-0 z-40 bg-black/30 transition-opacity duration-200 data-ending-style:opacity-0 data-starting-style:opacity-0" />
          <Dialog.Popup className="fixed inset-y-0 left-0 z-50 flex w-72 max-w-[85vw] flex-col bg-sidebar text-sidebar-foreground shadow-xl outline-none transition-transform duration-200 data-ending-style:-translate-x-full data-starting-style:-translate-x-full">
            <div className="flex h-12 items-center justify-between gap-2 border-b px-4">
              <Dialog.Title className="sr-only">Navigation</Dialog.Title>
              <Brand collapsed={false} />
              <Dialog.Close render={<Button variant="ghost" size="icon-sm" aria-label="Close navigation" />}>
                <X />
              </Dialog.Close>
            </div>
            <SidebarNav pathname={pathname} collapsed={false} onNavigate={close} searchRef={searchRef} />
            <div className="border-t px-5 py-3">
              <ApiStatus />
            </div>
          </Dialog.Popup>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}

export function AppSidebar() {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useSidebarCollapsed();
  const searchRef = useRef<HTMLInputElement>(null);

  function search() {
    setCollapsed(false);
    // The input exists once the sidebar has re-rendered expanded.
    requestAnimationFrame(() => searchRef.current?.focus());
  }

  return (
    <>
      <MobileNav pathname={pathname} />
      <aside aria-label="Sidebar" className={cn(DESKTOP_CLASS, collapsed ? "w-15" : "w-64")}>
        <div className={cn("flex h-14 items-center gap-2 px-5", collapsed && "justify-center px-0")}>
          {collapsed ? null : <Brand collapsed={false} />}
          <Button
            variant="ghost"
            size="icon-sm"
            className={cn("text-muted-foreground", !collapsed && "ml-auto")}
            onClick={() => setCollapsed(!collapsed)}
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!collapsed}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
          </Button>
        </div>
        <SidebarNav pathname={pathname} collapsed={collapsed} onSearch={search} searchRef={searchRef} />
        <div className={cn("border-t px-5 py-3", collapsed && "px-2")}>
          <ApiStatus compact={collapsed} />
        </div>
      </aside>
    </>
  );
}
