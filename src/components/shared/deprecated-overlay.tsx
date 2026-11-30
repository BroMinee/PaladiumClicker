import Link from "next/link";
import { ReactNode } from "react";

interface DeprecatedOverlayProps {
  children: ReactNode;
  title?: string;
  description?: string;
  alternative?: { href: string; label: string };
  extra?: ReactNode;
}

/**
 * Display the content grayed out and non-interactive, with a visible deprecation message on top.
 */
export function DeprecatedOverlay({
  children,
  title = "Cette page est dépréciée",
  description = "Cette fonctionnalité ne fonctionne plus. Le contenu ci-dessous est affiché à titre indicatif uniquement.",
  alternative,
  extra,
}: DeprecatedOverlayProps) {
  return (
    <div className="relative min-h-[60vh]">
      <div
        aria-hidden="true"
        inert
        className="pointer-events-none select-none grayscale opacity-40 blur-[1px]"
      >
        {children}
      </div>

      <div className="absolute inset-0 z-20 bg-background/30">
        <div className="sticky top-1/3 flex justify-center px-4 pt-24">
          <div
            role="alert"
            className="max-w-lg w-full rounded-xl border-2 border-red-500 bg-card p-6 text-center shadow-2xl shadow-red-500/20"
          >
            <p className="text-4xl mb-2">⚠️</p>
            <h2 className="text-2xl font-extrabold text-red-500 mb-3">{title}</h2>
            <p className="text-card-foreground">{description}</p>
            {extra && <div className="mt-3 text-sm text-muted-foreground">{extra}</div>}
            {alternative && (
              <Link
                href={alternative.href}
                className="inline-block mt-5 rounded-lg bg-primary px-4 py-2 font-semibold text-primary-foreground hover:opacity-90 transition-opacity"
              >
                {alternative.label}
              </Link>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
