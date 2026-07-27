import React, { useEffect, useMemo, useState } from "react";

import { displayLabel, stageText, toneOf } from "./config.js";
import { projectApi } from "./project-api.js";
import { formatCurrency } from "./project-ui.js";
import { ReviewSummaryCard } from "./project-review-card.js";

const EMPTY_PROJECT = {
  title: "",
  category: "software",
  budget_amount: 0,
  summary: "",
  data_scope: "none",
};

const EMPTY_VENDOR = {
  vendor_name: "",
  source_url: "",
  profile_summary: "",
  quoted_amount: 0,
};

export function ProjectsPage({
  html,
  projects,
  currentUser,
  refreshAll,
  onTraceCreated,
  projectNavigationRequest,
}) {
  const [selectedId, setSelectedId] = useState(projects[0]?.id || "");
  const [detail, setDetail] = useState(null);
  const [stageContext, setStageContext] = useState(null);
  const [timeline, setTimeline] = useState([]);
  const [projectForm, setProjectForm] = useState(EMPTY_PROJECT);
  const [vendorForm, setVendorForm] = useState(EMPTY_VENDOR);
  const [selectedVendorId, setSelectedVendorId] = useState("");
  const [contractFiles, setContractFiles] = useState({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (projectNavigationRequest?.projectId) setSelectedId(projectNavigationRequest.projectId);
  }, [projectNavigationRequest]);

  useEffect(() => {
    if (!selectedId && projects[0]?.id) setSelectedId(projects[0].id);
  }, [projects, selectedId]);

  useEffect(() => {
    if (!selectedId) {
      setDetail(null);
      setStageContext(null);
      setTimeline([]);
      setProjectForm(EMPTY_PROJECT);
      return;
    }
    loadProject(selectedId);
  }, [selectedId]);

  useEffect(() => {
    if (window.lucide) window.lucide.createIcons();
  }, [detail, stageContext, busy, error]);

  const actions = useMemo(() => new Set(detail?.allowed_actions || []), [detail]);
  const vendors = detail?.vendors || [];
  const selectedVendor =
    vendors.find((vendor) => vendor.id === selectedVendorId) ||
    vendors.find((vendor) => vendor.id === detail?.selected_vendor_id) ||
    vendors[0] ||
    null;
  const currentTasks = (detail?.tasks || []).filter((item) => item.stage === detail.current_stage);
  const currentArtifacts = (detail?.artifacts || []).filter((item) => item.stage === detail.current_stage);

  async function loadProject(projectId) {
    try {
      setBusy("loading");
      setError("");
      const [nextDetail, nextStageContext, nextTimeline] = await Promise.all([
        projectApi.detail(projectId),
        projectApi.stageContext(projectId),
        projectApi.timeline(projectId),
      ]);
      setDetail(nextDetail);
      setStageContext(nextStageContext);
      setTimeline(nextTimeline);
      setProjectForm({
        title: nextDetail.title || "",
        category: nextDetail.category || "software",
        budget_amount: nextDetail.budget_amount || 0,
        summary: nextDetail.summary || "",
        data_scope: nextDetail.data_scope || "none",
      });
      setSelectedVendorId(nextDetail.selected_vendor_id || nextDetail.vendors?.[0]?.id || "");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function run(label, operation, { reload = true } = {}) {
    try {
      setBusy(label);
      setError("");
      const result = await operation();
      const traceId = result?.review?.trace_id || result?.trace_id || "";
      if (traceId && onTraceCreated) onTraceCreated(traceId);
      await refreshAll({ silent: true });
      if (reload && (result?.id || selectedId)) {
        const projectId = result?.project?.id || selectedId || result?.id;
        if (projectId !== selectedId) setSelectedId(projectId);
        else await loadProject(projectId);
      }
      return result;
    } catch (err) {
      setError(err.message);
      return null;
    } finally {
      setBusy("");
    }
  }

  async function saveProject(event) {
    event.preventDefault();
    const payload = { ...projectForm, budget_amount: Number(projectForm.budget_amount || 0) };
    if (!payload.title.trim() || !payload.summary.trim() || payload.budget_amount <= 0) {
      setError("请填写项目名称、采购需求和大于 0 的预算。");
      return;
    }
    if (detail?.draft_editable) {
      await run("save-project", () => projectApi.update(detail.id, payload));
    } else {
      const created = await run("create-project", () => projectApi.create(payload), { reload: false });
      if (created?.id) setSelectedId(created.id);
    }
  }

  async function addVendor(event) {
    event.preventDefault();
    if (!vendorForm.vendor_name.trim()) {
      setError("请填写供应商名称。");
      return;
    }
    const result = await run("add-vendor", () =>
      projectApi.addVendor(detail.id, {
        ...vendorForm,
        quoted_amount: Number(vendorForm.quoted_amount || 0),
      }),
    );
    if (result?.id) setSelectedVendorId(result.id);
    setVendorForm(EMPTY_VENDOR);
  }

  function renderHeader() {
    return html`
      <div className="topbar">
        <div>
          <h2>采购项目</h2>
          <p>一条主线：申请 → 审批 → 选供应商 → 合同审查 → 签署。</p>
        </div>
        <div className="button-row">
          ${currentUser.role === "business"
            ? html`<button className="btn secondary" onClick=${() => {
              setSelectedId("");
              setDetail(null);
              setStageContext(null);
              setProjectForm(EMPTY_PROJECT);
              }}>新建项目</button>`
            : null}
          ${selectedId
            ? html`<button className="btn ghost" onClick=${() => loadProject(selectedId)}>刷新</button>`
            : null}
          ${currentUser.role === "admin"
            ? html`<button className="btn ghost" onClick=${async () => {
                const created = await run("demo", projectApi.createDemo, { reload: false });
                if (created?.id) setSelectedId(created.id);
              }}>创建演示项目</button>`
            : null}
        </div>
      </div>
    `;
  }

  function renderProjectList() {
    return html`
      <aside className="panel">
        <div className="section-title-row"><h3>项目列表</h3></div>
        <div className="stack-list">
          ${projects.length
            ? projects.map(
                (item) => html`
                  <button
                    key=${item.id}
                    className=${selectedId === item.id ? "project-list-item active" : "project-list-item"}
                    onClick=${() => setSelectedId(item.id)}
                  >
                    <div className="activity-main">
                      <strong>${item.title}</strong>
                      <div className="subtle">${stageText(item.current_stage)} · ${formatCurrency(item.budget_amount, item.currency)}</div>
                    </div>
                    <span className="status-badge ${toneOf(item.status)}">${displayLabel(item.status)}</span>
                  </button>
                `,
              )
            : html`<div className="empty-box">还没有项目。</div>`}
        </div>
      </aside>
    `;
  }

  function renderProgress() {
    const stages = stageContext?.stages || [];
    const currentIndex = stageContext?.progress_index ?? 0;
    if (!stages.length) return null;
    return html`
      <div
        className="project-progress-line"
        style=${{ "--stage-count": stages.length }}
      >
        ${stages.map(
          (stage, index) => html`
            <div
              key=${stage.key}
              className=${index < currentIndex
                ? "progress-node done"
                : index === currentIndex
                  ? "progress-node current"
                  : "progress-node"}
            >
              <span>${index + 1}</span>
              <small>${stage.label}</small>
            </div>
          `,
        )}
      </div>
    `;
  }

  function renderStageContext() {
    if (!detail || !stageContext?.current) return null;
    const stage = stageContext.current;
    const readiness = stageContext.readiness;
    return html`
      <section className="panel stage-context-panel">
        <div className="section-title-row">
          <div>
            <div className="eyebrow">当前阶段 ${stageContext.progress_index + 1} / ${stageContext.stages.length}</div>
            <h3>${stage.label}</h3>
            <p className="stage-purpose">${stage.purpose}</p>
          </div>
          <div className="stage-owner">
            <span>阶段负责人</span>
            <strong>${displayLabel(stage.owner_role)}</strong>
          </div>
        </div>

        <div className="stage-boundary-grid">
          ${renderBoundaryList("输入", stage.inputs)}
          ${renderBoundaryList("本阶段做什么", stage.activities)}
          <article className="stage-boundary-card agent-boundary">
            <span className="mini-label">Agent 边界</span>
            <p>${stage.agent_responsibility}</p>
          </article>
          <article className="stage-boundary-card human-boundary">
            <span className="mini-label">人工决策</span>
            <p>${stage.human_decision}</p>
          </article>
          ${renderBoundaryList("通过条件", stage.exit_criteria)}
          <article className="stage-boundary-card output-boundary">
            <span className="mini-label">阶段输出</span>
            <p>${stage.output}</p>
          </article>
        </div>

        <div className="stage-readiness">
          <strong>${readiness.ready_to_advance ? "阶段门禁已满足" : "阶段门禁未满足"}</strong>
          <span>任务 ${readiness.completed_tasks}/${readiness.required_tasks}</span>
          <span>材料 ${readiness.provided_artifacts}/${readiness.required_artifacts}</span>
          <span>下一阶段：${stage.next_stage ? stageText(stage.next_stage) : "无（流程终态）"}</span>
        </div>
      </section>
    `;
  }

  function renderBoundaryList(title, items = []) {
    return html`
      <article className="stage-boundary-card">
        <span className="mini-label">${title}</span>
        <ul>
          ${items.map((item) => html`<li key=${item}>${item}</li>`)}
        </ul>
      </article>
    `;
  }

  function renderCoreProject() {
    const editable = !detail || detail.draft_editable;
    return html`
      <section className="panel">
        <div className="section-title-row">
          <div>
            <h3>${detail?.title || "新采购申请"}</h3>
            <div className="subtle">只保留 5 个业务字段；人员、部门、币种和流程状态由系统维护。</div>
          </div>
          ${detail ? html`<span className="status-badge ${toneOf(detail.status)}">${stageText(detail.current_stage)}</span>` : null}
        </div>
        <form className="business-form" onSubmit=${saveProject}>
          <div className="business-form-grid">
            ${coreField("title", "项目名称", "例如：客服系统采购", editable)}
            ${coreField("category", "采购类别", "software / service", editable)}
            ${coreField("budget_amount", "预算金额", "0", editable, "number")}
            <label className="business-form-field">
              <span className="business-form-label">数据范围</span>
              <select
                className="field"
                value=${projectForm.data_scope}
                disabled=${!editable}
                onInput=${(event) => setProjectForm({ ...projectForm, data_scope: event.target.value })}
              >
                <option value="none">不涉及数据</option>
                <option value="internal">内部数据</option>
                <option value="customer_data">客户数据</option>
                <option value="sensitive_data">敏感数据</option>
              </select>
            </label>
            <label className="business-form-field full">
              <span className="business-form-label">采购需求</span>
              <textarea
                className="field textarea-medium"
                value=${projectForm.summary}
                disabled=${!editable}
                placeholder="说明要解决的问题、采购内容和使用场景"
                onInput=${(event) => setProjectForm({ ...projectForm, summary: event.target.value })}
              ></textarea>
            </label>
          </div>
          ${editable ? html`<div className="button-row"><button className="btn secondary" type="submit">${detail ? "保存" : "创建项目"}</button></div>` : null}
        </form>
      </section>
    `;
  }

  function coreField(field, label, placeholder, editable, type = "text") {
    return html`
      <label className="business-form-field">
        <span className="business-form-label">${label}</span>
        <input
          className="field"
          type=${type}
          value=${projectForm[field]}
          disabled=${!editable}
          placeholder=${placeholder}
          onInput=${(event) => setProjectForm({ ...projectForm, [field]: event.target.value })}
        />
      </label>
    `;
  }

  function renderBusinessActions() {
    if (!detail) return null;
    return html`
      <section className="panel">
        <div className="section-title-row"><h3>下一步</h3></div>
        ${renderBlockers()}
        <div className="button-row">
          ${actions.has("submit") ? html`<button className="btn primary" onClick=${() => run("submit", () => projectApi.submit(detail.id))}>提交经理审批</button>` : null}
          ${actions.has("withdraw") ? html`<button className="btn secondary" onClick=${() => run("withdraw", () => projectApi.withdraw(detail.id, "业务撤回修改。"))}>撤回修改</button>` : null}
          ${actions.has("cancel") ? html`<button className="btn ghost" onClick=${() => run("cancel", () => projectApi.cancel(detail.id, "业务取消项目。"))}>取消项目</button>` : null}
        </div>
      </section>
    `;
  }

  function renderManagerActions() {
    if (!detail) return null;
    return html`
      <section className="panel">
        <div className="section-title-row"><h3>经理审批</h3></div>
        ${renderProjectFacts()}
        ${renderBlockers()}
        <div className="button-row">
          ${actions.has("manager_approve") ? html`<button className="btn primary" onClick=${() => run("approve", () => projectApi.managerDecision(detail.id, "approve", "同意进入采购寻源。"))}>通过</button>` : null}
          ${actions.has("manager_return") ? html`<button className="btn secondary" onClick=${() => run("return", () => projectApi.managerDecision(detail.id, "return", "请补充采购需求。"))}>退回</button>` : null}
          ${actions.has("final_approve") ? html`<button className="btn primary" onClick=${() => run("final", () => projectApi.finalApprove(detail.id))}>终审通过</button>` : null}
        </div>
      </section>
    `;
  }

  function renderProcurement() {
    if (!detail) return null;
    return html`
      <section className="panel">
        <div className="section-title-row"><h3>候选供应商</h3></div>
        ${actions.has("add_vendor")
          ? html`
              <form className="stack-list" onSubmit=${addVendor}>
                <input className="field" placeholder="供应商名称" value=${vendorForm.vendor_name} onInput=${(e) => setVendorForm({ ...vendorForm, vendor_name: e.target.value })} />
                <input className="field" placeholder="官网或公开来源（可选）" value=${vendorForm.source_url} onInput=${(e) => setVendorForm({ ...vendorForm, source_url: e.target.value })} />
                <input className="field" type="number" placeholder="报价（可选）" value=${vendorForm.quoted_amount} onInput=${(e) => setVendorForm({ ...vendorForm, quoted_amount: e.target.value })} />
                <textarea className="field" placeholder="供应商简介（可选）" value=${vendorForm.profile_summary} onInput=${(e) => setVendorForm({ ...vendorForm, profile_summary: e.target.value })}></textarea>
                <button className="btn secondary" type="submit">添加供应商</button>
              </form>
            `
          : null}
        <div className="stack-list" style=${{ marginTop: "16px" }}>
          ${vendors.length
            ? vendors.map(
                (vendor) => html`
                  <button key=${vendor.id} className=${selectedVendor?.id === vendor.id ? "project-list-item active" : "project-list-item"} onClick=${() => setSelectedVendorId(vendor.id)}>
                    <div className="activity-main">
                      <strong>${vendor.vendor_name}</strong>
                      <div className="subtle">${vendor.ai_recommendation ? displayLabel(vendor.ai_recommendation) : "尚未审查"}</div>
                    </div>
                    <span className="status-badge ${toneOf(vendor.status)}">${displayLabel(vendor.status)}</span>
                  </button>
                `,
              )
            : html`<div className="empty-box">请先添加候选供应商。</div>`}
        </div>
        ${selectedVendor
          ? html`
              <div className="button-row" style=${{ marginTop: "16px" }}>
                ${actions.has("review_vendor") ? html`<button className="btn primary" onClick=${() => run("review-vendor", () => projectApi.reviewVendor(detail.id, selectedVendor.id))}>Agent 审查</button>` : null}
                ${actions.has("select_vendor") ? html`<button className="btn secondary" onClick=${() => run("select-vendor", () => projectApi.selectVendor(detail.id, selectedVendor.id))}>人工选定</button>` : null}
              </div>
              <${ReviewSummaryCard} html=${html} title="供应商审查结果" review=${selectedVendor.structured_review} />
            `
          : null}
      </section>
    `;
  }

  function renderLegal() {
    if (!detail) return null;
    const contracts = currentArtifacts.filter((item) =>
      ["our_procurement_contract", "counterparty_redline_contract"].includes(item.artifact_type),
    );
    return html`
      <section className="panel">
        <div className="section-title-row"><h3>合同审查</h3></div>
        <div className="stack-list">
          ${contracts.map(
            (artifact) => html`
              <div className="activity-item" key=${artifact.id}>
                <div className="activity-main">
                  <strong>${artifact.title}</strong>
                  <div className="subtle">${artifact.notes || "仅支持 PDF。"}</div>
                  <input type="file" accept=".pdf,application/pdf" onChange=${(event) => setContractFiles({ ...contractFiles, [artifact.id]: event.target.files?.[0] })} />
                </div>
                <div className="activity-meta">
                  <span className="status-badge ${toneOf(artifact.status)}">${displayLabel(artifact.status)}</span>
                  ${contractFiles[artifact.id] ? html`<button className="btn secondary small" onClick=${() => run("upload", () => projectApi.uploadArtifact(detail.id, artifact.id, contractFiles[artifact.id]))}>上传</button>` : null}
                </div>
              </div>
            `,
          )}
        </div>
        <div className="button-row" style=${{ marginTop: "16px" }}>
          ${actions.has("review_legal") ? html`<button className="btn primary" onClick=${() => run("legal-review", () => projectApi.legalReview(detail.id))}>Agent 对比合同</button>` : null}
          ${actions.has("legal_approve") ? html`<button className="btn secondary" onClick=${() => run("legal-approve", () => projectApi.legalDecision(detail.id, "approve", "法务确认通过。"))}>法务通过</button>` : null}
          ${actions.has("return_to_procurement") ? html`<button className="btn ghost" onClick=${() => run("legal-return", () => projectApi.legalDecision(detail.id, "return", "请采购补充材料。"))}>退回采购</button>` : null}
        </div>
        <${ReviewSummaryCard} html=${html} title="法务审查结果" review=${detail.latest_legal_review} />
      </section>
    `;
  }

  function renderAdmin() {
    if (!detail) return null;
    return html`
      <section className="panel">
        <div className="section-title-row"><h3>签署与归档</h3></div>
        ${renderProjectFacts()}
        ${actions.has("sign") ? html`<button className="btn primary" onClick=${() => run("sign", () => projectApi.sign(detail.id))}>确认签署完成</button>` : null}
      </section>
    `;
  }

  function renderProjectFacts() {
    return html`
      <div className="business-readonly-grid">
        <div className="mini-metric"><span className="mini-label">发起人</span><strong>${detail.requester_name || "-"}</strong></div>
        <div className="mini-metric"><span className="mini-label">部门</span><strong>${detail.department || "-"}</strong></div>
        <div className="mini-metric"><span className="mini-label">预算</span><strong>${formatCurrency(detail.budget_amount, detail.currency)}</strong></div>
        <div className="mini-metric"><span className="mini-label">数据范围</span><strong>${displayLabel(detail.data_scope)}</strong></div>
      </div>
    `;
  }

  function renderBlockers() {
    return detail.blocker_summary?.length
      ? html`<div className="stack-list">${detail.blocker_summary.map((item) => html`<div className="inline-alert warn" key=${item}>${item}</div>`)}</div>`
      : html`<div className="empty-box compact">当前没有阻塞项。</div>`;
  }

  function renderOperations() {
    if (!detail) return null;
    if (currentUser.role === "business") return renderBusinessActions();
    if (currentUser.role === "manager") return renderManagerActions();
    if (currentUser.role === "procurement") return renderProcurement();
    if (currentUser.role === "legal") return renderLegal();
    return renderAdmin();
  }

  function renderChecklist() {
    if (!detail || (!currentTasks.length && !currentArtifacts.length)) return null;
    return html`
      <section className="panel">
        <div className="section-title-row"><h3>当前阶段清单</h3></div>
        <div className="stack-list">
          ${currentTasks.map(
            (task) => html`
              <div className="activity-item" key=${task.id}>
                <div className="activity-main"><strong>${task.title}</strong><div className="subtle">${task.details}</div></div>
                <div className="activity-meta">
                  <span className="status-badge ${toneOf(task.status)}">${displayLabel(task.status)}</span>
                  ${task.status !== "done" ? html`<button className="btn ghost small" onClick=${() => run("task", () => projectApi.completeTask(detail.id, task.id))}>完成</button>` : null}
                </div>
              </div>
            `,
          )}
          ${currentArtifacts
            .filter((artifact) => !["our_procurement_contract", "counterparty_redline_contract"].includes(artifact.artifact_type))
            .map(
              (artifact) => html`
                <div className="activity-item" key=${artifact.id}>
                  <div className="activity-main"><strong>${artifact.title}</strong><div className="subtle">${artifact.notes}</div></div>
                  <div className="activity-meta">
                    <span className="status-badge ${toneOf(artifact.status)}">${displayLabel(artifact.status)}</span>
                    ${!["provided", "approved"].includes(artifact.status) ? html`<button className="btn ghost small" onClick=${() => run("artifact", () => projectApi.provideArtifact(detail.id, artifact.id))}>标记已提供</button>` : null}
                  </div>
                </div>
              `,
            )}
        </div>
      </section>
    `;
  }

  function renderTimeline() {
    if (!detail) return null;
    return html`
      <section className="panel">
        <div className="section-title-row"><h3>时间线</h3></div>
        <div className="timeline-list">
          ${timeline.length
            ? timeline.slice(0, 12).map(
                (event) => html`
                  <article className="timeline-card" key=${`${event.kind}-${event.created_at}-${event.title}`}>
                    <div className="timeline-badge neutral">${event.kind}</div>
                    <div className="timeline-body"><strong>${event.title}</strong><div className="subtle">${stageText(event.stage)}</div><p>${event.summary}</p></div>
                  </article>
                `,
              )
            : html`<div className="empty-box">暂无时间线。</div>`}
        </div>
      </section>
    `;
  }

  return html`
    <div>
      ${renderHeader()}
      ${error ? html`<div className="error" style=${{ marginBottom: "16px" }}>${error}</div>` : null}
      ${busy ? html`<div className="inline-alert">正在处理：${busy}</div>` : null}
      <div className="projects-layout wide">
        ${renderProjectList()}
        <main className="stack-list">
          ${currentUser.role === "business" ? renderCoreProject() : detail ? html`<section className="panel"><h3>${detail.title}</h3>${renderProgress()}${renderProjectFacts()}</section>` : null}
          ${detail && currentUser.role === "business" ? renderProgress() : null}
          ${renderStageContext()}
          ${renderOperations()}
          ${renderChecklist()}
          ${renderTimeline()}
        </main>
      </div>
    </div>
  `;
}
