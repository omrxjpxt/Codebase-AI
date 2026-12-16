"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { useTheme } from "next-themes";
import { Menu, Moon, Sun, X } from "lucide-react";

export default function Navbar() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [mounted, setMounted] = useState(false);
  const pathname = usePathname();
  const { resolvedTheme, setTheme } = useTheme();

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!mobileOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setMobileOpen(false);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [mobileOpen]);

  const isDark = mounted ? resolvedTheme === "dark" : true;
  const toggleTheme = () => setTheme(isDark ? "light" : "dark");
  const closeMobileMenu = () => setMobileOpen(false);

  return (
    <nav className="fixed top-0 left-0 right-0 z-50 border-b border-[var(--border)] bg-[var(--bg-translucent)] backdrop-blur-sm">
      <div className="max-w-7xl mx-auto px-6 h-14 flex items-center justify-between">
        {/* Logo */}
        <Link href="/" onClick={closeMobileMenu} className="flex items-center gap-2.5 group">
          <div className="w-7 h-7 bg-[var(--logo-bg)] rounded-[6px] flex items-center justify-center">
            <svg width="14" height="14" viewBox="0 0 14 14" fill="none" aria-hidden="true">
              <rect x="1" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
              <rect x="8" y="1" width="5" height="5" rx="1" fill="var(--logo-fill)" />
              <rect x="1" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
              <rect x="8" y="8" width="5" height="5" rx="1" fill="var(--logo-fill)" />
            </svg>
          </div>
          <span className="text-[15px] font-semibold tracking-tight text-[var(--primary-text)]">
            CodeBase AI
          </span>
        </Link>

        {/* Desktop nav */}
        <div className="hidden md:flex items-center gap-7">
          <Link
            href="/#features"
            className="text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
          >
            Features
          </Link>
          <Link
            href="/#pricing"
            className="text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
          >
            Pricing
          </Link>
          <Link
            href="/docs"
            className={`text-[13px] transition-colors ${
              pathname === "/docs"
                ? "text-[var(--primary-text)] font-medium"
                : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
            }`}
          >
            Documentation
          </Link>
        </div>

        {/* Desktop actions */}
        <div className="hidden md:flex items-center gap-3">
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
            title={isDark ? "Switch to light mode" : "Switch to dark mode"}
            className="w-8 h-8 rounded-[8px] border border-[var(--border)] bg-[var(--surface)] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:border-[var(--border-hover)] flex items-center justify-center transition-colors"
          >
            {mounted ? (isDark ? <Sun size={15} /> : <Moon size={15} />) : <Sun size={15} className="opacity-0" />}
          </button>
          <Link
            href="/login"
            className="text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors px-3 py-1.5"
          >
            Login
          </Link>
          <Link
            href="/signup"
            className="text-[13px] font-medium bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] px-4 py-1.5 rounded-[8px] hover:bg-[var(--btn-primary-hover)] transition-colors"
          >
            Get Started
          </Link>
        </div>

        {/* Mobile controls */}
        <div className="md:hidden flex items-center gap-2">
          <button
            type="button"
            onClick={toggleTheme}
            aria-label={isDark ? "Switch to light mode" : "Switch to dark mode"}
            title={isDark ? "Switch to light mode" : "Switch to dark mode"}
            className="w-8 h-8 rounded-[8px] border border-[var(--border)] bg-[var(--surface)] text-[var(--secondary-text)] hover:text-[var(--primary-text)] flex items-center justify-center transition-colors"
          >
            {mounted ? (isDark ? <Sun size={15} /> : <Moon size={15} />) : <Sun size={15} className="opacity-0" />}
          </button>
          <button
            type="button"
            aria-label={mobileOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={mobileOpen}
            aria-controls="mobile-nav-menu"
            className="p-1.5 rounded-[8px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] hover:bg-[var(--surface)] transition-colors"
            onClick={() => setMobileOpen((prev) => !prev)}
          >
            {mobileOpen ? <X size={20} /> : <Menu size={20} />}
          </button>
        </div>
      </div>

      {/* Mobile menu */}
      {mobileOpen && (
        <div
          id="mobile-nav-menu"
          className="md:hidden border-t border-[var(--border)] bg-[var(--background)] px-6 py-4 flex flex-col gap-4"
        >
          <Link
            href="/#features"
            onClick={closeMobileMenu}
            className="text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
          >
            Features
          </Link>
          <Link
            href="/#pricing"
            onClick={closeMobileMenu}
            className="text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
          >
            Pricing
          </Link>
          <Link
            href="/docs"
            onClick={closeMobileMenu}
            className={`text-[13px] transition-colors ${
              pathname === "/docs"
                ? "text-[var(--primary-text)] font-medium"
                : "text-[var(--secondary-text)] hover:text-[var(--primary-text)]"
            }`}
          >
            Documentation
          </Link>
          <hr className="border-[var(--border)]" />
          <Link
            href="/login"
            onClick={closeMobileMenu}
            className="text-[13px] text-[var(--secondary-text)] hover:text-[var(--primary-text)] transition-colors"
          >
            Login
          </Link>
          <Link
            href="/signup"
            onClick={closeMobileMenu}
            className="text-[13px] font-medium bg-[var(--btn-primary-bg)] text-[var(--btn-primary-text)] hover:bg-[var(--btn-primary-hover)] px-4 py-2 rounded-[8px] text-center transition-colors"
          >
            Get Started
          </Link>
        </div>
      )}
    </nav>
  );
}
