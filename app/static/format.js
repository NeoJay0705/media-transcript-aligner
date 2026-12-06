// Pure formatting helpers shared by the home and player views.

const pad2 = (n) => String(n).padStart(2, "0");

/** Player clock: m:ss.s, or h:mm:ss.s from one hour on. Tenths are truncated, never rounded up. */
export function formatClock(seconds) {
  const safe = Number.isFinite(seconds) && seconds > 0 ? seconds : 0;
  const tenthsTotal = Math.floor(safe * 10 + 1e-6);
  const tenths = tenthsTotal % 10;
  const total = Math.floor(tenthsTotal / 10);
  const s = total % 60;
  const m = Math.floor(total / 60) % 60;
  const h = Math.floor(total / 3600);
  return h > 0 ? `${h}:${pad2(m)}:${pad2(s)}.${tenths}` : `${m}:${pad2(s)}.${tenths}`;
}

/** Home page length column: h:mm:ss, or "-" when unknown. */
export function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds === null || seconds <= 0) return "-";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor(total / 60) % 60;
  const s = total % 60;
  return `${h}:${pad2(m)}:${pad2(s)}`;
}

/** Size in MiB ("-" for zero). "<0.1 MB" below 0.1; one decimal below 10 MB, whole numbers above. */
export function formatSize(bytes) {
  if (!bytes) return "-";
  const mb = bytes / (1024 * 1024);
  if (mb < 0.1) return "<0.1 MB";
  return `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB`;
}

/** Epoch seconds -> MM/DD HH:mm in local time, "-" when null. */
export function formatOpened(epochSeconds) {
  if (epochSeconds === null || epochSeconds === undefined) return "-";
  const d = new Date(epochSeconds * 1000);
  return `${pad2(d.getMonth() + 1)}/${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

const STAGE_LABELS = { downloading: "下載", transcribing: "辨識", segmenting: "斷句" };

export function statusText(video) {
  switch (video.status) {
    case "queued":
      return "排隊中";
    case "ready":
      return "完成";
    case "failed":
      return `失敗：${video.error ?? "未知錯誤"}`;
    default:
      return `處理中：${STAGE_LABELS[video.status] ?? video.status} ${Math.round(video.progress ?? 0)}%`;
  }
}

export function isActive(video) {
  return video.status !== "ready" && video.status !== "failed";
}
