import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CameraAction, type PressResult } from "./action";
import { strings } from "./i18n";
import { parsePayload, type CameraButton } from "./launch";
import { pressButton } from "./settings";

const ENTER = 13;
const RIGHT = 39;
const BACK = 10009;
const URL = "ws://ha:8123/api/samstream/tv/s/stream/x";

const button = (over: Partial<CameraButton> = {}): CameraButton => ({
  label: "Unlock door",
  confirm: "Unlock the front door?",
  pin: false,
  token: "key",
  seconds: 60,
  ...over,
});

function make(result: PressResult = "ok") {
  const root = document.createElement("div");
  const press = vi.fn(async () => result);
  const toast = vi.fn();
  const action = new CameraAction(root, strings("en"), { press, toast });
  const key = (code: number, repeat = false) => action.onKey(code, repeat);
  return { root, press, toast, action, key };
}

const digit = (n: number) => 48 + n;

describe("camera button", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("takes no key without a button", () => {
    expect(make().key(ENTER)).toBe(false);
  });

  it("needs a second, deliberate choice: OK alone never confirms", async () => {
    const { action, key, press } = make();
    action.set(button(), URL);
    vi.advanceTimersByTime(1_000);
    key(ENTER);
    key(ENTER); // Cancel is focused
    expect(press).not.toHaveBeenCalled();
    key(ENTER);
    key(RIGHT);
    key(ENTER);
    await vi.runAllTimersAsync();
    expect(press).toHaveBeenCalledExactlyOnceWith("key", "");
  });

  it("ignores an OK that was already on its way, and a held-down OK", () => {
    const { action, key, root } = make();
    action.set(button(), URL);
    expect(key(ENTER)).toBe(true);
    expect(root.querySelector(".action-dialog")).toBeNull();
    vi.advanceTimersByTime(1_000);
    key(ENTER, true);
    expect(root.querySelector(".action-dialog")).toBeNull();
  });

  it("asks for the PIN and keeps asking when it is wrong", async () => {
    const { action, key, press, root } = make("wrong_pin");
    action.set(button({ pin: true }), URL);
    vi.advanceTimersByTime(1_000);
    key(ENTER);
    for (const n of [1, 2, 3, 4]) key(digit(n));
    expect(root.querySelector(".action-pin")?.textContent).toBe("••••");
    // The pad starts on 1; two up from the last row reaches ✓ by wrapping.
    key(38);
    key(RIGHT);
    key(RIGHT);
    key(ENTER);
    await Promise.resolve();
    await Promise.resolve();
    expect(press).toHaveBeenCalledWith("key", "1234");
    expect(root.querySelector(".action-note")?.textContent).toBe("Wrong PIN");
    expect(root.querySelector(".action-pin")?.textContent).not.toContain("•");
  });

  it("closes the question on Back and leaves the camera", () => {
    const { action, key, root } = make();
    action.set(button(), URL);
    vi.advanceTimersByTime(1_000);
    key(ENTER);
    expect(key(BACK)).toBe(true);
    expect(root.querySelector(".action-button")).not.toBeNull();
    expect(key(BACK)).toBe(false);
  });

  it("goes with its camera and with its time", () => {
    const { action, root } = make();
    action.set(button(), URL);
    action.keepFor(URL);
    expect(root.hidden).toBe(false);
    action.keepFor("ws://ha/other");
    expect(root.hidden).toBe(true);
    action.set(button({ token: "two", seconds: 5 }), URL);
    vi.advanceTimersByTime(5_000);
    expect(root.hidden).toBe(true);
  });

  it("shows automation text as text, never as markup", () => {
    const { action, root } = make();
    action.set(button({ label: "<img src=x onerror=alert(1)>" }), URL);
    expect(root.querySelector("img")).toBeNull();
  });

  it("is read from HA's command only when complete", () => {
    const stream = { url: URL, label: "Gate" };
    expect(parsePayload({ stream, button: button() })?.button).toEqual(button());
    expect(parsePayload({ stream, button: { label: "x" } })?.button).toBeUndefined();
  });

  it("posts the key to HA and reads the answer", async () => {
    const config = { ha_url: "http://ha:8123", tv_secret: "s", settings: {} };
    const post = vi.fn(async () => '{"result":"ok"}');
    await expect(pressButton(post, config, "key", "12")).resolves.toBe("ok");
    expect(post).toHaveBeenCalledWith(
      "http://ha:8123/api/samstream/tv/s/press",
      '{"token":"key","pin":"12"}',
      expect.any(Number),
    );
    await expect(pressButton(async () => "nope", config, "k", "")).resolves.toBe("failed");
  });
});
