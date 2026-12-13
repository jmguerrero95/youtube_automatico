/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        parchment: {
          50: "#fdfbf5",
          100: "#f8f1e2",
          200: "#f1e3c8",
          300: "#e7d1a8",
          400: "#d9b982",
          500: "#c79d5b",
          600: "#a97c3e",
          700: "#845c2d",
          800: "#5f4121",
          900: "#3d2a16",
        },
        ink: {
          50: "#f4f5f6",
          100: "#e5e7e9",
          200: "#c9cdd2",
          300: "#a3aab2",
          400: "#727b86",
          500: "#4d5661",
          600: "#353d47",
          700: "#242b34",
          800: "#171d24",
          900: "#0d1117",
        },
        sacred: {
          50: "#f3f7f4",
          100: "#e1ebe4",
          200: "#c4d7ca",
          300: "#9cbba7",
          400: "#6f9a7f",
          500: "#4f7d61",
          600: "#3c634c",
          700: "#314f3e",
          800: "#293f33",
          900: "#22352b",
        },
        gold: {
          300: "#e8cf8d",
          400: "#d9b65a",
          500: "#c49a37",
          600: "#a37b27",
        },
      },
      fontFamily: {
        display: ["Georgia", "Cambria", "Times New Roman", "serif"],
        body: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "sans-serif",
        ],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "monospace"],
      },
      boxShadow: {
        card: "0 12px 30px -18px rgba(61, 42, 22, 0.45)",
        glow: "0 0 0 1px rgba(217, 182, 90, 0.35), 0 16px 40px -22px rgba(61, 42, 22, 0.6)",
      },
      backgroundImage: {
        "parchment-grain":
          "radial-gradient(circle at 20% 20%, rgba(217,182,90,0.12), transparent 35%), radial-gradient(circle at 80% 0%, rgba(79,125,97,0.10), transparent 40%), radial-gradient(circle at 50% 100%, rgba(132,92,45,0.08), transparent 45%)",
      },
    },
  },
  plugins: [],
};
