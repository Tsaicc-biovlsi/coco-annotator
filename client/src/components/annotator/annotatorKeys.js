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

/**
 * The category Space ("new annotation") adds an object to: the selected
 * one; with none selected and a single category to choose from, that one,
 * so a dataset with one kind of object needs no click first.
 * Returns its index, or -1 when it is not clear which is meant.
 */
export function newAnnotationCategory(selectedIndex, categoryCount) {
  if (selectedIndex != null && selectedIndex >= 0 && selectedIndex < categoryCount) return selectedIndex;
  return categoryCount === 1 ? 0 : -1;
}
