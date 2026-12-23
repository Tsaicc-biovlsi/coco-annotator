/** Rules of saving from the annotator that can be checked without a page. */

/** The parts of an annotation that change apart from each other. */
export const PARTS = ["shape", "keypoints", "info"];

/**
 * Which parts of an annotation were changed on this page: ``now`` against
 * ``base``, what the server has as far as this page knows (null: nothing of
 * it, everything is new).
 */
export function changedParts(base, now) {
  return PARTS.filter(part => !base || base[part] !== now[part]);
}

/**
 * What to do about a save that this page is told of. mine: the version it
 * shows; theirs: the version the save made; own: it was this page's own
 * save; clash: it wrote something this page has changed too and not saved.
 *   "adopt"   nothing to show, only the new version number
 *   "apply"   show what it wrote (and take the version, if newer)
 *   "outdated"  something in between was missed, or both changed the same
 *   null      an older one, already shown
 */
export function savedStep({ mine, theirs, own, clash }) {
  if (mine == null || theirs == null || theirs < mine) return null;
  if (own) return "adopt";
  if (theirs === mine) return clash ? null : "apply";
  return theirs > mine + 1 || clash ? "outdated" : "apply";
}

/**
 * A save the server refused because the image was saved elsewhere since
 * this page loaded it: the version it is at now, or null for other errors.
 */
export function outdatedBy(error) {
  const response = error && error.response;
  if (!response || response.status !== 409 || !response.data || response.data.code !== "version") return null;
  return response.data.version ?? 0;
}
