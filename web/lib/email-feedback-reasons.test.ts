import { describe, expect, it } from "vitest";

import {
  FEEDBACK_KINDS,
  chosenReason,
  feedbackComment,
  feedbackCopy,
  feedbackDone,
  feedbackEmailId,
  feedbackReason,
  offeredReasons,
} from "./email-feedback-reasons";

describe("email feedback links", () => {
  it("takes only the known reasons", () => {
    expect(feedbackReason("bought")).toBe("bought");
    expect(feedbackReason("spam")).toBeNull();
    expect(feedbackReason("toString")).toBeNull();
    expect(feedbackReason(["bought"])).toBeNull();
  });

  it("takes only numeric ids", () => {
    expect(feedbackEmailId("41")).toBe(41);
    expect(feedbackEmailId("41x")).toBeNull();
    expect(feedbackEmailId(undefined)).toBeNull();
  });

  it("trims the comment, caps it and drops an empty one", () => {
    expect(feedbackComment("  solo miraba ")).toBe("solo miraba");
    expect(feedbackComment("   ")).toBeNull();
    expect(feedbackComment("x".repeat(3000))).toHaveLength(2000);
  });

  it("offers wrong_search only after an assisted request", () => {
    expect(offeredReasons("search_abandoned", undefined)).toContain("wrong_search");
    expect(offeredReasons("search_feedback", "search_abandoned")).toContain("wrong_search");
    expect(offeredReasons("search_feedback", "search_not_started")).not.toContain("wrong_search");
    expect(offeredReasons("search_not_started", undefined)).toEqual(
      ["browsing", "missing_model", "unclear", "bought", "other"]);
  });

  it("asks «¿Ya compraste?» for the reactivation email, with «Ya compré» marked", () => {
    expect(FEEDBACK_KINDS).toContain("winback_found");
    expect(feedbackCopy("winback_found")).toEqual({
      title: "¿Ya compraste?",
      description: "Contanos cómo te fue. Si querés, sumá unas palabras.",
    });
    expect(feedbackCopy("search_feedback").title).toBe("¿Qué te frenó?");
    expect(chosenReason("winback_found", undefined)).toBe("bought");
    expect(chosenReason("winback_found", "other")).toBe("other");
    expect(chosenReason("search_feedback", undefined)).toBeNull();
    expect(offeredReasons("winback_found", undefined)).toContain("bought");
    expect(offeredReasons("winback_found", undefined)).not.toContain("wrong_search");
  });

  it("thanks the reactivation email without inviting to start a search", () => {
    expect(feedbackDone("winback_found")).toBe("compro");
    expect(feedbackDone("search_not_started")).toBe("1");
  });
});
