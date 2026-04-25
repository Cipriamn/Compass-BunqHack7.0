/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        bunq: {
          DEFAULT: "#FFFFFF",
          accent: "#AAFF00",
          warm: "#000000",
          soft: "#1C1C1E",
          "surface-high": "#2A2A2C",
          danger: "#FF3B30",
          amber: "#FFBB00",
          blue: "#438FFF",
          purple: "#9D50BB",
          green: "#40BF4A",
        },
      },
      fontFamily: {
        sans: [
          "Open Sans",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "Segoe UI",
          "Roboto",
          "sans-serif",
        ],
      },
      boxShadow: {
        card: "0 1px 0 0 rgba(255,255,255,0.06)",
      },
    },
  },
  plugins: [require("@tailwindcss/typography")],
};
