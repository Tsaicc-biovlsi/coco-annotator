/**
 * Keys of the "is this image really empty?" question, asked when N (next
 * image) is pressed on an image without annotations. N again confirms, so
 * background images go by with two presses of the same key.
 * Returns "yes" | "stay" | "skip", or null for a key that does nothing.
 */
export function emptyKeyAnswer(key, canSkip) {
  key = String(key || "").toLowerCase();
  if (key === "n" || key === "enter" || key === "y") return "yes";
  if (key === "escape") return "stay";
  if (key === "s" && canSkip) return "skip";
  return null;
}
