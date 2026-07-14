import { displayLabel, toneOf } from "./config.js";

export function ReviewSummaryCard({ html, title, review }) {
  if (!review) {
    return html`<div className="empty-box">当前还没有结构化审查结论。</div>`;
  }
  const isProcurementReview = review.review_kind === "procurement_agent_review";

  return html`
    <div className="stack-list">
      <div className="info-box">
        <strong>${title}</strong>
        <p className="muted">${review.fit_reason || review.summary || review.conclusion}</p>
        <div className="button-row">
          ${!isProcurementReview && review.fit_decision ? html`<span className="status-badge ${toneOf(review.fit_decision)}">${displayLabel(review.fit_decision)}</span>` : null}
          ${!isProcurementReview ? html`<span className="status-badge ${toneOf(review.recommendation)}">${displayLabel(review.recommendation)}</span>` : null}
          ${review.risk_level ? html`<span className="status-badge ${toneOf(review.risk_level)}">${displayLabel(review.risk_level)}</span>` : null}
          ${!isProcurementReview && review.decision_suggestion ? html`<span className="status-badge ${toneOf(review.decision_suggestion)}">${displayLabel(review.decision_suggestion)}</span>` : null}
          ${!isProcurementReview && review.escalation ? html`<span className="status-badge ${toneOf(review.escalation)}">${displayLabel(review.escalation)}</span>` : null}
        </div>
        <div className="subtle" style=${{ marginTop: "10px" }}>${review.conclusion}</div>
      </div>

      ${review.missing_materials?.length
        ? html`
            <div className="info-box">
              <strong>缺失信息</strong>
              <div className="stack-list">
                ${review.missing_materials.map((item) => html`<div key=${item}>${item}</div>`)}
              </div>
            </div>
          `
        : null}

      ${review.check_items?.length
        ? html`
            <div className="stack-list">
              ${review.check_items.map((item) => html`
                <div className="activity-item" key=${`${item.label}-${item.status}`}>
                  <div className="activity-main">
                    <strong>${item.label}</strong>
                    <div className="subtle">${item.detail}</div>
                  </div>
                  <div className="activity-meta">
                    <span className="status-badge ${toneOf(item.status)}">${displayLabel(item.status)}</span>
                  </div>
                </div>
              `)}
            </div>
          `
        : null}

      ${review.risk_flags?.length
        ? html`
            <div className="info-box">
              <strong>结构化风险点</strong>
              <div className="stack-list">
                ${review.risk_flags.map((item) => html`<div className="inline-alert warn" key=${item}>${item}</div>`)}
              </div>
            </div>
          `
        : null}

      ${review.clause_gaps?.length
        ? html`
            <div className="info-box">
              <strong>问题条款</strong>
              <div className="stack-list">
                ${review.clause_gaps.map((item) => html`<div className="inline-alert warn" key=${item}>${item}</div>`)}
              </div>
            </div>
          `
        : null}

      ${review.blocking_issues?.length
        ? html`
            <div className="info-box">
              <strong>${isProcurementReview ? "不适配或待警惕的点" : "审查提示"}</strong>
              <div className="stack-list">
                ${review.blocking_issues.map((item) => html`<div className="inline-alert info" key=${item}>${item}</div>`)}
              </div>
            </div>
          `
        : null}

      ${review.evidence?.length
        ? html`
            <div className="info-box">
              <strong>引用依据</strong>
              <div className="stack-list">
                ${review.evidence.map((item, index) => html`
                  <div className="activity-item" key=${`${item.document_title}-${item.location}-${index}`}>
                    <div className="activity-main">
                      <strong>${item.document_title || "引用片段"}</strong>
                      <div className="subtle">${item.location || "未标注位置"}</div>
                      <div className="subtle">${item.snippet}</div>
                    </div>
                  </div>
                `)}
              </div>
            </div>
          `
        : null}

      ${review.open_questions?.length
        ? html`
            <div className="info-box">
              <strong>${isProcurementReview ? "建议核实事项" : "待补问题"}</strong>
              <div className="stack-list">
                ${review.open_questions.map((item) => html`<div key=${item}>${item}</div>`)}
              </div>
            </div>
          `
        : null}

      ${review.evidence?.length
        ? html`
            <div className="info-box">
              <strong>证据引用</strong>
              <div className="stack-list">
                ${review.evidence.map((item) => html`
                  <div className="activity-item" key=${`${item.document_title}-${item.location}`}>
                    <div className="activity-main">
                      <strong>${item.document_title}</strong>
                      <div className="subtle">${item.location}</div>
                      <div className="subtle">${item.snippet}</div>
                    </div>
                  </div>
                `)}
              </div>
            </div>
          `
        : null}
    </div>
  `;
}

