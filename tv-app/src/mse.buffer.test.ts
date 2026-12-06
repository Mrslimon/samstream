import { afterEach, describe, expect, it, vi } from "vitest";
import { MsePlayer } from "./mse";

class Socket {
  static opened: Socket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onerror: unknown = null;
  onclose: unknown = null;
  binaryType = "";
  constructor() {
    Socket.opened.push(this);
  }
  send(): void {}
  close(): void {}
}

class Buffer extends EventTarget {
  updating = false;
  mode = "";
  full = false;
  start = 0;
  appended: ArrayBuffer[] = [];
  removed: [number, number][] = [];
  appendBuffer(data: ArrayBuffer): void {
    if (this.full) throw new DOMException("The SourceBuffer is full", "QuotaExceededError");
    this.appended.push(data);
    this.updating = true;
  }
  remove(from: number, to: number): void {
    this.removed.push([from, to]);
    this.start = to;
    this.full = false;
    this.updating = true;
  }
  done(): void {
    this.updating = false;
    this.dispatchEvent(new Event("updateend"));
  }
}

function playing(now: number) {
  const buffer = new Buffer();
  Socket.opened = [];
  vi.stubGlobal("WebSocket", Socket);
  vi.stubGlobal(
    "MediaSource",
    class extends EventTarget {
      readyState = "closed";
      addSourceBuffer(): Buffer {
        return buffer;
      }
    },
  );
  let source: EventTarget | undefined;
  vi.spyOn(URL, "createObjectURL").mockImplementation((object) => {
    source = object as unknown as EventTarget;
    return "blob:test";
  });
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  const video = document.createElement("video");
  const clock = { now };
  Object.defineProperty(video, "currentTime", {
    get: () => clock.now,
    set: (value: number) => (clock.now = value),
  });
  Object.defineProperty(video, "buffered", {
    get: () => ({ length: 1, start: () => buffer.start, end: () => clock.now + 0.5 }),
  });
  video.play = () => Promise.resolve();
  video.load = () => {};
  const callbacks = {
    onStatus: vi.fn(),
    onFirstFrame: vi.fn(),
    onError: vi.fn(),
    onEnded: vi.fn(),
  };
  const mse = new MsePlayer(video, callbacks);
  mse.play("ws://ha/stream");
  const send = (data: unknown) => Socket.opened[0].onmessage?.({ data });
  send(JSON.stringify({ type: "mse", value: 'video/mp4; codecs="avc1.640029"' }));
  source?.dispatchEvent(new Event("sourceopen"));
  return { buffer, callbacks, mse, send, video };
}

const chunk = (id: number) => new Uint8Array([id]).buffer;
const ids = (buffer: Buffer) => buffer.appended.map((data) => new Uint8Array(data)[0]);

describe("a long stream", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("drops played video even when more data is always waiting", () => {
    const { buffer, send, mse } = playing(40);
    send(chunk(1));
    send(chunk(2));
    buffer.done();
    expect(buffer.removed).toEqual([[0, 35]]);
    buffer.done();
    expect(ids(buffer)).toEqual([1, 2]);
    mse.stop();
  });

  it("keeps reporting once a minute after the first reports", () => {
    vi.useFakeTimers();
    const { callbacks, mse } = playing(0);
    vi.advanceTimersByTime(120_000);
    const lines = callbacks.onStatus.mock.calls.map(([line]) => String(line));
    expect(lines.filter((line) => line.startsWith("rx "))).toHaveLength(10);
    expect(lines.filter((line) => line.startsWith("still playing: rx "))).toHaveLength(2);
    mse.stop();
    vi.useRealTimers();
  });

  it("makes room and appends the same data again when the buffer is full", () => {
    const { buffer, callbacks, send, mse } = playing(10);
    buffer.full = true;
    send(chunk(1));
    expect(buffer.removed).toEqual([[0, 9]]);
    send(chunk(2));
    buffer.done();
    buffer.done();
    expect(ids(buffer)).toEqual([1, 2]);
    expect(callbacks.onEnded).not.toHaveBeenCalled();
    mse.stop();
  });

  it("ends the stream, once, when there is nothing left to drop", () => {
    const { buffer, callbacks, send, video, mse } = playing(0.5);
    video.dispatchEvent(new Event("playing"));
    buffer.full = true;
    send(chunk(1));
    send(chunk(2));
    expect(callbacks.onEnded).toHaveBeenCalledTimes(1);
    expect(callbacks.onError).toHaveBeenCalledTimes(1);
    mse.stop();
  });
});
