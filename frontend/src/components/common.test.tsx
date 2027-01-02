import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ApiError, errorFromBody } from "../api/errors";
import { ErrorPanel, Pager, Show } from "./common";

describe("ErrorPanel", () => {
  it("shows status, code and the server message for the {error} format", () => {
    render(<ErrorPanel error={errorFromBody(409, { error: { code: "QUOTE_ALREADY_USED", message: "Quote already used" } })} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Conflict with the current state.");
    expect(screen.getByText("HTTP 409")).toBeInTheDocument();
    expect(screen.getByText("QUOTE_ALREADY_USED")).toBeInTheDocument();
    expect(screen.getByText("Quote already used")).toBeInTheDocument();
  });
  it("shows Backend B's {detail} format as is", () => {
    render(<ErrorPanel error={errorFromBody(401, { detail: "A valid X-Internal-Key header is required." })} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Not authorised");
    expect(screen.getByText("A valid X-Internal-Key header is required.")).toBeInTheDocument();
  });
  it("lists validation fields", () => {
    render(<ErrorPanel error={errorFromBody(422, { detail: [{ loc: ["body", "amount"], msg: "bad number" }] })} />);
    expect(screen.getByText("amount")).toBeInTheDocument();
  });
  it("explains a timeout", () => {
    render(<ErrorPanel error={new ApiError({ kind: "timeout", message: "No reply." })} />);
    expect(screen.getByRole("alert")).toHaveTextContent("The request timed out.");
  });
});

describe("Show", () => {
  it("renders loading, empty and data states", () => {
    const { rerender } = render(<Show result={{ state: "loading" }} what="payments">{() => "data"}</Show>);
    expect(screen.getByRole("status")).toHaveTextContent("Loading payments");
    rerender(<Show result={{ state: "done", data: [] as number[] }} what="payments" isEmpty={(d) => d.length === 0}>{() => "data"}</Show>);
    expect(screen.getByTestId("empty")).toHaveTextContent("No payments found.");
    rerender(<Show result={{ state: "done", data: [1] }} what="payments" isEmpty={(d) => d.length === 0}>{(d) => `rows ${d.length}`}</Show>);
    expect(screen.getByText("rows 1")).toBeInTheDocument();
  });
});

describe("Pager", () => {
  it("shows the range from the server total", () => {
    render(<Pager total={23} limit={10} offset={10} onChange={() => undefined} />);
    expect(screen.getByTestId("pager")).toHaveTextContent("11–20 of 23");
  });
});
