/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        bunq: {
          DEFAULT: "#0e1b39",
          accent: "#17d3a2",
          warm: "#f3f5fb",
          soft: "#eff2fb",
          danger: "#ef4444",
          amber: "#f59e0b",
        },
      },
      fontFamily: {
        sans: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "sans-serif",
        ],
      },
      boxShadow: {
        card: "0 8px 24px -12px rgba(14, 27, 57, 0.15)",
      },
    },
  },
  plugins: [],
};
