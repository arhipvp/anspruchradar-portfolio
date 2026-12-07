"use client";

import { useEffect } from "react";
import { usePathname } from "next/navigation";
import { localeFromPath } from "../lib/i18n";

export function DocumentLanguage() {
  const locale = localeFromPath(usePathname());
  useEffect(() => { document.documentElement.lang = locale; }, [locale]);
  return null;
}
