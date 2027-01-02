import { describe, expect, it } from "vitest";

import { parseCsv, parseStatement } from "./csv";

describe("statement CSV", () => {
  it("parses quoted fields and CRLF", () => {
    expect(parseCsv('a,b\r\n"x, y","say ""hi"""\r\n')).toEqual([["a", "b"], ["x, y", 'say "hi"']]);
  });
  it("keeps values as typed and leaves currency to the backend default", () => {
    const { transactions, problems } = parseStatement(
      "bank_line_id,value_date,debit_inr,reference,description,currency\nL1,2027-01-02,100.50,CBIQ-1,REMITTANCE,\n");
    expect(problems).toEqual([]);
    expect(transactions).toEqual([{ bank_line_id: "L1", value_date: "2027-01-02", debit_inr: "100.50", reference: "CBIQ-1", description: "REMITTANCE" }]);
  });
  it("reports a missing header and ignored columns", () => {
    expect(parseStatement("x,y\n1,2").problems).toEqual(
      ["The header must include bank_line_id.", "Ignored columns: x, y."]);
    expect(parseStatement("").problems).toEqual(["The file is empty."]);
  });
});
