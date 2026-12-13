import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { ThemeProvider, useTheme } from "./ThemeProvider";

function Probe() {
  const { theme, preference, setPreference, toggle } = useTheme();
  return (
    <div>
      <span data-testid="state">{preference}:{theme}</span>
      <button onClick={toggle}>toggle</button>
      <button onClick={() => setPreference("system")}>system</button>
    </div>
  );
}

describe("theme", () => {
  beforeEach(() => {
    localStorage.clear();
    delete document.documentElement.dataset.theme;
  });

  it("toggles light/dark, persists the choice and sets data-theme", () => {
    render(<ThemeProvider><Probe /></ThemeProvider>);
    expect(screen.getByTestId("state").textContent).toBe("system:light");
    fireEvent.click(screen.getByText("toggle"));
    expect(screen.getByTestId("state").textContent).toBe("dark:dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(localStorage.getItem("tp_theme")).toBe("dark");
    fireEvent.click(screen.getByText("toggle"));
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("restores a saved preference on load", () => {
    localStorage.setItem("tp_theme", "dark");
    render(<ThemeProvider><Probe /></ThemeProvider>);
    expect(document.documentElement.dataset.theme).toBe("dark");
  });

  it("ignores corrupt stored values", () => {
    localStorage.setItem("tp_theme", "neon");
    render(<ThemeProvider><Probe /></ThemeProvider>);
    expect(screen.getByTestId("state").textContent).toBe("system:light");
  });
});
