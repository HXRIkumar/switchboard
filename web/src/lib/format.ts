export const ms = (value: number | null | undefined) => (value == null ? "–" : value < 1000 ? `${Math.round(value)} ms` : `${(value / 1000).toFixed(1)} s`);

export const usd = (value: number | null | undefined) => (value == null ? "–" : value >= 1 ? `$${value.toFixed(2)}` : `$${value.toFixed(4)}`);

export const percent = (value: number | null | undefined, digits = 0) => (value == null ? "–" : `${(value * 100).toFixed(digits)}%`);

export const words = (value: string) => value.replaceAll("_", " ");

export const sentence = (value: string) => {
  const text = words(value);
  return text.charAt(0).toUpperCase() + text.slice(1);
};

export function ago(iso: string, now = Date.now()): string {
  const seconds = Math.max(0, (now - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return "now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h`;
  return `${Math.floor(seconds / 86400)}d`;
}

export const day = (iso: string) => new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
