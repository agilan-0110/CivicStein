import type { Config } from "tailwindcss";
import animate from "tailwindcss-animate";

// Graphite & Lime design system. Semantic tokens come from CSS variables in
// src/index.css so light (citizen) and dark (staff) themes share components.
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    container: { center: true, padding: "1rem", screens: { "2xl": "1280px" } },
    extend: {
      colors: {
        graphite: "#171A1F",
        lime: "#C5F36B",
        gunmetal: "#30363F",
        surface: "#22272E",
        canvas: "#F4F5F7",
        success: "#16A34A",
        info: "#2563EB",
        warning: "#D97706",
        critical: "#DC2626",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        card: { DEFAULT: "hsl(var(--card))", foreground: "hsl(var(--card-foreground))" },
        muted: { DEFAULT: "hsl(var(--muted))", foreground: "hsl(var(--muted-foreground))" },
        primary: { DEFAULT: "hsl(var(--primary))", foreground: "hsl(var(--primary-foreground))" },
        accent: { DEFAULT: "hsl(var(--accent))", foreground: "hsl(var(--accent-foreground))" },
        destructive: { DEFAULT: "hsl(var(--destructive))", foreground: "hsl(var(--destructive-foreground))" },
        border: "hsl(var(--border))",
        input: "hsl(var(--input))",
        ring: "hsl(var(--ring))",
      },
      fontFamily: {
        heading: ['"Space Grotesk"', "Inter", "system-ui", "sans-serif"],
        sans: ["Inter", '"Noto Sans Tamil"', "system-ui", "sans-serif"],
        tamil: ['"Noto Sans Tamil"', "Inter", "sans-serif"],
      },
      borderRadius: { lg: "0.875rem", md: "0.625rem", sm: "0.375rem" },
    },
  },
  plugins: [animate],
} satisfies Config;