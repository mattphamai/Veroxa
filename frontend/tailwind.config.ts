import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        obsidian: "#07070A",
        surface: "#111118",
        "surface-elevated": "#181823",
        accent: {
          rose: "#FF3B7F",
          violet: "#8B5CF6",
          cyan: "#22D3EE",
        },
      },
    },
  },
  plugins: [],
};

export default config;
