import type { FitMode } from "./fit";
import type { PlayerCallbacks, StreamPlayer } from "./player";

// Codecs offered to go2rtc; it answers with the subset the camera stream actually uses.
const VIDEO_CODECS = ["avc1.640029", "avc1.64002A", "avc1.640033", "hvc1.1.6.L153.B0"];
const AUDIO_CODECS = ["mp4a.40.2", "mp4a.40.5", "flac", "opus"];
const STATS_INTERVAL_MS = 2_000;
const STATS_REPORTS = 10;
// After the first reports, one a minute: shows in a log whether a long stream stays small.
const SLOW_STATS_EVERY = 30;

// Live edge control: jump forward when we fall behind, drop played data to bound memory.
const MAX_LAG_SECONDS = 1;
const LIVE_EDGE_OFFSET = 0.2;
const KEEP_BACK_SECONDS = 5;
const TRIM_AFTER_SECONDS = 15;
// Tizen 2.x freezes after a jump into the middle of a group of pictures, so it
// jumps to the start of the newest fragment, and only when well behind.
const OLD_MAX_LAG_SECONDS = 4;
// A full buffer: how much played video still stays while making room.
const FULL_KEEP_BACK_SECONDS = 1;
// Tizen 2.x can leave its clock standing while data keeps arriving. This far
// behind the newest video for two checks in a row, the stream is opened again.
const STALL_CHECK_MS = 5_000;
const STALL_LAG_SECONDS = 15;

export function supportedCodecs(
  isTypeSupported: (type: string) => boolean,
  withAudio = true,
): string[] {
  const candidates = withAudio ? [...VIDEO_CODECS, ...AUDIO_CODECS] : VIDEO_CODECS;
  return candidates.filter((codec) => isTypeSupported(`video/mp4; codecs="${codec}"`));
}

/**
 * Tizen 3.0 (Chromium 47) fails to decode an MP4 fragment that starts between key
 * frames: one picture, then MEDIA_ERR_DECODE. Tizen 4.0 (Chromium 56) plays them.
 * The web app runtime's user agent has no Chrome token there, only the Tizen one.
 */
export function needsKeyFrameFragments(userAgent: string): boolean {
  const tizen = /Tizen (\d+)\./.exec(userAgent);
  if (tizen !== null) return Number(tizen[1]) < 4;
  const chrome = /Chrome\/(\d+)/.exec(userAgent);
  return chrome !== null && Number(chrome[1]) < 56;
}

/** Tizen 2.x (2015 and 2016 TVs). */
function isTizen2(userAgent: string): boolean {
  return /Tizen 2\./.test(userAgent);
}

function describeRanges(ranges: TimeRanges): string {
  const parts: string[] = [];
  for (let i = 0; i < ranges.length; i++) {
    parts.push(`${ranges.start(i).toFixed(1)}-${ranges.end(i).toFixed(1)}`);
  }
  return parts.join(",") || "none";
}

/**
 * Plays a go2rtc stream over its WebSocket MSE protocol (fMP4 remux of the camera's own
 * H.264/H.265, no transcoding): ws://<go2rtc>:1984/api/ws?src=<stream>.
 */
export class MsePlayer implements StreamPlayer {
  private socket: WebSocket | undefined;
  private source: MediaSource | undefined;
  private buffer: SourceBuffer | undefined;
  private queue: ArrayBuffer[] = [];
  private mime = "";
  private bytes = 0;
  private statsTimer: ReturnType<typeof setInterval> | undefined;
  private onPlaying: (() => void) | undefined;
  private stallTimer: ReturnType<typeof setInterval> | undefined;
  // Set while a stream with sound has not shown yet: opens it again without.
  private withoutSound: (() => void) | undefined;
  private readonly oldTizen = isTizen2(navigator.userAgent);
  // Where the newest appended fragment starts (it begins on a key frame).
  private fragmentStart = 0;

  constructor(
    private readonly video: HTMLVideoElement,
    private readonly callbacks: PlayerCallbacks,
  ) {
    video.addEventListener("error", () => {
      const error = video.error;
      if (this.socket && error) {
        this.fail(`video error ${error.code} ${error.message}`);
      }
    });
  }

  play(url: string, lowLatency = false, withAudio = false): void {
    this.stop();
    const started = Date.now();
    this.video.style.display = "block";
    this.video.muted = !withAudio;
    this.startStats();
    if (this.oldTizen) this.watchForStall(() => this.play(url, lowLatency, withAudio));
    this.withoutSound = withAudio ? () => this.play(url, lowLatency, false) : undefined;

    let shown = false;
    const onPlaying = (): void => {
      this.video.removeEventListener("playing", onPlaying);
      this.withoutSound = undefined;
      shown = true;
      this.callbacks.onFirstFrame(Date.now() - started, {
        codec: this.mime,
        width: this.video.videoWidth,
        height: this.video.videoHeight,
      });
    };
    this.onPlaying = onPlaying;
    this.video.addEventListener("playing", onPlaying);

    const socket = new WebSocket(url);
    socket.binaryType = "arraybuffer";
    this.socket = socket;
    socket.onopen = () => {
      const codecs = supportedCodecs((type) => MediaSource.isTypeSupported(type), withAudio);
      this.callbacks.onStatus(`ws open, offering ${codecs.join(",")}`);
      const request: { type: string; value: string; keyframes?: boolean } = {
        type: "mse",
        value: codecs.join(","),
      };
      if (needsKeyFrameFragments(navigator.userAgent)) request.keyframes = true;
      socket.send(JSON.stringify(request));
    };
    socket.onmessage = (event: MessageEvent<string | ArrayBuffer>) => {
      if (typeof event.data !== "string") {
        this.bytes += event.data.byteLength;
        this.queue.push(event.data);
        this.flush();
        return;
      }
      const message = JSON.parse(event.data) as { type: string; value: string };
      if (message.type === "mse") {
        this.openSource(message.value);
      } else if (message.type === "error") {
        this.callbacks.onError(message.value);
      }
    };
    socket.onerror = () => this.callbacks.onError("websocket error");
    socket.onclose = (event: CloseEvent) => {
      const seconds = ((Date.now() - started) / 1000).toFixed(1);
      const reason = `ws closed by the stream, code ${event?.code ?? "?"}, after ${seconds} s`;
      this.callbacks.onStatus(reason);
      // stop() clears onclose, so this is the camera or relay ending under us.
      if (shown && this.socket === socket) this.callbacks.onEnded?.(reason);
    };
  }

  stop(): void {
    clearInterval(this.statsTimer);
    this.statsTimer = undefined;
    clearInterval(this.stallTimer);
    this.stallTimer = undefined;
    this.bytes = 0;
    this.withoutSound = undefined;
    if (this.onPlaying) this.video.removeEventListener("playing", this.onPlaying);
    if (this.socket) {
      this.socket.onmessage = null;
      this.socket.onclose = null;
      this.socket.close();
      this.socket = undefined;
    }
    if (this.source?.readyState === "open") {
      try {
        this.source.endOfStream();
      } catch {
        // Already ending.
      }
    }
    this.source = undefined;
    this.buffer = undefined;
    this.queue = [];
    this.video.removeAttribute("src");
    this.video.load();
    this.video.style.display = "none";
  }

  setFit(mode: FitMode): void {
    this.video.style.objectFit = mode;
  }

  private watchForStall(reopen: () => void): void {
    let late = 0;
    this.stallTimer = setInterval(() => {
      const ranges = this.video.buffered;
      const lag = ranges.length > 0 ? ranges.end(ranges.length - 1) - this.video.currentTime : 0;
      late = lag > STALL_LAG_SECONDS ? late + 1 : 0;
      if (late < 2) return;
      this.callbacks.onStatus(`stalled ${lag.toFixed(0)} s behind, opening the stream again`);
      reopen();
    }, STALL_CHECK_MS);
  }

  /** Spike diagnostics: is data arriving, is it buffered, is the clock moving? */
  private startStats(): void {
    let ticks = 0;
    this.statsTimer = setInterval(() => {
      if (++ticks > STATS_REPORTS && ticks % SLOW_STATS_EVERY !== 0) return;
      const v = this.video;
      // Frames the TV decoded and showed (0 with a black screen means it decodes none).
      const quality = (
        v as { getVideoPlaybackQuality?: () => VideoPlaybackQuality }
      ).getVideoPlaybackQuality?.();
      this.callbacks.onStatus(
        `${ticks > STATS_REPORTS ? "still playing: " : ""}rx ${(this.bytes / 1024).toFixed(0)} KB, queue ${this.queue.length}, ` +
          `buffered ${describeRanges(v.buffered)}, t=${v.currentTime.toFixed(1)}, ` +
          `ready=${v.readyState}, paused=${v.paused}, ` +
          `size ${v.videoWidth}x${v.videoHeight}, ` +
          `frames ${quality?.totalVideoFrames ?? "?"} ` +
          `dropped ${quality?.droppedVideoFrames ?? "?"}, ${this.mime}`,
      );
    }, STATS_INTERVAL_MS);
  }

  private openSource(mime: string): void {
    this.mime = mime;
    this.callbacks.onStatus(`mse ${mime}`);
    const source = new MediaSource();
    this.source = source;
    this.video.src = URL.createObjectURL(source);
    source.addEventListener("sourceopen", () => {
      URL.revokeObjectURL(this.video.src);
      let buffer: SourceBuffer;
      try {
        buffer = source.addSourceBuffer(mime);
      } catch (error) {
        this.fail(`addSourceBuffer(${mime}): ${String(error)}`);
        return;
      }
      buffer.mode = "segments";
      buffer.addEventListener("updateend", () => this.onUpdateEnd());
      buffer.addEventListener("error", () => {
        if (this.buffer === buffer) this.fail("sourcebuffer error");
      });
      this.buffer = buffer;
      this.flush();
      const failed = (error: unknown): void => this.callbacks.onError(`play(): ${String(error)}`);
      // play() returns nothing, not a Promise, on Tizen 2.x.
      const play = (): Promise<void> | undefined => this.video.play() as Promise<void> | undefined;
      play()?.catch((error: unknown) => {
        failed(error);
        if (!this.video.muted) {
          // A TV that refuses to start with sound still shows the picture.
          this.video.muted = true;
          play()?.catch(failed);
        }
      });
    });
  }

  /** A TV that cannot play the sound must still show the picture. */
  private fail(message: string): void {
    this.callbacks.onError(message);
    const retry = this.withoutSound;
    if (retry) {
      this.callbacks.onStatus("opening again without sound");
      retry();
    }
  }

  private flush(): void {
    const buffer = this.buffer;
    if (!buffer || buffer.updating || this.queue.length === 0) {
      return;
    }
    const next = this.queue.shift();
    if (next) {
      try {
        if (this.oldTizen) {
          const ranges = this.video.buffered;
          if (ranges.length > 0) this.fragmentStart = ranges.end(ranges.length - 1);
        }
        buffer.appendBuffer(next);
      } catch (error) {
        if ((error as { name?: string }).name === "QuotaExceededError") {
          this.queue.unshift(next);
          this.makeRoom(buffer);
        } else {
          this.fail(`appendBuffer: ${String(error)}`);
        }
      }
    }
  }

  /** Drop what has played; the `updateend` that follows appends the waiting data. */
  private makeRoom(buffer: SourceBuffer): void {
    const ranges = this.video.buffered;
    const until = this.video.currentTime - FULL_KEEP_BACK_SECONDS;
    if (ranges.length > 0 && until > ranges.start(0)) {
      this.callbacks.onStatus("buffer full, dropping played video");
      buffer.remove(ranges.start(0), until);
      return;
    }
    // Nothing to drop: end the stream instead of leaving a frozen picture.
    const reason = "the video buffer is full";
    this.buffer = undefined;
    this.queue = [];
    if (this.socket) {
      this.socket.onmessage = null;
      this.socket.onclose = null;
    }
    this.callbacks.onError(reason);
    this.callbacks.onEnded?.(reason);
  }

  private onUpdateEnd(): void {
    const buffer = this.buffer;
    const ranges = this.video.buffered;
    if (buffer && ranges.length > 0) {
      const start = ranges.start(0);
      const end = ranges.end(ranges.length - 1);
      const maxLag = this.oldTizen ? OLD_MAX_LAG_SECONDS : MAX_LAG_SECONDS;
      if (end - this.video.currentTime > maxLag) {
        this.video.currentTime = this.oldTizen ? this.fragmentStart : end - LIVE_EDGE_OFFSET;
      }
      // Also with data waiting: a stream of many small pieces (the grid) may never
      // leave the queue empty, and the buffer would fill until it takes no more.
      if (this.video.currentTime - start > TRIM_AFTER_SECONDS) {
        buffer.remove(start, this.video.currentTime - KEEP_BACK_SECONDS);
        return;
      }
    }
    this.flush();
  }
}
