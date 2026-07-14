import { PROJECT_STAGE_ORDER, displayLabel } from "./config.js";

export function formatCurrency(amount, currency) {
  return new Intl.NumberFormat("zh-CN", {
    style: "currency",
    currency: currency || "CNY",
    maximumFractionDigits: 0,
  }).format(amount || 0);
}

export function projectArtifactTitle(artifact) {
  if (!artifact) return "-";
  if (artifact.artifact_type === "our_procurement_contract") return "我方采购合同";
  if (artifact.artifact_type === "counterparty_redline_contract") return "对方修改后的采购合同";
  return artifact.title;
}

export function projectArtifactActionLabel(artifact) {
  if (artifact?.artifact_type === "our_procurement_contract") return "确认已上传我方合同";
  if (artifact?.artifact_type === "counterparty_redline_contract") return "确认已上传对方修改版";
  if (artifact?.artifact_type === "signed_contract") return "确认已上传签署合同";
  if (artifact?.artifact_type === "archive_summary") return "确认已补齐归档摘要";
  return "标记已提供";
}

export function artifactIsReady(status) {
  return ["provided", "approved"].includes(status || "");
}

export function legalProjectPriority(item) {
  if (!item) return 99;
  if (item.current_stage === "legal_review" && item.status === "active") return 0;
  if (item.current_stage === "legal_review") return 1;
  if (item.current_stage === "final_approval") return 2;
  if (item.current_stage === "signing") return 3;
  if (item.current_stage === "completed") return 4;
  return 9;
}

export function adminProjectPriority(item) {
  if (!item) return 99;
  if (item.current_stage === "signing" && item.status === "active") return 0;
  if (item.current_stage === "signing") return 1;
  if (item.current_stage === "final_approval") return 2;
  if (item.current_stage === "completed") return 3;
  return 9;
}

export function isSupportedLegalContractFile(file) {
  const name = (file?.name || "").toLowerCase();
  return name.endsWith(".pdf");
}

export function legalUploadStageLabel(task) {
  const stage = task?.stage || task?.status || "uploaded";
  const labels = {
    uploaded: "等待后台任务",
    indexing: "解析中",
    ocr: "中文 OCR",
    parsed: "Markdown 已生成",
    chunked: "切分完成",
    embedding: "索引向量",
    indexed: "完成",
    failed: "失败",
  };
  return labels[stage] || displayLabel(stage);
}

export function estimateLegalUploadProgress(task) {
  const progress = task?.progress || {};
  const current = Number(progress.current || 0);
  const total = Number(progress.total || 0);
  if (total > 0 && current >= 0) {
    return Math.max(8, Math.min(100, Math.round((current / total) * 100)));
  }
  const stage = task?.stage || task?.status || "uploaded";
  const fallback = {
    uploaded: 10,
    indexing: 22,
    ocr: 34,
    parsed: 52,
    chunked: 68,
    embedding: 82,
    indexed: 100,
    failed: 100,
  };
  return fallback[stage] || 18;
}

export function taskFromUploadPayload(payload, fallback = {}) {
  const task = payload?.task || payload || {};
  return {
    ...fallback,
    id: task.id || payload?.indexing_task_id || fallback.id || "",
    status: task.status || payload?.indexing_status || fallback.status || "",
    stage: payload?.stage || task.status || payload?.indexing_status || fallback.stage || "",
    message: payload?.message || fallback.message || "",
    progress: payload?.progress || fallback.progress || {},
    duplicate: Boolean(payload?.indexing_duplicate || fallback.duplicate),
  };
}

export function projectStageProgressIndex(stage) {
  const normalizedStage = stage === "final_approval" ? "signing" : stage;
  return Math.max(PROJECT_STAGE_ORDER.indexOf(normalizedStage), 0);
}

export function groupByStage(projects) {
  return PROJECT_STAGE_ORDER.map((stage) => ({
    stage,
    items: projects.filter((item) => item.current_stage === stage && item.status !== "cancelled"),
  }));
}

