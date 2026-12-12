import { describe, expect, it } from "vitest";
import { loadFit, nextFit, saveFit } from "./fit";
import { needsKeyFrameFragments, supportedCodecs } from "./mse";

describe("fit modes", () => {
  it("cycles both ways", () => {
    expect(nextFit("contain", 1)).toBe("cover");
    expect(nextFit("fill", 1)).toBe("contain");
    expect(nextFit("contain", -1)).toBe("fill");
  });

  it("persists the choice and ignores junk", () => {
    saveFit("fill");
    expect(loadFit()).toBe("fill");
    localStorage.setItem("samstream.fit", "zoom");
    expect(loadFit()).toBe("contain");
  });
});

describe("supportedCodecs", () => {
  it("offers only what the platform can decode", () => {
    const codecs = supportedCodecs((type) => type.includes("avc1") || type.includes("flac"));
    expect(codecs).toContain("avc1.640033");
    expect(codecs).toContain("flac");
    expect(codecs).not.toContain("hvc1.1.6.L153.B0");
  });
});

describe("needsKeyFrameFragments", () => {
  it("asks for key-frame fragments only on Tizen 3.0", () => {
    const tizen3 =
      "Mozilla/5.0 (SMART-TV; Linux; Tizen 3.0) AppleWebKit/537.36 (KHTML, like Gecko) " +
      "SamsungBrowser/2.0 Chrome/47.0.2526.69 TV safari/537.36";
    const tizen4 =
      "Mozilla/5.0 (SMART-TV; Linux; Tizen 4.0) AppleWebKit/537.36 (KHTML, like Gecko) " +
      "SamsungBrowser/2.1 Chrome/56.0.2924.0 TV Safari/537.36";
    const tizen3App =
      "Mozilla/5.0 (SMART-TV; LINUX; Tizen 3.0) AppleWebKit/537.36 (KHTML, like Gecko) " +
      "Version/3.0 TV Safari/537.36";
    expect(needsKeyFrameFragments(tizen3)).toBe(true);
    expect(needsKeyFrameFragments(tizen3App)).toBe(true);
    expect(needsKeyFrameFragments(tizen4)).toBe(false);
    expect(needsKeyFrameFragments("jsdom")).toBe(false);
  });
});
