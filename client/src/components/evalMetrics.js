const GROUPS = { B: "Box", M: "Mask", P: "Pose" };
const METRICS = { precision: "Precision", recall: "Recall", mAP50: "mAP50", "mAP50-95": "mAP50-95" };

/** Ultralytics' results of an evaluation, with what each was while training. */
export function metricRows(e) {
  const train = (e.train_best && e.train_best.metrics) || {};
  const out = [];
  for (const [key, value] of Object.entries(e.metrics || {})) {
    if (value == null) continue;
    let label = null;
    const match = key.match(/^metrics\/(.+)\(([BMP])\)$/);
    if (match && METRICS[match[1]]) label = `${METRICS[match[1]]} · ${GROUPS[match[2]]}`;
    else if (key === "metrics/accuracy_top1") label = "Top-1";
    else if (key === "metrics/accuracy_top5") label = "Top-5";
    if (label) out.push({ key, label, value, train: train[key] });
  }
  return out;
}
