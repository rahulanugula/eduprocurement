/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#eef4ff',
          100: '#d9e6ff',
          200: '#bcd4ff',
          300: '#8eb8ff',
          400: '#5992ff',
          500: '#336aff',
          600: '#1d49f5',
          700: '#1636e1',
          800: '#182db6',
          900: '#1a2c8f',
          950: '#141d57',
        },
        school: {
          navy: '#0f172a',
          slate: '#1e293b',
          emerald: '#059669',
          amber: '#d97706',
          crimson: '#dc2626',
        },
      },
    },
  },
  plugins: [],
}
