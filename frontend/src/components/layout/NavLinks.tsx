import { motion } from "motion/react";
import { Link, useLocation } from "wouter";
import { useProject } from "@/api/queries";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { type NavItem, navItems } from "./nav-items";

function isActive(item: NavItem, location: string): boolean {
  return item.href === "/" ? location === "/" : location.startsWith(item.href);
}

/** Navigation horizontale (bureau) ou verticale (menu mobile). */
export function NavLinks({ vertical = false, onNavigate }: { vertical?: boolean; onNavigate?: () => void }) {
  const t = useT();
  const { data: project } = useProject();
  const [location] = useLocation();

  return (
    <nav className={cn("flex gap-1", vertical ? "flex-col" : "items-center")}>
      {navItems(project, t).map((item) => {
        const active = isActive(item, location);
        const content = (
          <>
            {active && !vertical && (
              <motion.span
                layoutId="nav-active"
                className="absolute inset-0 rounded-md bg-accent"
                transition={{ type: "spring", stiffness: 500, damping: 40 }}
              />
            )}
            <item.icon className="relative size-4 shrink-0 opacity-70" />
            <span className="relative truncate">{item.label}</span>
            {vertical && item.hint && <span className="relative ml-auto font-mono text-xs text-muted-foreground">{item.hint}</span>}
          </>
        );
        const className = cn(
          "relative flex items-center gap-2 rounded-md px-3 text-[13px] font-medium transition-colors",
          vertical ? "h-11" : "h-8",
          active ? "text-foreground" : "text-muted-foreground hover:text-foreground",
          vertical && active && "bg-accent",
        );
        return (
          <Link key={item.key} href={item.href} className={className} onClick={onNavigate}>
            {content}
          </Link>
        );
      })}
    </nav>
  );
}
