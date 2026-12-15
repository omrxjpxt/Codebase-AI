"use client";

import * as React from "react";
import { ThemeProvider as NextThemesProvider, useTheme } from "next-themes";
import { Toaster } from "sonner";

export function ThemeProvider({ children, ...props }: React.ComponentProps<typeof NextThemesProvider>) {
  return <NextThemesProvider {...props}>{children}</NextThemesProvider>;
}

/**
 * Renders the Sonner toast container synchronized with the active next-themes mode.
 */
export function ThemedToaster() {
  const { theme } = useTheme();
  const toasterTheme: "light" | "dark" | "system" =
    theme === "light" || theme === "dark" || theme === "system" ? theme : "dark";

  return <Toaster richColors position="bottom-right" theme={toasterTheme} />;
}
