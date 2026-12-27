/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Noto Sans SC"', '"HarmonyOS Sans SC"', '"Microsoft YaHei UI"', "sans-serif"],
        display: ['"ZCOOL XiaoWei"', '"Noto Serif SC"', '"Noto Sans SC"', "serif"],
        mono: ['"JetBrains Mono"', '"Cascadia Code"', "Consolas", "monospace"],
      },
      colors: {
        forest: {
          50: "#f3f9f4",
          100: "#e3f2e7",
          200: "#c7e4cf",
          300: "#9cd0ac",
          400: "#68b382",
          500: "#3f9460",
          600: "#2f784c",
          700: "#26603e",
          800: "#214d34",
          900: "#1c3f2b",
        },
        ribbon: {
          50: "#fef6f1",
          100: "#fde9de",
          200: "#fbd0ba",
          400: "#ed986e",
          500: "#e07a5f",
          600: "#c96247",
        },
      },
      boxShadow: {
        glass: "0 8px 32px rgba(34, 84, 54, 0.08), inset 0 1px 0 rgba(255, 255, 255, 0.85)",
        "glass-hover": "0 14px 40px rgba(34, 84, 54, 0.13), inset 0 1px 0 rgba(255, 255, 255, 0.95)",
      },
    },
  },
  plugins: [],
};
