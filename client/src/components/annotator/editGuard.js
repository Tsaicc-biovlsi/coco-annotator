import { reactive } from "vue";

/**
 * Whether the annotator may change annotations right now. The annotator
 * page sets it (it does not hold the edit lock, or is loading the image
 * again after getting it); shortcuts and tools with key handlers of their
 * own look here.
 */
export const editGuard = reactive({ blocked: false });
