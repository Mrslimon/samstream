/**
 * The button on the full-screen camera (`play_stream` with `button`), its confirm
 * question and PIN pad. The TV only sends back the button's one-time key (and the
 * PIN typed): Home Assistant decides what that means.
 */

import type { Strings } from "./i18n";
import type { CameraButton } from "./launch";

export type PressResult = "ok" | "wrong_pin" | "locked" | "expired" | "failed";

export interface ActionHost {
  press(token: string, pin: string): Promise<PressResult>;
  toast(text: string): void;
}

const KEY_LEFT = 37;
const KEY_UP = 38;
const KEY_RIGHT = 39;
const KEY_DOWN = 40;
const KEY_ENTER = 13;
const KEY_BACK = 10009;
const KEY_0 = 48;
const KEY_9 = 57;
// An OK pressed just as the camera takes over was meant for what was on before.
const ARM_MS = 1_000;
const PIN_MIN = 4;
const PIN_MAX = 8;
const COLUMNS = 3;
const ERASE = "⌫";
const DONE = "✓";
const PAD = ["1", "2", "3", "4", "5", "6", "7", "8", "9", ERASE, "0", DONE];

export class CameraAction {
  private offer: (CameraButton & { url: string }) | undefined;
  private open = false;
  private sending = false;
  private readyAt = 0;
  private focus = 0;
  private pin = "";
  private note = "";
  private timer: ReturnType<typeof setTimeout> | undefined;

  constructor(
    private readonly root: HTMLElement,
    private readonly text: Strings,
    private readonly host: ActionHost,
  ) {}

  /** Put HA's button over the stream at `url`, or take the old one away. */
  set(button: CameraButton | undefined, url: string): void {
    // The same command again (the app re-reading it) changes nothing.
    if (button && this.offer?.token === button.token) return;
    this.clear();
    if (!button) return;
    this.offer = { ...button, url };
    this.readyAt = Date.now() + ARM_MS;
    this.timer = setTimeout(() => this.clear(), button.seconds * 1000);
    this.render();
  }

  /** Another stream is on screen: the button belonged to the previous one. */
  keepFor(url: string): void {
    if (this.offer && this.offer.url !== url) this.clear();
  }

  clear(): void {
    clearTimeout(this.timer);
    this.offer = undefined;
    this.open = false;
    this.sending = false;
    this.pin = "";
    this.note = "";
    this.root.textContent = "";
    this.root.hidden = true;
  }

  /** Close the question, keep the button. */
  cancel(): void {
    if (!this.open) return;
    this.open = false;
    this.pin = "";
    this.note = "";
    this.render();
  }

  /** Handle a remote key; false when it is not the button's to take. */
  onKey(key: number, repeat: boolean): boolean {
    if (!this.offer) return false;
    if (!this.open) {
      if (key !== KEY_ENTER) return false;
      if (!repeat && Date.now() >= this.readyAt) {
        this.open = true;
        this.focus = 0; // Cancel, or the first digit: never Confirm.
        this.render();
      }
      return true;
    }
    if (key === KEY_BACK) this.cancel();
    else if (this.sending) return true;
    else if (this.offer.pin) this.onPadKey(key, repeat);
    else if (key === KEY_LEFT || key === KEY_RIGHT) {
      this.focus = 1 - this.focus;
      this.render();
    } else if (key === KEY_ENTER && !repeat) {
      if (this.focus === 0) this.cancel();
      else void this.send();
    }
    return true;
  }

  private onPadKey(key: number, repeat: boolean): void {
    if (key >= KEY_0 && key <= KEY_9) this.type(String(key - KEY_0));
    else if (key === KEY_LEFT) this.move(-1);
    else if (key === KEY_RIGHT) this.move(1);
    else if (key === KEY_UP) this.move(-COLUMNS);
    else if (key === KEY_DOWN) this.move(COLUMNS);
    else if (key === KEY_ENTER && !repeat) this.type(PAD[this.focus]);
  }

  private move(by: number): void {
    this.focus = (this.focus + by + PAD.length) % PAD.length;
    this.render();
  }

  private type(entry: string): void {
    this.note = "";
    if (entry === DONE) {
      if (this.pin.length >= PIN_MIN) void this.send();
      return;
    }
    if (entry === ERASE) this.pin = this.pin.slice(0, -1);
    else if (this.pin.length < PIN_MAX) this.pin += entry;
    this.render();
  }

  private async send(): Promise<void> {
    const offer = this.offer;
    if (!offer) return;
    this.sending = true;
    this.render();
    const result = await this.host.press(offer.token, this.pin);
    // The camera changed while Home Assistant answered.
    if (this.offer !== offer) return;
    this.sending = false;
    this.pin = "";
    if (result === "wrong_pin") {
      this.note = this.text.actionWrongPin;
      this.render();
      return;
    }
    if (result === "failed") {
      this.open = false;
      this.render();
    } else {
      this.clear();
    }
    this.host.toast(
      {
        ok: this.text.actionSent,
        locked: this.text.actionLocked,
        expired: this.text.actionExpired,
        failed: this.text.actionFailed,
      }[result],
    );
  }

  // Built with textContent only: the label and question come from automations.
  private render(): void {
    const offer = this.offer;
    if (!offer) return;
    this.root.textContent = "";
    this.root.hidden = false;
    const add = (parent: HTMLElement, className: string, text = ""): HTMLElement => {
      const element = document.createElement("div");
      element.className = className;
      element.textContent = text;
      parent.appendChild(element);
      return element;
    };
    if (!this.open) {
      const button = add(this.root, "action-button");
      add(button, "action-ok", "OK");
      add(button, "action-label", offer.label).dir = "auto";
      return;
    }
    const dialog = add(this.root, "action-dialog");
    add(dialog, "action-question", offer.confirm || this.text.actionSure).dir = "auto";
    if (!offer.pin) {
      const row = add(dialog, "action-choices");
      [this.text.actionCancel, offer.label].forEach((name, index) => {
        add(row, index === this.focus ? "action-choice focused" : "action-choice", name);
      });
      return;
    }
    add(dialog, "action-pin", this.pin ? "•".repeat(this.pin.length) : this.text.actionPin);
    const pad = add(dialog, "action-pad");
    pad.dir = "ltr";
    PAD.forEach((name, index) => {
      add(pad, index === this.focus ? "action-key focused" : "action-key", name);
    });
    add(dialog, "action-note", this.sending ? "…" : this.note);
  }
}
