import type { BankTransaction } from "../api/endpoints";

export const STATEMENT_COLUMNS = ["bank_line_id", "value_date", "debit_inr", "reference", "description", "currency"] as const;

/** Minimal RFC 4180 parser: quoted fields, doubled quotes, CRLF. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') { field += '"'; i += 1; }
      else if (ch === '"') quoted = false;
      else field += ch;
    } else if (ch === '"' && field === "") quoted = true;
    else if (ch === ",") { row.push(field); field = ""; }
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i += 1;
      row.push(field); field = "";
      if (row.some((cell) => cell !== "")) rows.push(row);
      row = [];
    } else field += ch;
  }
  row.push(field);
  if (row.some((cell) => cell !== "")) rows.push(row);
  return rows;
}

export interface ParsedStatement {
  transactions: BankTransaction[];
  problems: string[];
}

/** Reads a bank statement CSV. Values are sent as typed; the backend validates them. */
export function parseStatement(text: string): ParsedStatement {
  const rows = parseCsv(text.replace(/^\uFEFF/, ""));
  const problems: string[] = [];
  if (!rows.length) return { transactions: [], problems: ["The file is empty."] };
  const header = (rows[0] ?? []).map((h) => h.trim().toLowerCase());
  if (!header.includes("bank_line_id")) problems.push("The header must include bank_line_id.");
  const unknown = header.filter((h) => h && !(STATEMENT_COLUMNS as readonly string[]).includes(h));
  if (unknown.length) problems.push(`Ignored columns: ${unknown.join(", ")}.`);
  const transactions = rows.slice(1).map((cells) => {
    const line: Record<string, string> = {};
    header.forEach((name, index) => {
      if ((STATEMENT_COLUMNS as readonly string[]).includes(name)) line[name] = (cells[index] ?? "").trim();
    });
    if (line.currency === "") delete line.currency; // the backend default (INR) applies
    return line as unknown as BankTransaction;
  });
  if (!transactions.length) problems.push("The file has a header but no rows.");
  return { transactions, problems };
}
