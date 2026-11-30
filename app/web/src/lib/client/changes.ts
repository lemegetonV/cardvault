"use client";

import { useEffect } from "react";

/**
 * A tiny page-wide signal: something outside the page (the support assistant) changed the
 * customer's data, so pages that show it should load it again.
 */
const EVENT = "cardvault:data-changed";

export function announceDataChanged(): void {
  window.dispatchEvent(new Event(EVENT));
}

export function useOnDataChanged(reload: () => void): void {
  useEffect(() => {
    window.addEventListener(EVENT, reload);
    return () => window.removeEventListener(EVENT, reload);
  }, [reload]);
}
