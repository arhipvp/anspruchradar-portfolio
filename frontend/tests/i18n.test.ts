import { describe, expect, it } from "vitest";
import { getMessages, isLocale, localeFromPath } from "../src/lib/i18n";

describe("locale boundaries", () => {
  it("only accepts the two supported languages", () => {
    expect(isLocale("de")).toBe(true);
    expect(isLocale("en")).toBe(true);
    for (const value of ["DE", "en-US", "fr", "", "../en"]) expect(isLocale(value)).toBe(false);
  });
  it("derives language from a complete path segment", () => {
    expect(localeFromPath("/en/missing/")).toBe("en");
    expect(localeFromPath("/english/")).toBe("de");
    expect(localeFromPath("/")).toBe("de");
  });
  it("keeps translated states and ordered content equivalent", () => {
    const de = getMessages("de"); const en = getMessages("en");
    expect(Object.keys(en).sort()).toEqual(Object.keys(de).sort());
    expect(en.steps).toHaveLength(de.steps.length);
    expect(en.principles).toHaveLength(de.principles.length);
    for (const text of Object.values(en)) if (typeof text === "string") expect(text.trim()).not.toBe("");
    expect(en.headline).not.toEqual(de.headline);
  });
});
