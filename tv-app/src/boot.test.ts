import { describe, expect, it } from "vitest";
import page from "../index.html?raw";

describe("start of the app (#28)", () => {
  it("draws no home screen before knowing what Home Assistant wants", () => {
    expect(page).toContain('<body class="booting">');
    expect(page).toContain('<main id="home" hidden>');
  });
});
