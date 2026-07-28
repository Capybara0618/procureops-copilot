import React, { useEffect, useState } from "react";
import { displayLabel, toneOf } from "./config.js";
import { apiGet } from "./api.js";

function StatusBadge({ html, value }) {
  if (!value) return null;
  return html`<span className="status-badge ${toneOf(value)}">${displayLabel(value)}</span>`;
}

export function AuditPage({ html, traces, latestTraceId, refreshAll }) {
  const [traceId, setTraceId] = useState(latestTraceId || "");
  const [traceDetail, setTraceDetail] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function loadTrace(targetId) {
    if (!targetId) return;
    try {
      setLoading(true);
      setError("");
      const payload = await apiGet(`/trace/${targetId}`);
      setTraceDetail(payload);
      setTraceId(targetId);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (latestTraceId && latestTraceId !== traceId) {
      loadTrace(latestTraceId);
      return;
    }
    if (!traceId && traces?.[0]?.trace_id) loadTrace(traces[0].trace_id);
  }, [latestTraceId, traces?.[0]?.trace_id]);

  const debug = traceDetail?.debug_summary || {};
  const runtime = debug.model_runtime || {};
  const route = debug.route || {};
  const plan = debug.retrieval_plan || {};
  const generation = debug.generation || {};
  const revisions = debug.plan_revision || {};

  return html`
    <div>
      <div className="section-title-row">
        <h3>Agent 审计与评测</h3>
        <button className="btn ghost small" onClick=${refreshAll}>刷新</button>
      </div>
      <div className="knowledge-layout" style=${{ marginTop: "20px" }}>
        <section className="panel">
          <strong>最近 Trace</strong>
          <div className="stack-list" style=${{ marginTop: "12px" }}>
            ${(traces || []).length
              ? traces.map((item) => html`
                  <button
                    className=${traceId === item.trace_id ? "project-list-item active" : "project-list-item"}
                    key=${item.trace_id}
                    onClick=${() => loadTrace(item.trace_id)}
                  >
                    <div className="activity-main">
                      <strong>${displayLabel(item.task_mode || item.intent)}</strong>
                      <div className="subtle">${item.query}</div>
                    </div>
                    <${StatusBadge} html=${html} value=${item.next_action} />
                  </button>
                `)
              : html`<div className="empty-box">当前没有可查看的 Trace。</div>`}
          </div>
        </section>
        <section className="panel">
          <div className="section-title-row">
            <h3>Trace 详情</h3>
            ${traceDetail?.trace_id
              ? html`<span className="api-chip">Trace ${traceDetail.trace_id.slice(0, 8)}</span>`
              : null}
          </div>
          ${loading
            ? html`<div className="empty-box">正在加载 Trace 详情...</div>`
            : error
              ? html`<div className="error">${error}</div>`
              : traceDetail
                ? html`
                    <div className="stack-list">
                      <div className="info-box">
                        <strong>基础信息</strong>
                        <div className="stack-list" style=${{ marginTop: "10px" }}>
                          <div className="subtle">任务模式：${displayLabel(traceDetail.task_mode || traceDetail.intent)}</div>
                          <div className="subtle">下一步动作：${displayLabel(traceDetail.next_action)}</div>
                          <div className="subtle">置信度：${traceDetail.confidence}</div>
                          <div className="subtle">Query：${traceDetail.query}</div>
                        </div>
                      </div>
                      <div className="metrics-grid">
                        <article className="stat-card">
                          <div className="eyebrow">模型运行</div>
                          <div className="stat-value small-value">${runtime.provider || "-"}</div>
                          <div className="subtle">${runtime.model || "-"}</div>
                        </article>
                        <article className="stat-card">
                          <div className="eyebrow">任务路由</div>
                          <div className="stat-value small-value">${route.decision_source || "-"}</div>
                          <div className="subtle">置信度 ${route.confidence ?? "-"}</div>
                        </article>
                        <article className="stat-card">
                          <div className="eyebrow">检索规划</div>
                          <div className="stat-value small-value">${plan.planner_source || "-"}</div>
                          <div className="subtle">${(plan.query_variants || []).length} 个查询变体</div>
                        </article>
                        <article className="stat-card">
                          <div className="eyebrow">证据修订</div>
                          <div className="stat-value small-value">${revisions.count || 0}</div>
                          <div className="subtle">${generation.generation_source || "-"}</div>
                        </article>
                      </div>
                      <div className="info-box">
                        <strong>最终回答</strong>
                        <div className="answer-box" style=${{ marginTop: "10px" }}>${traceDetail.final_answer || "-"}</div>
                      </div>
                      ${traceDetail.steps?.length
                        ? html`
                            <div className="info-box">
                              <strong>Plan → Tool → Observation → Replan</strong>
                              <div className="stack-list" style=${{ marginTop: "10px" }}>
                                ${traceDetail.steps.map((step, index) => html`
                                  <div className="activity-item" key=${`${step.node_name || "step"}-${index}`}>
                                    <div className="activity-main">
                                      <strong>${step.node_name || `step-${index + 1}`}</strong>
                                      <div className="subtle">${step.output_summary || "-"}</div>
                                      <div className="subtle">${step.latency_ms ?? 0} ms</div>
                                    </div>
                                    <${StatusBadge} html=${html} value=${step.success ? "success" : "failed"} />
                                  </div>
                                `)}
                              </div>
                            </div>
                          `
                        : null}
                      <div className="info-box">
                        <strong>调试摘要</strong>
                        <pre className="code-block compact">${JSON.stringify(debug, null, 2)}</pre>
                      </div>
                    </div>
                  `
                : html`<div className="empty-box">请选择一条 Trace 查看详情。</div>`}
        </section>
      </div>
    </div>
  `;
}
