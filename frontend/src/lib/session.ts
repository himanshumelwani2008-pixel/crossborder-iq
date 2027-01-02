// Holds the quote chosen on the comparison screen until a payment is created.
// It is the backend's own reply, kept in sessionStorage; nothing is invented.
import type { Quote } from "../api/endpoints";

const KEY = "cbiq.selected";

export interface Selection {
  quote: Quote;
  providerId: string;
}

export function saveSelection(selection: Selection) {
  sessionStorage.setItem(KEY, JSON.stringify(selection));
}

export function loadSelection(): Selection | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Selection) : null;
  } catch {
    return null;
  }
}

export function clearSelection() {
  sessionStorage.removeItem(KEY);
}
