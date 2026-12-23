/** The last database backup as the server tells it: { state: "ok" | "late" |
 *  "none" | "unknown", at, days, bytes }. */

/** Admins are warned about it on every page. */
export function backupLate(backup) {
  return !!backup && (backup.state === "late" || backup.state === "none");
}

/** The warning, in the page's language (``t``: vue-i18n's). */
export function backupText(backup, t) {
  return backup.state === "none" ? t("storage.backup.none") : t("storage.backup.late", { n: backup.days });
}
