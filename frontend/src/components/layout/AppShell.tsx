import { Boxes } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "wouter";
import { useT } from "@/i18n";
import { LanguageSwitch } from "./LanguageSwitch";
import { MobileNav } from "./MobileNav";
import { NavLinks } from "./NavLinks";
import { ThemeToggle } from "./ThemeToggle";

export function AppShell({ children }: { children: ReactNode }) {
  const t = useT();
  return (
    <div className="app-glow min-h-dvh">
      <header className="sticky top-0 z-40 border-b bg-background/75 backdrop-blur-xl supports-[backdrop-filter]:bg-background/60">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4 sm:px-6">
          <MobileNav />
          <Link href="/" className="flex shrink-0 items-center gap-2 text-sm font-semibold tracking-tight">
            <span className="flex size-7 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-sm">
              <Boxes className="size-4" />
            </span>
            <span className="hidden sm:inline">{t.app.name}</span>
          </Link>
          <div className="hidden min-w-0 flex-1 justify-center md:flex">
            <NavLinks />
          </div>
          <div className="ml-auto flex items-center gap-1.5 md:ml-0">
            <LanguageSwitch />
            <ThemeToggle />
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-6xl px-4 pb-[max(4rem,env(safe-area-inset-bottom))] pt-8 sm:px-6 sm:pt-10">
        {children}
      </main>
    </div>
  );
}
