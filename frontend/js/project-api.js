import { apiGet, apiPatch, apiPost } from "./api.js";

function postJson(path, payload = {}) {
  return apiPost(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export const projectApi = {
  detail: (projectId) => apiGet(`/projects/${projectId}/workspace`),
  stageContext: (projectId) => apiGet(`/projects/${projectId}/stage-context`),
  timeline: (projectId) => apiGet(`/projects/${projectId}/timeline`),
  create: (payload) => postJson("/projects", payload),
  createDemo: () => postJson("/projects/demo"),
  update: (projectId, payload) => apiPatch(`/projects/${projectId}`, payload),
  submit: (projectId) => postJson(`/projects/${projectId}/submit`, { reason: "" }),
  withdraw: (projectId, reason) => postJson(`/projects/${projectId}/withdraw`, { reason }),
  cancel: (projectId, reason) => postJson(`/projects/${projectId}/cancel`, { reason }),
  managerDecision: (projectId, decision, reason) =>
    postJson(`/projects/${projectId}/manager-decision`, { decision, reason }),
  finalApprove: (projectId) => postJson(`/projects/${projectId}/final-approve`, { reason: "终审通过。" }),
  sign: (projectId) => postJson(`/projects/${projectId}/sign`, { reason: "签署完成。" }),
  addVendor: (projectId, payload) => postJson(`/projects/${projectId}/vendors`, payload),
  reviewVendor: (projectId, vendorId) =>
    postJson(`/projects/${projectId}/vendors/${vendorId}/review`, {
      query: "请根据采购制度审查该供应商的材料完整性、数据风险和准入条件。",
      top_k: 6,
    }),
  selectVendor: (projectId, vendorId) =>
    postJson(`/projects/${projectId}/vendors/${vendorId}/select`, { reason: "采购人工确认该供应商。" }),
  legalReview: (projectId) =>
    postJson(`/projects/${projectId}/legal/review`, {
      query: "请对比我方合同与供应商修改版，识别红线条款并给出引用依据。",
      top_k: 6,
    }),
  legalDecision: (projectId, decision, reason) =>
    postJson(`/projects/${projectId}/legal-decision`, { decision, reason }),
  completeTask: (projectId, taskId) => apiPatch(`/projects/${projectId}/tasks/${taskId}`, { status: "done" }),
  provideArtifact: (projectId, artifactId) =>
    apiPatch(`/projects/${projectId}/artifacts/${artifactId}`, { status: "provided" }),
  uploadArtifact: (projectId, artifactId, file) => {
    const body = new FormData();
    body.append("file", file);
    return apiPost(`/projects/${projectId}/artifacts/${artifactId}/upload`, { method: "POST", body });
  },
};
