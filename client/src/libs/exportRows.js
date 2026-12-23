/** The admin's list of export files (StoragePanel): sorting and choosing. */

/** A training or an evaluation is queued or running on it: it cannot be deleted. */
export function inUse(row) {
  return (row.queued || 0) + (row.running || 0) > 0;
}

const VALUE = {
  dataset: row => (row.dataset || "").toLowerCase(),
  kind: row => row.kind || "",
  bytes: row => (row.bytes == null ? -1 : row.bytes),
  created: row => row.created_at || "",
  use: row => (row.running ? 2 : row.queued ? 1 : 0)
};

/** A sorted copy; equal values keep the newest export first. */
export function sortRows(rows, key, descending) {
  const value = VALUE[key] || VALUE.created;
  return rows.slice().sort((a, b) => {
    const x = value(a);
    const y = value(b);
    const order = x < y ? -1 : x > y ? 1 : 0;
    return (descending ? -order : order) || b.id - a.id;
  });
}

/** The chosen rows that can be deleted, and what deleting them frees. */
export function chosen(rows, ids) {
  const picked = rows.filter(row => ids.includes(row.id) && !inUse(row));
  return { ids: picked.map(row => row.id), count: picked.length, bytes: picked.reduce((sum, row) => sum + (row.bytes || 0), 0) };
}
