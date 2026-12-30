import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import App from "../App";
import type { TCoaRseSettings } from "../types";

function openSetup(
  settings: Partial<TCoaRseSettings>,
  selectedRemote = "Local",
) {
  const save = vi.fn();
  vi.stubGlobal("horusVariable", {
    getVariable: () => ({
      value: { af3_dir: "/data", ...settings },
      block: { selectedRemote },
    }),
    setVariable: save,
  });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ json: async () => ({}) }));
  render(<App />);
  return () => save.mock.lastCall?.[0] as TCoaRseSettings;
}

afterEach(() => vi.unstubAllGlobals());

it("locks the threshold if a newly selected predictor would use a shipped contact model", () => {
  const saved = openSetup({
    models: "str,seq",
    energy_threshold: 5,
    str_model: "/custom.json",
    potential: "/pot_5",
  });
  const threshold = screen.getByLabelText("Contact threshold");
  expect(threshold).toBeEnabled();
  fireEvent.click(screen.getByLabelText("Bimodal"));
  expect(threshold).toBeDisabled();
  expect(saved().energy_threshold).toBe(7);
  fireEvent.change(screen.getByLabelText("Bimodal classifier"), {
    target: { value: "/bi.json" },
  });
  expect(threshold).toBeEnabled();
});

it("keeps an empty selection explicit and disables saving", () => {
  const saved = openSetup({ models: "seq" });
  fireEvent.click(screen.getByLabelText("Sequence"));
  expect(saved().models).toBe("");
  expect(
    screen.getByRole("button", { name: /save configuration/i }),
  ).toBeDisabled();
});

it("migrates a legacy model once and respects an explicit clear", () => {
  const saved = openSetup({ model: "/old.json" });
  const model = screen.getByLabelText("Structure classifier");
  expect(model).toHaveValue("/old.json");
  fireEvent.change(model, { target: { value: "" } });
  expect(saved().str_model).toBe("");
  expect(saved().model).toBe("");
});

it("requires a remote AF3 path while allowing classifier uploads", () => {
  openSetup({}, "acc");
  expect(screen.getByRole("button", { name: /browse/i })).toBeDisabled();
  expect(screen.getByRole("button", { name: /^upload$/i })).toBeDisabled();
  expect(screen.getByLabelText(/AF3 outputs folder/i)).toBeEnabled();
  expect(screen.getByLabelText("Structure classifier")).toBeEnabled();
});
