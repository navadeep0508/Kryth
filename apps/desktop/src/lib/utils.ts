import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** Canonical comparison key for project paths (Windows case/separator insensitive). */
export function projectPathKey(path: string): string {
  return path.trim().replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
}

/**
 * Normalize a picked project folder: trim whitespace and drop trailing
 * separators without ever turning a drive root (`C:\`) into a drive-relative
 * path (`C:`), which Python would misread as a relative path.
 */
export function normalizeProjectPath(path: string): string {
  const clean = path.trim();
  if (!clean) return clean;
  const stripped = clean.replace(/[\\/]+$/, "");
  if (stripped && !/^[a-zA-Z]:$/.test(stripped)) return stripped;
  return clean;
}

const FILE_SIZE_UNITS = ["KB", "MB", "GB", "TB"] as const;
const fileSizeFormatter = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });

export function formatFileSize(bytes: number) {
  if (Math.abs(bytes) < 1024) {
    return `${bytes} ${bytes === 1 ? "byte" : "bytes"}`;
  }

  let value = bytes / 1024;
  let unit: string = FILE_SIZE_UNITS[0];

  for (let index = 1; Math.abs(value) >= 1024 && index < FILE_SIZE_UNITS.length; index += 1) {
    value /= 1024;
    unit = FILE_SIZE_UNITS[index];
  }

  return `${fileSizeFormatter.format(value)} ${unit}`;
}
