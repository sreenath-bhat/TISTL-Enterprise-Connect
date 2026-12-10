const MIX = { 50: 0.92, 100: 0.8, 200: 0.6, 300: 0.35, 400: 0, 500: -0.12, 600: -0.3, 700: -0.45, 800: -0.58, 900: -0.68 };
const VARS = [...Object.keys(MIX).map((k) => `--brand-${k}`), "--sidebar", "--primary", "--ring", "--brand-fg"];
export const HEX = /^#[0-9a-fA-F]{6}$/;

const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const mix = ([r, g, b], t) => [r, g, b].map((c) => Math.round(t >= 0 ? c + (255 - c) * t : c * (1 + t)));

function hsl([r, g, b]) {
  [r, g, b] = [r / 255, g / 255, b / 255];
  const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2, d = max - min;
  if (!d) return `0 0% ${Math.round(l * 100)}%`;
  const s = d / (1 - Math.abs(2 * l - 1));
  const h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return `${Math.round((h * 60 + 360) % 360)} ${Math.round(s * 100)}% ${Math.round(l * 100)}%`;
}

export function applyTheme({ primary, sidebar } = {}) {
  const root = document.documentElement.style;
  VARS.forEach((v) => root.removeProperty(v));
  if (HEX.test(primary || "")) {
    const base = rgb(primary);
    Object.entries(MIX).forEach(([k, t]) => root.setProperty(`--brand-${k}`, mix(base, t).join(" ")));
    root.setProperty("--primary", hsl(base));
    root.setProperty("--ring", hsl(base));
    const lum = (0.2126 * base[0] + 0.7152 * base[1] + 0.0722 * base[2]) / 255;
    root.setProperty("--brand-fg", lum > 0.55 ? "15 23 42" : "255 255 255");
  }
  if (HEX.test(sidebar || "")) root.setProperty("--sidebar", rgb(sidebar).join(" "));
}

export const logoUrl = (fid) => (fid ? `${process.env.REACT_APP_BACKEND_URL}/api/public/logo/${fid}` : null);
