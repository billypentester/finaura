"use client";

import { useSyncExternalStore } from "react";

const KEY = "finura.sidebar.collapsed";
const listeners = new Set<() => void>();
// Used when the browser blocks storage (some private modes): the choice then lasts for this page.
let memory = false;
let storageWorks = true;

function read(): boolean {
  if (!storageWorks) return memory;
  try {
    return window.localStorage.getItem(KEY) === "1";
  } catch {
    storageWorks = false;
    return memory;
  }
}

function write(collapsed: boolean) {
  memory = collapsed;
  try {
    window.localStorage.setItem(KEY, collapsed ? "1" : "0");
  } catch {
    storageWorks = false;
  }
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

/** Whether the desktop sidebar is collapsed to icons, remembered in this browser. */
export function useSidebarCollapsed(): [boolean, (collapsed: boolean) => void] {
  // Expanded on the server and during hydration; the stored choice applies right after.
  const collapsed = useSyncExternalStore(subscribe, read, () => false);
  return [collapsed, write];
}
