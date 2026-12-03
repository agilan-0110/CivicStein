import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type Theme = "light" | "dark";
/** Citizen screens are light-first; public brand screens and staff consoles dark-first. */
export type Area = "public" | "citizen" | "staff";
const DEFAULTS: Record<Area, Theme> = { public: "dark", citizen: "light", staff: "dark" };
// Only the theme preference is stored. Auth values never touch browser storage.
const KEY = "civicstein.theme";

interface ThemeState {
  theme: Theme;
  area: Area;
  setArea: (area: Area) => void;
  toggle: () => void;
}

const ThemeContext = createContext<ThemeState | null>(null);

function readPrefs(): Partial<Record<Area, Theme>> {
  try {
    return JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Record<Area, Theme>>;
  } catch {
    return {};
  }
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [area, setArea] = useState<Area>("public");
  const [prefs, setPrefs] = useState<Partial<Record<Area, Theme>>>(readPrefs);
  const theme = prefs[area] ?? DEFAULTS[area];

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    document.documentElement.style.colorScheme = theme;
  }, [theme]);

  const toggle = useCallback(() => {
    setPrefs((current) => {
      const next = { ...current, [area]: (current[area] ?? DEFAULTS[area]) === "dark" ? "light" : "dark" } as const;
      try {
        localStorage.setItem(KEY, JSON.stringify(next));
      } catch {
        // Storage may be unavailable (private mode); the toggle still works for this visit.
      }
      return next;
    });
  }, [area]);

  const value = useMemo(() => ({ theme, area, setArea, toggle }), [theme, area, toggle]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeState {
  const context = useContext(ThemeContext);
  if (!context) throw new Error("useTheme must be used inside ThemeProvider");
  return context;
}

/** Layouts call this to select their area's default theme. */
export function useArea(area: Area): void {
  const { setArea } = useTheme();
  useEffect(() => setArea(area), [area, setArea]);
}