(() => {
  "use strict";

  const STORAGE_KEY = "insight-agent:sessions:v1";
  const LEGACY_STORAGE_KEY = "deep-search-pro:sessions:v1";
  const MAX_SESSIONS = 16;
  const terminalStatuses = new Set(["completed", "failed", "cancelled"]);

  const $ = (selector) => document.querySelector(selector);
  const elements = {
    sidebar: $("#sidebar"),
    mobileOverlay: $("#mobileOverlay"),
    mobileMenuButton: $("#mobileMenuButton"),
    inspector: $("#inspector"),
    inspectorToggleButton: $("#inspectorToggleButton"),
    newChatButton: $("#newChatButton"),
    clearHistoryButton: $("#clearHistoryButton"),
    historyList: $("#historyList"),
    serviceDot: $("#serviceDot"),
    serviceLabel: $("#serviceLabel"),
    serviceHint: $("#serviceHint"),
    openDocsButton: $("#openDocsButton"),
    conversationTitle: $("#conversationTitle"),
    conversationSubtitle: $("#conversationSubtitle"),
    taskStatus: $("#taskStatus"),
    retryButton: $("#retryButton"),
    stopButton: $("#stopButton"),
    chatPanel: $("#chatPanel"),
    workspace: $(".workspace"),
    emptyState: $("#emptyState"),
    messageList: $("#messageList"),
    composerForm: $("#composerForm"),
    queryInput: $("#queryInput"),
    fileInput: $("#fileInput"),
    attachButton: $("#attachButton"),
    attachmentList: $("#attachmentList"),
    outputFormat: $("#outputFormat"),
    sendButton: $("#sendButton"),
    socketState: $("#socketState"),
    progressLabel: $("#progressLabel"),
    progressPercent: $("#progressPercent"),
    progressBar: $("#progressBar"),
    currentStep: $("#currentStep"),
    stepIcon: $("#stepIcon"),
    eventCount: $("#eventCount"),
    timeline: $("#timeline"),
    refreshFilesButton: $("#refreshFilesButton"),
    fileList: $("#fileList"),
    sourceCount: $("#sourceCount"),
    sourceList: $("#sourceList"),
    dataProfileCount: $("#dataProfileCount"),
    dataProfileList: $("#dataProfileList"),
    analysisDateFrom: $("#analysisDateFrom"),
    analysisDateTo: $("#analysisDateTo"),
    applyAnalysisDateRange: $("#applyAnalysisDateRange"),
    clearAnalysisDateRange: $("#clearAnalysisDateRange"),
    analysisSettingsToggle: $("#analysisSettingsToggle"),
    analysisSettingsPanel: $("#analysisSettingsPanel"),
    analysisDedupStrategy: $("#analysisDedupStrategy"),
    refundWarningThreshold: $("#refundWarningThreshold"),
    refundCriticalThreshold: $("#refundCriticalThreshold"),
    storeGapThreshold: $("#storeGapThreshold"),
    saveAnalysisSettings: $("#saveAnalysisSettings"),
    resetAnalysisSettings: $("#resetAnalysisSettings"),
    toastStack: $("#toastStack"),
  };

  const state = {
    currentId: null,
    sessions: loadSessions(),
    selectedFiles: [],
    socket: null,
    socketThreadId: null,
    pingTimer: null,
    reconnectTimer: null,
    pollTimer: null,
    serviceOnline: false,
  };

  function makeId() {
    if (window.crypto?.randomUUID) return window.crypto.randomUUID();
    return `thread_${Date.now()}_${Math.random().toString(16).slice(2)}`;
  }

  function loadSessions() {
    try {
      const currentValue = localStorage.getItem(STORAGE_KEY);
      const legacyValue = currentValue == null ? localStorage.getItem(LEGACY_STORAGE_KEY) : null;
      if (currentValue == null && legacyValue != null) {
        localStorage.setItem(STORAGE_KEY, legacyValue);
      }
      const parsed = JSON.parse(currentValue ?? legacyValue ?? "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  function compactQueryAnalysis(analysis) {
    if (!analysis || typeof analysis !== "object") return null;
    const filteredProfile = analysis.filtered_profile || {};
    return {
      query: String(analysis.query || "").slice(0, 20000),
      filters: Array.isArray(analysis.filters) ? analysis.filters.slice(0, 8).map((item) => ({
        type: String(item?.type || "filter").slice(0, 40),
        label: String(item?.label || "筛选条件").slice(0, 160),
        products: Array.isArray(item?.products) ? item.products.slice(0, 12).map((value) => String(value).slice(0, 120)) : [],
        year: item?.year == null ? null : Number(item.year),
        month: item?.month == null ? null : Number(item.month),
        date_from: item?.date_from ? String(item.date_from).slice(0, 10) : null,
        date_to: item?.date_to ? String(item.date_to).slice(0, 10) : null,
      })) : [],
      matched_rows: Number(analysis.matched_rows || 0),
      total_rows: Number(analysis.total_rows || 0),
      filtered_profile: {
        business_summary: filteredProfile.business_summary || {},
        monthly_trend: Array.isArray(filteredProfile.monthly_trend) ? filteredProfile.monthly_trend.slice(-24) : [],
        top_products: Array.isArray(filteredProfile.top_products) ? filteredProfile.top_products.slice(0, 5) : [],
      },
      comparison_groups: Array.isArray(analysis.comparison_groups) ? analysis.comparison_groups.slice(0, 12).map((group) => ({
        dimension: String(group?.dimension || "group").slice(0, 40),
        label: String(group?.label || "分组").slice(0, 120),
        matched_rows: Number(group?.matched_rows || 0),
        business_summary: group?.business_summary || {},
      })) : [],
      product_contributions: Array.isArray(analysis.product_contributions) ? analysis.product_contributions.slice(0, 12).map((item) => ({
        product: String(item?.product || "未知商品").slice(0, 120),
        sales_amount: Number(item?.sales_amount || 0),
        order_count: Number(item?.order_count || 0),
        average_order_value: Number(item?.average_order_value || 0),
        sales_share: Number(item?.sales_share || 0),
        cumulative_share: Number(item?.cumulative_share || 0),
        aggregated: Boolean(item?.aggregated),
      })) : [],
      contribution_basis: analysis.contribution_basis ? String(analysis.contribution_basis).slice(0, 80) : "",
      product_change_waterfall: analysis.product_change_waterfall ? {
        previous_month: String(analysis.product_change_waterfall.previous_month || "").slice(0, 20),
        current_month: String(analysis.product_change_waterfall.current_month || "").slice(0, 20),
        previous_sales: Number(analysis.product_change_waterfall.previous_sales || 0),
        current_sales: Number(analysis.product_change_waterfall.current_sales || 0),
        sales_change: Number(analysis.product_change_waterfall.sales_change || 0),
        reconciled_change: Number(analysis.product_change_waterfall.reconciled_change || 0),
        main_driver: String(analysis.product_change_waterfall.main_driver || "").slice(0, 120),
        confidence: String(analysis.product_change_waterfall.confidence || "").slice(0, 20),
        caveat: String(analysis.product_change_waterfall.caveat || "").slice(0, 300),
        items: Array.isArray(analysis.product_change_waterfall.items) ? analysis.product_change_waterfall.items.slice(0, 12).map((item) => ({
          product: String(item?.product || "未知商品").slice(0, 120),
          previous_sales: Number(item?.previous_sales || 0),
          current_sales: Number(item?.current_sales || 0),
          sales_change: Number(item?.sales_change || 0),
          aggregated: Boolean(item?.aggregated),
        })) : [],
      } : null,
      waterfall_basis: analysis.waterfall_basis ? String(analysis.waterfall_basis).slice(0, 80) : "",
      sales_change_decomposition: analysis.sales_change_decomposition || null,
      decomposition_basis: analysis.decomposition_basis ? String(analysis.decomposition_basis).slice(0, 80) : "",
      analysis_confidence: {
        score: Number(analysis.analysis_confidence?.score || 0),
        level: String(analysis.analysis_confidence?.level || "--").slice(0, 20),
        reasons: Array.isArray(analysis.analysis_confidence?.reasons)
          ? analysis.analysis_confidence.reasons.slice(0, 6).map((item) => String(item).slice(0, 240))
          : [],
      },
      warnings: Array.isArray(analysis.warnings) ? analysis.warnings.slice(0, 8).map((item) => String(item).slice(0, 300)) : [],
    };
  }

  function compactDataProfile(profile) {
    const detectedFields = Object.fromEntries(
      Object.entries(profile?.detected_fields || {}).slice(0, 20).map(([field, detail]) => [field, {
        column: String(detail?.column || "").slice(0, 120),
        label: String(detail?.label || field).slice(0, 80),
        confidence: Number(detail?.confidence || 0),
        source: String(detail?.source || "auto").slice(0, 20),
      }]),
    );
    return {
      file_name: String(profile?.file_name || "数据文件").slice(0, 240),
      extension: String(profile?.extension || "").slice(0, 12),
      size: Number(profile?.size || 0),
      sheet_name: profile?.sheet_name ? String(profile.sheet_name).slice(0, 120) : null,
      profiled_rows: Number(profile?.profiled_rows || 0),
      row_count: profile?.row_count == null ? null : Number(profile.row_count),
      column_count: Number(profile?.column_count || 0),
      truncated: Boolean(profile?.truncated),
      detected_fields: detectedFields,
      available_columns: Array.isArray(profile?.available_columns) ? profile.available_columns.slice(0, 200).map((item) => String(item).slice(0, 240)) : [],
      data_quality: profile?.data_quality || {},
      deduplication: profile?.deduplication || {},
      business_summary: profile?.business_summary || {},
      monthly_trend: Array.isArray(profile?.monthly_trend) ? profile.monthly_trend.slice(-24) : [],
      top_products: Array.isArray(profile?.top_products) ? profile.top_products.slice(0, 5) : [],
      business_insights: {
        comparison: profile?.business_insights?.comparison || {},
        sales_change_decomposition: profile?.business_insights?.sales_change_decomposition || null,
        insights: Array.isArray(profile?.business_insights?.insights)
          ? profile.business_insights.insights.slice(0, 8).map((item) => ({
            type: String(item?.type || "signal").slice(0, 40),
            severity: String(item?.severity || "info").slice(0, 20),
            title: String(item?.title || "经营信号").slice(0, 240),
            detail: String(item?.detail || "").slice(0, 500),
            evidence: item?.evidence || {},
          }))
          : [],
        suggested_questions: Array.isArray(profile?.business_insights?.suggested_questions)
          ? profile.business_insights.suggested_questions.slice(0, 4).map((item) => String(item).slice(0, 240))
          : [],
        analysis_notes: Array.isArray(profile?.business_insights?.analysis_notes)
          ? profile.business_insights.analysis_notes.slice(0, 4).map((item) => String(item).slice(0, 300))
          : [],
      },
      analysis_confidence: {
        score: Number(profile?.analysis_confidence?.score || 0),
        level: String(profile?.analysis_confidence?.level || "--").slice(0, 20),
        reasons: Array.isArray(profile?.analysis_confidence?.reasons)
          ? profile.analysis_confidence.reasons.slice(0, 6).map((item) => String(item).slice(0, 240))
          : [],
      },
      query_analysis: compactQueryAnalysis(profile?.query_analysis),
      warnings: Array.isArray(profile?.warnings) ? profile.warnings.slice(0, 8).map((item) => String(item).slice(0, 300)) : [],
      error: profile?.error ? String(profile.error).slice(0, 500) : "",
    };
  }

  function compactCrossFileSummary(summary) {
    if (!summary || typeof summary !== "object") return null;
    return {
      file_count: Number(summary.file_count || 0),
      totals: summary.totals || {},
      stores: Array.isArray(summary.stores) ? summary.stores.slice(0, 12).map((store) => ({
        name: String(store?.name || store?.file_name || "未命名文件").slice(0, 160),
        file_name: String(store?.file_name || "").slice(0, 240),
        matched_rows: Number(store?.matched_rows || 0),
        total_rows: Number(store?.total_rows || 0),
        order_count: Number(store?.order_count || 0),
        sales_amount: Number(store?.sales_amount || 0),
        refund_amount: Number(store?.refund_amount || 0),
        refund_rate: store?.refund_rate == null ? null : Number(store.refund_rate),
        date_start: store?.date_start ? String(store.date_start).slice(0, 20) : null,
        date_end: store?.date_end ? String(store.date_end).slice(0, 20) : null,
      })) : [],
      anomalies: Array.isArray(summary.anomalies) ? summary.anomalies.slice(0, 12).map((item) => ({
        type: String(item?.type || "signal").slice(0, 60),
        severity: String(item?.severity || "warning").slice(0, 20),
        title: String(item?.title || "经营提醒").slice(0, 160),
        detail: String(item?.detail || "").slice(0, 360),
      })) : [],
      warnings: Array.isArray(summary.warnings) ? summary.warnings.slice(0, 12).map((item) => String(item).slice(0, 300)) : [],
      quality: summary.quality || {},
      deduplication: summary.deduplication || {},
      thresholds: summary.thresholds || {},
    };
  }

  function compactAnalysisConfig(config) {
    const value = config || {};
    return {
      dedup_strategy: ["none", "exact", "order_id", "store_order_id"].includes(value.dedup_strategy) ? value.dedup_strategy : "exact",
      refund_warning: Number.isFinite(Number(value.refund_warning)) ? Number(value.refund_warning) : 0.1,
      refund_critical: Number.isFinite(Number(value.refund_critical)) ? Number(value.refund_critical) : 0.2,
      store_gap_ratio: Number.isFinite(Number(value.store_gap_ratio)) ? Number(value.store_gap_ratio) : 0.25,
      field_mappings: value.field_mappings && typeof value.field_mappings === "object" ? value.field_mappings : {},
    };
  }

  function compactHistoryTrend(trend) {
    return (Array.isArray(trend) ? trend : []).slice(-20).map((item) => ({
      id: String(item?.id || "").slice(0, 40),
      created_at: String(item?.created_at || "").slice(0, 40),
      sales_amount: Number(item?.sales_amount || 0),
      order_count: Number(item?.order_count || 0),
      refund_rate: item?.refund_rate == null ? null : Number(item.refund_rate),
      average_order_value: item?.average_order_value == null ? null : Number(item.average_order_value),
      sales_amount_change: item?.sales_amount_change == null ? null : Number(item.sales_amount_change),
      order_count_change: item?.order_count_change == null ? null : Number(item.order_count_change),
    }));
  }
  function compactAnalysisHistory(history) {
    return (Array.isArray(history) ? history : []).slice(-10).map((item) => ({
      id: String(item?.id || "").slice(0, 40),
      created_at: String(item?.created_at || "").slice(0, 40),
      query: String(item?.query || "").slice(0, 20000),
      output_format: String(item?.output_format || "markdown").slice(0, 20),
      totals: item?.totals || {},
      file_name: String(item?.file_name || "").slice(0, 240),
      anomalies: Array.isArray(item?.anomalies) ? item.anomalies.slice(0, 8) : [],
    }));
  }
  function persistSessions() {
    try {
      const cleaned = state.sessions.slice(0, MAX_SESSIONS).map((session) => ({
        ...session,
        events: (session.events || []).slice(-120),
        messages: (session.messages || []).slice(-30).map((message) => ({
          ...message,
          content: String(message.content || "").slice(0, 120000),
        })),
        sources: (session.sources || []).slice(0, 30).map((source) => ({
          ...source,
          title: String(source.title || "").slice(0, 240),
          summary: String(source.summary || "").slice(0, 420),
        })),
        dataProfiles: (session.dataProfiles || []).slice(0, 8).map(compactDataProfile),
        crossFileSummary: compactCrossFileSummary(session.crossFileSummary),
        analysisHistory: compactAnalysisHistory(session.analysisHistory),
        analysisHistoryTrend: compactHistoryTrend(session.analysisHistoryTrend),
        analysisConfig: compactAnalysisConfig(session.analysisConfig),
        analysisDateFrom: String(session.analysisDateFrom || "").slice(0, 10),
        analysisDateTo: String(session.analysisDateTo || "").slice(0, 10),
      }));
      localStorage.setItem(STORAGE_KEY, JSON.stringify(cleaned));
    } catch (error) {
      console.warn("Failed to persist sessions", error);
    }
  }

  function createSession(id = makeId()) {
    return {
      id,
      title: "新建研究任务",
      query: "",
      outputFormat: "answer",
      status: "ready",
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
      messages: [],
      events: [],
      files: [],
      sources: [],
      dataProfiles: [],
      crossFileSummary: null,
      analysisHistory: [],
      analysisHistoryTrend: [],
      analysisConfig: compactAnalysisConfig(null),
      analysisDateFrom: "",
      analysisDateTo: "",
      progress: 0,
      currentStep: "可以开始新的研究",
    };
  }

  function getCurrentSession() {
    return state.sessions.find((item) => item.id === state.currentId) || null;
  }

  function ensureCurrentSession() {
    let session = getCurrentSession();
    if (!session) {
      session = createSession(state.currentId || makeId());
      state.currentId = session.id;
      state.sessions.unshift(session);
    }
    return session;
  }

  function moveSessionToTop(session) {
    state.sessions = [session, ...state.sessions.filter((item) => item.id !== session.id)].slice(0, MAX_SESSIONS);
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  function inlineMarkdown(value) {
    return value
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\*([^*]+)\*/g, "<em>$1</em>")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>')
      .replace(/(^|\s)(https?:\/\/[^\s<]+)/g, '$1<a href="$2" target="_blank" rel="noreferrer">$2</a>');
  }

  function renderMarkdown(source) {
    const lines = escapeHtml(source).replace(/\r/g, "").split("\n");
    const output = [];
    let paragraph = [];
    let listType = null;
    let inCode = false;
    let codeLines = [];

    const flushParagraph = () => {
      if (!paragraph.length) return;
      output.push(`<p>${inlineMarkdown(paragraph.join("<br>"))}</p>`);
      paragraph = [];
    };
    const closeList = () => {
      if (listType) output.push(`</${listType}>`);
      listType = null;
    };

    for (const line of lines) {
      if (line.trim().startsWith("```")) {
        flushParagraph();
        closeList();
        if (inCode) {
          output.push(`<pre><code>${codeLines.join("\n")}</code></pre>`);
          codeLines = [];
          inCode = false;
        } else {
          inCode = true;
        }
        continue;
      }
      if (inCode) {
        codeLines.push(line);
        continue;
      }
      if (!line.trim()) {
        flushParagraph();
        closeList();
        continue;
      }
      const heading = line.match(/^(#{1,3})\s+(.+)$/);
      if (heading) {
        flushParagraph();
        closeList();
        const level = heading[1].length;
        output.push(`<h${level}>${inlineMarkdown(heading[2])}</h${level}>`);
        continue;
      }
      const unordered = line.match(/^[-*]\s+(.+)$/);
      const ordered = line.match(/^\d+[.)]\s+(.+)$/);
      if (unordered || ordered) {
        flushParagraph();
        const wanted = ordered ? "ol" : "ul";
        if (listType !== wanted) {
          closeList();
          listType = wanted;
          output.push(`<${wanted}>`);
        }
        output.push(`<li>${inlineMarkdown((unordered || ordered)[1])}</li>`);
        continue;
      }
      const quote = line.match(/^&gt;\s?(.*)$/);
      if (quote) {
        flushParagraph();
        closeList();
        output.push(`<blockquote>${inlineMarkdown(quote[1])}</blockquote>`);
        continue;
      }
      if (/^---+$/.test(line.trim())) {
        flushParagraph();
        closeList();
        output.push("<hr>");
        continue;
      }
      paragraph.push(line);
    }
    flushParagraph();
    closeList();
    if (inCode) output.push(`<pre><code>${codeLines.join("\n")}</code></pre>`);
    return output.join("");
  }

  function formatTime(value) {
    const date = value ? new Date(value) : new Date();
    if (Number.isNaN(date.getTime())) return "刚刚";
    return date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
  }

  function formatRelative(value) {
    const date = new Date(value || Date.now());
    const diff = Date.now() - date.getTime();
    if (diff < 60_000) return "刚刚";
    if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`;
    if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`;
    return date.toLocaleDateString("zh-CN", { month: "numeric", day: "numeric" });
  }

  function formatSize(bytes) {
    const size = Number(bytes || 0);
    if (size < 1024) return `${size} B`;
    if (size < 1024 ** 2) return `${(size / 1024).toFixed(1)} KB`;
    return `${(size / 1024 ** 2).toFixed(1)} MB`;
  }

  function safeExternalUrl(value) {
    try {
      const url = new URL(String(value || ""));
      return ["http:", "https:"].includes(url.protocol) ? url.href : "";
    } catch {
      return "";
    }
  }

  function sourceDomain(source) {
    const safeUrl = safeExternalUrl(source?.url);
    if (!safeUrl) return "网页来源";
    return new URL(safeUrl).hostname.replace(/^www\./i, "") || "网页来源";
  }

  function mergeSources(existing = [], incoming = []) {
    const merged = [];
    const seen = new Set();
    for (const source of [...existing, ...incoming]) {
      const url = safeExternalUrl(source?.url);
      if (!url) continue;
      const key = url.replace(/\/$/, "").toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      merged.push({ ...source, url, domain: source?.domain || sourceDomain({ url }) });
      if (merged.length >= 30) break;
    }
    return merged;
  }

  function sourceMeta(source) {
    const meta = [source?.provider || "联网检索", sourceDomain(source)];
    if (source?.published_at) meta.push(`发布时间 ${source.published_at}`);
    const score = Number(source?.score);
    if (Number.isFinite(score)) meta.push(`匹配度 ${Math.round(Math.max(0, Math.min(score, 1)) * 100)}%`);
    return meta;
  }

  function statusLabel(status) {
    return {
      ready: "就绪",
      uploading: "上传中",
      running: "处理中",
      completed: "已完成",
      failed: "失败",
      cancelled: "已停止",
    }[status] || "就绪";
  }

  function toast(message, type = "") {
    const node = document.createElement("div");
    node.className = `toast ${type}`.trim();
    node.textContent = message;
    elements.toastStack.appendChild(node);
    window.setTimeout(() => node.remove(), 3600);
  }

  function renderHistory() {
    if (!state.sessions.length) {
      elements.historyList.innerHTML = '<div class="history-empty">还没有历史会话<br>完成一次任务后会自动保存</div>';
      return;
    }
    elements.historyList.innerHTML = state.sessions.map((session) => `
      <button class="history-item ${session.id === state.currentId ? "active" : ""}" data-session-id="${escapeHtml(session.id)}" type="button">
        <span class="history-title">${escapeHtml(session.title || "未命名会话")}</span>
        <span class="history-meta"><i class="${session.status === "running" ? "running" : ""}"></i>${statusLabel(session.status)} · ${formatRelative(session.updatedAt)}</span>
        <span class="history-remove" data-remove-id="${escapeHtml(session.id)}" title="删除本地记录">×</span>
      </button>
    `).join("");
  }

  function renderMessages(session) {
    const messages = session?.messages || [];
    const hasMessages = messages.length > 0;
    elements.emptyState.hidden = hasMessages;
    elements.messageList.classList.toggle("visible", hasMessages);
    if (!hasMessages) {
      elements.messageList.innerHTML = "";
      return;
    }

    elements.messageList.innerHTML = messages.map((message) => {
      const role = message.role === "user" ? "user" : "assistant";
      const attachments = (message.attachments || []).length
        ? `<div class="message-attachments">${message.attachments.map((name) => `<span class="message-file">${escapeHtml(name)}</span>`).join("")}</div>`
        : "";
      const content = role === "assistant" ? renderMarkdown(message.content) : `<p>${escapeHtml(message.content).replace(/\n/g, "<br>")}</p>`;
      return `<article class="message ${role}" data-message-id="${escapeHtml(message.id)}">
        <div class="message-avatar">${role === "user" ? "你" : "AI"}</div>
        <div class="message-body">
          <div class="message-meta"><strong>${role === "user" ? "你" : "Insight Agent"}</strong><span>${formatTime(message.timestamp)}</span></div>
          <div class="message-content">${content}</div>${attachments}
        </div>
      </article>`;
    }).join("");

    if (session.status === "running" || session.status === "uploading") {
      elements.messageList.insertAdjacentHTML("beforeend", `
        <article class="message assistant" id="thinkingMessage">
          <div class="message-avatar">AI</div>
          <div class="message-body"><div class="message-meta"><strong>Insight Agent</strong><span>正在工作</span></div>
          <div class="thinking-card"><span class="thinking-dots"><i></i><i></i><i></i></span><span>${escapeHtml(session.currentStep || "正在理解你的问题…")}</span></div></div>
        </article>`);
    }
    requestAnimationFrame(() => { elements.chatPanel.scrollTop = elements.chatPanel.scrollHeight; });
  }

  function eventVisual(eventName) {
    if (eventName === "task_result") return { icon: "✓", cls: "success", title: "任务完成" };
    if (eventName === "error") return { icon: "!", cls: "error", title: "发生错误" };
    if (eventName === "cancelled") return { icon: "■", cls: "error", title: "任务已停止" };
    if (eventName === "assistant_call") return { icon: "AI", cls: "running", title: "调用专业助手" };
    if (eventName === "tool_start") return { icon: "↗", cls: "running", title: "执行工具" };
    if (eventName === "sources_found") return { icon: "⌘", cls: "success", title: "收集研究来源" };
    if (eventName === "session_created") return { icon: "⌂", cls: "running", title: "创建工作区" };
    return { icon: "·", cls: "running", title: "处理任务" };
  }

  function renderTimeline(session) {
    const events = session?.events || [];
    elements.eventCount.textContent = `${events.length} 条`;
    if (!events.length) {
      elements.timeline.innerHTML = '<div class="timeline-empty">任务开始后，这里会实时显示搜索、分析和生成过程。</div>';
      return;
    }
    elements.timeline.innerHTML = events.slice(-30).map((event) => {
      const visual = eventVisual(event.event);
      return `<div class="timeline-item ${visual.cls}"><span class="timeline-dot">${visual.icon}</span><div class="timeline-copy"><strong>${escapeHtml(visual.title)}</strong><span title="${escapeHtml(event.message || "")}">${escapeHtml(event.message || "")}</span></div></div>`;
    }).join("");
  }

  function sourceCardMarkup(source) {
    const url = safeExternalUrl(source?.url);
    if (!url) return "";
    const domain = sourceDomain(source);
    const title = String(source?.title || domain || url).trim() || domain;
    const summary = String(source?.summary || "暂无可展示的来源摘要。").trim();
    const mark = escapeHtml(domain.slice(0, 1).toUpperCase() || "W");
    return `<article class="source-card">
      <div class="source-card-head">
        <span class="source-mark" aria-hidden="true">${mark}</span>
        <div class="source-copy">
          <a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" title="打开原始来源">${escapeHtml(title)}</a>
          <span>${escapeHtml(sourceMeta(source).join(" · "))}</span>
        </div>
        <a class="source-open" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" aria-label="在新窗口打开 ${escapeHtml(title)}" title="打开原始来源">↗</a>
      </div>
      <p>${escapeHtml(summary)}</p>
    </article>`;
  }

  function renderSources(session) {
    const sources = mergeSources([], Array.isArray(session?.sources) ? session.sources : []);
    elements.sourceCount.textContent = `${sources.length} 条`;
    if (!sources.length) {
      elements.sourceList.innerHTML = '<div class="sources-empty"><span>◌</span><p>联网检索后，真实来源会出现在这里</p></div>';
      return;
    }

    const visible = sources.slice(0, 10);
    const hidden = sources.slice(10);
    const more = hidden.length
      ? `<details class="source-more"><summary>展开其余 ${hidden.length} 条来源</summary><div class="source-list source-list-nested">${hidden.map(sourceCardMarkup).join("")}</div></details>`
      : "";
    elements.sourceList.innerHTML = `${visible.map(sourceCardMarkup).join("")}${more}`;
  }

  function formatDataNumber(value, maximumFractionDigits = 0) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "--";
    return new Intl.NumberFormat("zh-CN", { maximumFractionDigits }).format(number);
  }

  function dataMetric(label, value, tone = "") {
    return `<div class="data-metric ${tone}"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value)}</strong></div>`;
  }

  function confidenceMarkup(confidence, compact = false) {
    const score = Number(confidence?.score);
    const level = String(confidence?.level || "--");
    const tone = level === "高" ? "high" : level === "中" ? "medium" : "low";
    const percent = Number.isFinite(score) ? Math.round(score * 100) : 0;
    const reasons = Array.isArray(confidence?.reasons) ? confidence.reasons : [];
    return `<div class="data-confidence ${tone} ${compact ? "compact" : ""}"><div><span>分析可信度</span><strong>${escapeHtml(level)} · ${percent}%</strong></div><i><b style="width:${percent}%"></b></i>${!compact && reasons.length ? `<p>${escapeHtml(reasons.join("；"))}</p>` : ""}</div>`;
  }

  function analysisBarRow(label, value, maxValue, meta = "") {
    const numericValue = Number(value || 0);
    const width = Math.max(3, Math.round((Math.abs(numericValue) / Math.max(1, maxValue)) * 100));
    const tone = numericValue > 0 ? "positive" : numericValue < 0 ? "negative" : "neutral";
    const sign = numericValue > 0 ? "+" : "";
    return '<div class="data-analysis-row"><div><strong title="' + escapeHtml(label) + '">' + escapeHtml(label) + '</strong><span>' + escapeHtml(meta) + '</span></div><i><b class="' + tone + '" style="width:' + width + '%"></b></i><em>' + sign + formatDataNumber(numericValue, 2) + '</em></div>';
  }

  function queryAnalysisMarkup(analysis) {
    if (!analysis) return "";
    const filters = Array.isArray(analysis.filters) ? analysis.filters : [];
    const filterText = filters.length ? filters.map((item) => item.label || "筛选条件").join(" · ") : "未识别具体筛选，基于全量数据";
    const matchedRows = Number(analysis.matched_rows || 0);
    const totalRows = Number(analysis.total_rows || 0);
    const summary = analysis.filtered_profile?.business_summary || {};
    const refundRate = Number(summary.refund_rate);
    const groups = Array.isArray(analysis.comparison_groups) ? analysis.comparison_groups : [];
    const groupMarkup = groups.length
      ? `<div class="data-subsection"><h4>商品对比 <span>按商品独立统计</span></h4><div class="data-compare-table"><div class="data-compare-row head"><span>商品</span><span>订单</span><span>销售额</span><span>客单价</span><span>退款率</span></div>${groups.map((group) => {
          const groupSummary = group.business_summary || {};
          const groupRefundRate = Number(groupSummary.refund_rate);
          return `<div class="data-compare-row"><strong title="${escapeHtml(group.label || "分组")}">${escapeHtml(group.label || "分组")}</strong><span>${formatDataNumber(groupSummary.order_count)}</span><span>${formatDataNumber(groupSummary.sales_amount, 2)}</span><span>${formatDataNumber(groupSummary.average_order_value, 2)}</span><span>${Number.isFinite(groupRefundRate) ? `${(groupRefundRate * 100).toFixed(1)}%` : "--"}</span></div>`;
        }).join("")}</div></div>`
      : "";
    const contributions = Array.isArray(analysis.product_contributions) ? analysis.product_contributions : [];
    const maxContribution = Math.max(1, ...contributions.map((item) => Math.abs(Number(item.sales_amount || 0))));
    const contributionMarkup = contributions.length
      ? '<div class="data-subsection"><h4>商品销售贡献 <span>' + escapeHtml(analysis.contribution_basis || "当前数据") + '</span></h4><div class="data-analysis-bars">' + contributions.map((item) => analysisBarRow(item.product || "未知商品", item.sales_amount, maxContribution, ((Number(item.sales_share || 0) * 100).toFixed(1) + "% · " + formatDataNumber(item.order_count) + " 单"))).join("") + '</div></div>'
      : "";
    const waterfall = analysis.product_change_waterfall;
    const waterfallItems = Array.isArray(waterfall?.items) ? waterfall.items : [];
    const maxWaterfall = Math.max(1, ...waterfallItems.map((item) => Math.abs(Number(item.sales_change || 0))));
    const waterfallMarkup = waterfallItems.length
      ? '<div class="data-subsection"><h4>商品销售变化 <span>' + escapeHtml(analysis.waterfall_basis || "趋势证据") + '</span></h4><div class="data-analysis-summary"><strong>' + escapeHtml(waterfall.previous_month || "上期") + ' → ' + escapeHtml(waterfall.current_month || "本期") + '</strong><span>合计 ' + (Number(waterfall.sales_change || 0) > 0 ? "+" : "") + formatDataNumber(waterfall.sales_change, 2) + '</span></div><div class="data-analysis-bars waterfall">' + waterfallItems.map((item) => analysisBarRow(item.product || "未知商品", item.sales_change, maxWaterfall, formatDataNumber(item.previous_sales, 2) + " → " + formatDataNumber(item.current_sales, 2))).join("") + '</div><p class="data-analysis-note">主要变化商品：' + escapeHtml(waterfall.main_driver || "--") + '。' + escapeHtml(waterfall.caveat || "") + '</p></div>'
      : "";
    const decomposition = analysis.sales_change_decomposition;
    let decompositionMarkup = "";
    if (decomposition) {
      const orderValue = Number(decomposition.order_count_contribution || 0);
      const averageValue = Number(decomposition.average_order_value_contribution || 0);
      const maxValue = Math.max(1, Math.abs(orderValue), Math.abs(averageValue));
      const contributionRow = (label, value) => {
        const width = Math.max(4, Math.round((Math.abs(value) / maxValue) * 100));
        const tone = value > 0 ? "positive" : value < 0 ? "negative" : "neutral";
        const sign = value > 0 ? "+" : "";
        return `<div class="data-contribution-row"><span>${escapeHtml(label)}</span><i><b class="${tone}" style="width:${width}%"></b></i><strong>${sign}${formatDataNumber(value, 2)}</strong></div>`;
      };
      decompositionMarkup = `<div class="data-subsection"><h4>销售额变化拆解 <span>${escapeHtml(analysis.decomposition_basis || "确定性计算")}</span></h4><div class="data-decomposition"><div class="data-decomposition-head"><strong>${escapeHtml(decomposition.previous_month || "上期")} → ${escapeHtml(decomposition.current_month || "本期")}</strong><span>销售额变化 ${Number(decomposition.sales_change) > 0 ? "+" : ""}${formatDataNumber(decomposition.sales_change, 2)}</span></div>${contributionRow("订单量贡献", orderValue)}${contributionRow("客单价贡献", averageValue)}<p>主要变化来自${escapeHtml(decomposition.main_driver || "共同影响")}。${escapeHtml(decomposition.caveat || "")}</p></div></div>`;
    }
    const exportMarkup = '<div class="data-export-actions"><button type="button" data-analysis-export="markdown">导出 Markdown</button><button type="button" data-analysis-export="pdf">导出 PDF</button></div>';
    return `<section class="data-query-analysis"><div class="data-query-head"><div><span>本次问题分析</span><strong title="${escapeHtml(analysis.query || "")}">${escapeHtml(analysis.query || "当前问题")}</strong></div>${confidenceMarkup(analysis.analysis_confidence, true)}</div><div class="data-filter-evidence"><span>筛选依据</span><strong>${escapeHtml(filterText)}</strong><em>匹配 ${formatDataNumber(matchedRows)} / ${formatDataNumber(totalRows)} 行</em></div><div class="data-metric-grid query">${dataMetric("筛选订单", formatDataNumber(summary.order_count))}${dataMetric("筛选销售额", formatDataNumber(summary.sales_amount, 2), "primary")}${dataMetric("筛选客单价", formatDataNumber(summary.average_order_value, 2))}${dataMetric("筛选退款率", Number.isFinite(refundRate) ? `${(refundRate * 100).toFixed(1)}%` : "--", refundRate > 0.1 ? "warning" : "")}</div>${groupMarkup}${contributionMarkup}${waterfallMarkup}${decompositionMarkup}${confidenceMarkup(analysis.analysis_confidence)}${exportMarkup}</section>`;
  }

  function formatHistoryDate(value) {
    const date = new Date(value || "");
    if (Number.isNaN(date.getTime())) return "时间未知";
    return new Intl.DateTimeFormat("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    }).format(date);
  }

  function crossFileSummaryMarkup(session) {
    const summary = session?.crossFileSummary;
    if (!summary) return "";
    const totals = summary.totals || {};
    const stores = Array.isArray(summary.stores) ? summary.stores : [];
    const anomalies = Array.isArray(summary.anomalies) ? summary.anomalies : [];
    const history = Array.isArray(session?.analysisHistory) ? session.analysisHistory : [];
    const trend = Array.isArray(session?.analysisHistoryTrend) ? session.analysisHistoryTrend : [];
    const quality = summary.quality || {};
    const deduplication = summary.deduplication || {};
    const refundRate = Number(totals.refund_rate);
    const maxSales = Math.max(1, ...stores.map((store) => Number(store.sales_amount || 0)));
    const storeMarkup = stores.length > 1
      ? `<div class="data-subsection cross-store-section"><h4>文件 / 店铺对比 <span>${stores.length} 组数据</span></h4><div class="cross-store-list">${stores.map((store) => {
          const sales = Number(store.sales_amount || 0);
          const width = Math.max(3, Math.round((Math.abs(sales) / maxSales) * 100));
          const storeRefundRate = Number(store.refund_rate);
          return `<div class="cross-store-row"><div><strong title="${escapeHtml(store.name || store.file_name || "未命名文件")}">${escapeHtml(store.name || store.file_name || "未命名文件")}</strong><span>${formatDataNumber(store.order_count)} 单 · ${Number.isFinite(storeRefundRate) ? `${(storeRefundRate * 100).toFixed(1)}% 退款` : "退款未知"}</span></div><i><b style="width:${width}%"></b></i><em>${formatDataNumber(sales, 2)}</em></div>`;
        }).join("")}</div></div>`
      : "";
    const anomalyMarkup = anomalies.length
      ? `<div class="data-subsection"><h4>异常提醒 <span>${anomalies.length} 条</span></h4><div class="analysis-alert-list">${anomalies.map((item) => `<article class="analysis-alert ${escapeHtml(item.severity || "warning")}"><span>${item.severity === "critical" ? "!" : "△"}</span><div><strong>${escapeHtml(item.title || "经营提醒")}</strong><p>${escapeHtml(item.detail || "")}</p></div></article>`).join("")}</div></div>`
      : '<div class="analysis-clear-state"><span>✓</span><p>当前统计口径未发现达到阈值的经营异常</p></div>';
    const qualityTone = Number(quality.average_score || 0) >= 90 ? "good" : Number(quality.average_score || 0) >= 70 ? "medium" : "risk";
    const qualityMarkup = `<div class="analysis-quality ${qualityTone}"><div><span>数据质量</span><strong>${formatDataNumber(quality.average_score, 1)} / 100</strong></div><p>${formatDataNumber(quality.issue_count)} 项问题 · 移除 ${formatDataNumber(deduplication.removed_rows)} 行重复数据${Number(deduplication.cross_file_removed_orders || 0) ? ` · 跨文件去重 ${formatDataNumber(deduplication.cross_file_removed_orders)} 单` : ""}</p></div>`;
    const trendMax = Math.max(1, ...trend.map((item) => Number(item.sales_amount || 0)));
    const trendMarkup = trend.length > 1
      ? `<div class="data-subsection"><h4>历史趋势 <span>最近 ${trend.length} 版</span></h4><div class="history-trend-chart">${trend.map((item) => `<div title="${escapeHtml(formatHistoryDate(item.created_at))} · 销售额 ${formatDataNumber(item.sales_amount, 2)}"><i style="height:${Math.max(8, Math.round(Number(item.sales_amount || 0) / trendMax * 100))}%"></i><span>${escapeHtml(formatHistoryDate(item.created_at).slice(0, 5))}</span></div>`).join("")}</div></div>`
      : "";
    const recentHistory = history.slice(-5).reverse();
    const historyMarkup = recentHistory.length
      ? `<div class="data-subsection"><h4>报告历史 <span>最近 ${recentHistory.length} 版</span></h4><div class="analysis-history-list">${recentHistory.map((item) => {
          const currentIndex = history.indexOf(item);
          const previous = currentIndex > 0 ? history[currentIndex - 1] : null;
          const salesChange = previous ? Number(item.totals?.sales_amount || 0) - Number(previous.totals?.sales_amount || 0) : null;
          const orderChange = previous ? Number(item.totals?.order_count || 0) - Number(previous.totals?.order_count || 0) : null;
          const compareText = previous ? `销售额 ${salesChange >= 0 ? "+" : ""}${formatDataNumber(salesChange, 2)} · 订单 ${orderChange >= 0 ? "+" : ""}${formatDataNumber(orderChange)}` : "首个报告版本";
          return `<article class="analysis-history-item"><div><strong>${formatHistoryDate(item.created_at)}</strong><span>${escapeHtml(String(item.output_format || "markdown").toUpperCase())}<button type="button" data-history-delete="${escapeHtml(item.id)}" title="删除此版本">×</button></span></div><p title="${escapeHtml(item.query || "")}">${escapeHtml(String(item.query || "分析报告").split("\n")[0])}</p><em class="${salesChange == null ? "neutral" : salesChange >= 0 ? "positive" : "negative"}">${escapeHtml(compareText)}</em></article>`;
        }).join("")}</div></div>`
      : "";
    return `<article class="cross-file-summary"><div class="cross-file-head"><div><span>经营汇总</span><strong>${stores.length > 1 ? "多文件 / 多店铺总览" : "当前数据总览"}</strong></div><i>${formatDataNumber(summary.file_count || stores.length)} FILES</i></div><div class="data-metric-grid summary">${dataMetric("总订单", formatDataNumber(totals.order_count))}${dataMetric("总销售额", formatDataNumber(totals.sales_amount, 2), "primary")}${dataMetric("汇总客单价", formatDataNumber(totals.average_order_value, 2))}${dataMetric("总退款率", Number.isFinite(refundRate) ? `${(refundRate * 100).toFixed(1)}%` : "--", refundRate >= 0.1 ? "warning" : "")}</div>${qualityMarkup}${storeMarkup}${anomalyMarkup}${trendMarkup}${historyMarkup}</article>`;
  }
  function renderDataProfiles(session) {
    if (elements.analysisDateFrom) elements.analysisDateFrom.value = session?.analysisDateFrom || "";
    if (elements.analysisDateTo) elements.analysisDateTo.value = session?.analysisDateTo || "";
    const activeConfig = compactAnalysisConfig(session?.analysisConfig);
    if (elements.analysisDedupStrategy) elements.analysisDedupStrategy.value = activeConfig.dedup_strategy;
    if (elements.refundWarningThreshold) elements.refundWarningThreshold.value = Math.round(activeConfig.refund_warning * 100);
    if (elements.refundCriticalThreshold) elements.refundCriticalThreshold.value = Math.round(activeConfig.refund_critical * 100);
    if (elements.storeGapThreshold) elements.storeGapThreshold.value = Math.round(activeConfig.store_gap_ratio * 100);
    const profiles = Array.isArray(session?.dataProfiles) ? session.dataProfiles : [];
    elements.dataProfileCount.textContent = `${profiles.length} 个文件`;
    if (!profiles.length) {
      elements.dataProfileList.innerHTML = '<div class="data-empty"><span>▦</span><p>上传订单 CSV 或 Excel 后，这里会自动显示经营指标</p></div>';
      return;
    }

    const profileMarkup = profiles.map((profile) => {
      const fileName = profile.file_name || "数据文件";
      if (profile.error) {
        return `<article class="data-profile-card error"><div class="data-profile-head"><div><strong title="${escapeHtml(fileName)}">${escapeHtml(fileName)}</strong><span>数据读取失败</span></div><i>!</i></div><p class="data-error">${escapeHtml(profile.error)}</p></article>`;
      }

      const summary = profile.business_summary || {};
      const refundRate = Number(summary.refund_rate);
      const rowLabel = profile.truncated ? `${formatDataNumber(profile.profiled_rows)}+ 行` : `${formatDataNumber(profile.row_count ?? profile.profiled_rows)} 行`;
      const sheetLabel = profile.sheet_name ? ` · ${profile.sheet_name}` : "";
      const fields = Object.values(profile.detected_fields || {}).slice(0, 6);
      const fieldMarkup = fields.length
        ? `<div class="data-tags">${fields.map((field) => `<span title="原字段：${escapeHtml(field.column || "")}">${escapeHtml(field.label || field.column || "字段")}</span>`).join("")}</div>`
        : '<p class="data-muted">暂未识别出常见订单字段</p>';
      const quality = profile.data_quality || {};
      const deduplication = profile.deduplication || {};
      const qualityTone = Number(quality.score || 0) >= 90 ? "good" : Number(quality.score || 0) >= 70 ? "medium" : "risk";
      const qualityIssues = Array.isArray(quality.issues) ? quality.issues.slice(0, 6) : [];
      const qualityMarkup = `<div class="file-quality ${qualityTone}"><div><span>数据质量</span><strong>${formatDataNumber(quality.score)} / 100 · ${escapeHtml(quality.level || "待检查")}</strong></div><p>${formatDataNumber(qualityIssues.length)} 项问题 · ${escapeHtml(deduplication.label || "未设置去重")} · 移除 ${formatDataNumber(deduplication.removed_rows)} 行</p>${qualityIssues.length ? `<ul>${qualityIssues.map((item) => `<li class="${escapeHtml(item.severity || "warning")}">${escapeHtml(item.title || "数据问题")}</li>`).join("")}</ul>` : ""}</div>`;
      const mappingFields = [["order_id", "订单编号"], ["order_time", "订单时间"], ["sales_amount", "销售金额"], ["refund_amount", "退款金额"], ["product_name", "商品名称"], ["store_name", "店铺名称"]];
      const availableColumns = Array.isArray(profile.available_columns) ? profile.available_columns : [];
      const mappingMarkup = `<details class="field-mapping-editor"><summary>字段映射 <span>核对 ${mappingFields.length} 项</span></summary><div class="field-mapping-grid">${mappingFields.map(([field, label]) => {
        const selected = profile.detected_fields?.[field]?.column || "";
        return `<label><span>${label}</span><select data-field-map="${field}" data-file-name="${escapeHtml(fileName)}"><option value="">未指定</option>${availableColumns.map((column) => `<option value="${escapeHtml(column)}" ${column === selected ? "selected" : ""}>${escapeHtml(column)}</option>`).join("")}</select></label>`;
      }).join("")}</div><button type="button" class="field-mapping-save" data-save-field-mapping="${escapeHtml(fileName)}">保存字段映射</button></details>`;

      const dateRange = summary.date_start || summary.date_end
        ? `<div class="data-range"><span>数据时间</span><strong>${escapeHtml(String(summary.date_start || "--").slice(0, 10))} 至 ${escapeHtml(String(summary.date_end || "--").slice(0, 10))}</strong></div>`
        : "";

      const trend = (profile.monthly_trend || []).slice(-6);
      const trendMax = Math.max(1, ...trend.map((item) => Number(item.sales_amount ?? item.order_count ?? 0)));
      const trendMarkup = trend.length
        ? `<div class="data-subsection"><h4>近月趋势</h4><div class="data-trend">${trend.map((item) => {
          const value = Number(item.sales_amount ?? item.order_count ?? 0);
          const width = Math.max(5, Math.round((value / trendMax) * 100));
          return `<div><span>${escapeHtml(item.month || "--")}</span><i><b style="width:${width}%"></b></i><strong>${formatDataNumber(value, 2)}</strong></div>`;
        }).join("")}</div></div>`
        : "";

      const products = (profile.top_products || []).slice(0, 3);
      const productsMarkup = products.length
        ? `<div class="data-subsection"><h4>商品排行</h4><ol class="data-ranking">${products.map((item) => `<li><span>${escapeHtml(item.product || "未命名商品")}</span><strong>${formatDataNumber(item.sales_amount ?? item.row_count, 2)}</strong></li>`).join("")}</ol></div>`
        : "";
      const insightData = profile.business_insights || {};
      const insights = (insightData.insights || []).slice(0, 5);
      const insightIcon = { positive: "↑", warning: "!", critical: "!", info: "i" };
      const insightsMarkup = insights.length
        ? `<div class="data-subsection"><h4>经营洞察</h4><div class="data-insights">${insights.map((insight) => {
          const severity = ["positive", "warning", "critical", "info"].includes(insight.severity) ? insight.severity : "info";
          return `<article class="data-insight ${severity}"><span>${insightIcon[severity]}</span><div><strong>${escapeHtml(insight.title || "经营信号")}</strong><p>${escapeHtml(insight.detail || "")}</p></div></article>`;
        }).join("")}</div></div>`
        : "";
      const questions = (insightData.suggested_questions || []).slice(0, 3);
      const questionsMarkup = questions.length
        ? `<div class="data-subsection"><h4>可以继续问</h4><div class="data-questions">${questions.map((question) => `<button type="button" data-profile-question="${encodeURIComponent(question)}">${escapeHtml(question)}</button>`).join("")}</div></div>`
        : "";
      const warnings = (profile.warnings || []).slice(0, 3);
      const warningsMarkup = warnings.length
        ? `<div class="data-warnings">${warnings.map((warning) => `<p>${escapeHtml(warning)}</p>`).join("")}</div>`
        : "";
      const fullConfidenceMarkup = confidenceMarkup(profile.analysis_confidence);
      const currentQueryMarkup = queryAnalysisMarkup(profile.query_analysis);

      return `<article class="data-profile-card">
        <div class="data-profile-head"><div><strong title="${escapeHtml(fileName)}">${escapeHtml(fileName)}</strong><span>${rowLabel} · ${formatDataNumber(profile.column_count)} 个字段${escapeHtml(sheetLabel)}</span></div><i>${escapeHtml((profile.extension || "data").replace(".", "").slice(0, 4))}</i></div>
        <div class="data-metric-grid">
          ${dataMetric("订单数", formatDataNumber(summary.order_count))}
          ${dataMetric("销售金额", formatDataNumber(summary.sales_amount, 2), "primary")}
          ${dataMetric("客单价", formatDataNumber(summary.average_order_value, 2))}
          ${dataMetric("退款率", Number.isFinite(refundRate) ? `${(refundRate * 100).toFixed(1)}%` : "--", refundRate > 0.1 ? "warning" : "")}
        </div>
        ${dateRange}
        ${qualityMarkup}
        ${mappingMarkup}
        ${currentQueryMarkup}
        ${insightsMarkup}
        ${fullConfidenceMarkup}
        <div class="data-subsection"><h4>已识别字段</h4>${fieldMarkup}</div>
        ${trendMarkup}${productsMarkup}${questionsMarkup}${warningsMarkup}
      </article>`;
    }).join("");
    elements.dataProfileList.innerHTML = crossFileSummaryMarkup(session) + profileMarkup;
  }

  function renderFiles(session) {
    const files = session?.files || [];
    if (!files.length) {
      elements.fileList.innerHTML = '<div class="files-empty"><span>⌁</span><p>生成的报告会出现在这里</p></div>';
      return;
    }
    elements.fileList.innerHTML = files.map((file, index) => {
      const ext = (file.name.split(".").pop() || "file").slice(0, 4);
      return `<div class="file-card"><span class="file-icon">${escapeHtml(ext)}</span><div class="file-copy"><strong title="${escapeHtml(file.name)}">${escapeHtml(file.name)}</strong><span>${formatSize(file.size)}</span></div><button class="file-download" data-file-index="${index}" type="button" title="下载文件">↓</button></div>`;
    }).join("");
  }

  function renderProgress(session) {
    const progress = Math.max(0, Math.min(100, Number(session?.progress || 0)));
    elements.progressBar.style.width = `${progress}%`;
    elements.progressPercent.textContent = `${progress}%`;
    elements.progressLabel.textContent = session?.status === "running" ? "任务处理中" : statusLabel(session?.status || "ready");
    elements.currentStep.textContent = session?.currentStep || "可以开始新的研究";
    elements.stepIcon.textContent = session?.status === "failed" ? "!" : session?.status === "running" ? "↻" : "✓";
  }

  function renderCurrent() {
    const session = getCurrentSession();
    elements.conversationTitle.textContent = session?.title || "新建研究任务";
    elements.conversationSubtitle.textContent = session?.query ? `任务编号 ${session.id.slice(0, 8)} · ${formatRelative(session.updatedAt)}` : "输入问题，智能体会搜索、分析并整理结果";
    const status = session?.status || "ready";
    elements.workspace?.classList.toggle("is-empty", !(session?.messages?.length));
    elements.taskStatus.className = `status-badge ${status}`;
    elements.taskStatus.textContent = statusLabel(status);
    elements.stopButton.disabled = status !== "running" && status !== "uploading";
    elements.retryButton.disabled = !session?.query || status === "running" || status === "uploading";
    elements.sendButton.disabled = status === "running" || status === "uploading";
    if (session?.outputFormat) elements.outputFormat.value = session.outputFormat;
    renderMessages(session);
    renderTimeline(session);
    renderDataProfiles(session);
    renderSources(session);
    renderFiles(session);
    renderProgress(session);
    renderHistory();
  }

  function setSocketState(online, text = online ? "实时连接" : "未连接") {
    elements.socketState.classList.toggle("online", online);
    elements.socketState.lastChild.textContent = text;
  }

  function updateServiceState(online) {
    state.serviceOnline = online;
    elements.serviceDot.className = `state-dot ${online ? "online" : "offline"}`;
    elements.serviceLabel.textContent = online ? "本地服务正常" : "服务未连接";
    elements.serviceHint.textContent = online ? "API 与智能体已就绪" : "请先启动 server.py";
  }

  async function checkHealth() {
    try {
      const response = await fetch("/api/health", { cache: "no-store" });
      updateServiceState(response.ok);
    } catch {
      updateServiceState(false);
    }
  }

  function closeSocket() {
    clearInterval(state.pingTimer);
    clearTimeout(state.reconnectTimer);
    state.pingTimer = null;
    state.reconnectTimer = null;
    if (state.socket) {
      state.socket.onclose = null;
      state.socket.close();
    }
    state.socket = null;
    state.socketThreadId = null;
    setSocketState(false);
  }

  function connectSocket(threadId) {
    if (state.socket && state.socketThreadId === threadId && state.socket.readyState === WebSocket.OPEN) {
      return Promise.resolve(true);
    }
    closeSocket();
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(`${protocol}//${location.host}/ws/${encodeURIComponent(threadId)}`);
    state.socket = socket;
    state.socketThreadId = threadId;
    setSocketState(false, "连接中");

    return new Promise((resolve) => {
      let settled = false;
      const finish = (value) => {
        if (!settled) { settled = true; resolve(value); }
      };
      const timeout = window.setTimeout(() => finish(false), 3500);

      socket.onopen = () => {
        clearTimeout(timeout);
        setSocketState(true);
        state.pingTimer = window.setInterval(() => {
          if (socket.readyState === WebSocket.OPEN) socket.send("ping");
        }, 20000);
        finish(true);
      };
      socket.onmessage = (message) => {
        try {
          const payload = JSON.parse(message.data);
          if (payload.type === "connection_ready" && payload.task) applyTaskSnapshot(payload.task);
          if (payload.type === "monitor_event") handleMonitorEvent(payload);
        } catch (error) {
          console.warn("Invalid WebSocket payload", error);
        }
      };
      socket.onerror = () => {
        setSocketState(false, "连接异常");
        finish(false);
      };
      socket.onclose = () => {
        clearInterval(state.pingTimer);
        setSocketState(false, "已断开");
        finish(false);
        const session = getCurrentSession();
        if (session?.id === threadId && session.status === "running") {
          state.reconnectTimer = window.setTimeout(() => connectSocket(threadId), 2200);
        }
      };
    });
  }

  function eventKey(event) {
    return `${event.event}|${event.timestamp || ""}|${event.message || ""}`;
  }

  function calculateProgress(session, eventName) {
    if (eventName === "session_created") return Math.max(session.progress || 0, 12);
    if (eventName === "assistant_call") return Math.max(session.progress || 0, 32);
    if (eventName === "tool_start") return Math.min(86, Math.max(45, (session.progress || 35) + 8));
    if (eventName === "sources_found") return Math.min(88, Math.max(54, (session.progress || 45) + 6));
    if (eventName === "task_result" || eventName === "error" || eventName === "cancelled") return 100;
    return Math.min(90, (session.progress || 8) + 4);
  }

  function handleMonitorEvent(event) {
    const session = ensureCurrentSession();
    if (session.id !== state.socketThreadId) return;
    const keys = new Set((session.events || []).map(eventKey));
    if (!keys.has(eventKey(event))) session.events.push(event);
    session.progress = calculateProgress(session, event.event);
    session.currentStep = event.message || "正在处理";
    session.updatedAt = event.timestamp || new Date().toISOString();
    if (event.event === "sources_found" && Array.isArray(event.data?.sources)) {
      session.sources = mergeSources(session.sources, event.data.sources);
    }

    if (event.event === "task_result") {
      session.status = "completed";
      const result = typeof event.data?.result === "string" ? event.data.result : JSON.stringify(event.data?.result ?? "");
      const duplicate = session.messages.some((message) => message.role === "assistant" && message.content === result);
      if (result && !duplicate) session.messages.push({ id: makeId(), role: "assistant", content: result, timestamp: event.timestamp || new Date().toISOString() });
      stopPolling();
      refreshFiles(session.id);
      toast("研究任务已完成", "success");
    } else if (event.event === "error") {
      session.status = "failed";
      session.currentStep = event.message || "任务执行失败";
      stopPolling();
      toast(session.currentStep, "error");
    } else if (event.event === "cancelled") {
      session.status = "cancelled";
      stopPolling();
      toast("任务已停止");
    } else {
      session.status = "running";
    }

    moveSessionToTop(session);
    persistSessions();
    renderCurrent();
  }

  function applyTaskSnapshot(task) {
    if (!task?.thread_id) return;
    let session = state.sessions.find((item) => item.id === task.thread_id);
    if (task.status === "missing") {
      if (!session) return;
      session.files = Array.isArray(task.files) ? task.files : session.files;
      if (session.status === "running" || session.status === "uploading") {
        session.status = "failed";
        session.progress = 100;
        session.currentStep = "服务已重启，原任务无法继续，请重新生成";
      }
      persistSessions();
      if (session.id === state.currentId) renderCurrent();
      return;
    }
    if (!session) {
      session = createSession(task.thread_id);
      state.sessions.unshift(session);
    }
    session.query = task.query || session.query;
    session.title = session.title === "新建研究任务" && session.query ? session.query.slice(0, 28) : session.title;
    session.outputFormat = task.output_format || session.outputFormat;
    session.status = task.status || session.status;
    session.updatedAt = task.updated_at || session.updatedAt;
    session.events = Array.isArray(task.events) ? task.events : session.events;
    session.files = Array.isArray(task.files) ? task.files : session.files;
    session.sources = Array.isArray(task.sources) ? mergeSources([], task.sources) : session.sources;
    session.currentStep = task.error || session.events.at(-1)?.message || session.currentStep;
    session.progress = terminalStatuses.has(session.status) ? 100 : Math.max(session.progress || 0, session.events.length ? 25 : 8);
    if (task.result) {
      const result = typeof task.result === "string" ? task.result : JSON.stringify(task.result);
      if (!session.messages.some((message) => message.role === "assistant" && message.content === result)) {
        session.messages.push({ id: makeId(), role: "assistant", content: result, timestamp: task.updated_at || new Date().toISOString() });
      }
    }
    persistSessions();
    if (session.id === state.currentId) renderCurrent();
  }

  async function fetchTask(threadId, quiet = false) {
    try {
      const response = await fetch(`/api/tasks/${encodeURIComponent(threadId)}`, { cache: "no-store" });
      if (!response.ok) {
        if (!quiet && response.status !== 404) toast("无法读取任务状态", "error");
        return null;
      }
      const task = await response.json();
      applyTaskSnapshot(task);
      if (terminalStatuses.has(task.status)) stopPolling();
      return task;
    } catch {
      if (!quiet) toast("任务状态连接失败", "error");
      return null;
    }
  }

  async function hydrateServerHistory() {
    try {
      const response = await fetch("/api/tasks", { cache: "no-store" });
      if (!response.ok) return;
      const data = await response.json();
      for (const task of data.tasks || []) applyTaskSnapshot(task);
      const current = getCurrentSession();
      if (current) await Promise.all([refreshFiles(current.id), refreshDataProfiles(current.id)]);
      renderCurrent();
    } catch (error) {
      console.warn("Failed to hydrate server history", error);
    }
  }
  function startPolling(threadId) {
    stopPolling();
    state.pollTimer = window.setInterval(() => {
      if (state.currentId === threadId) fetchTask(threadId, true);
    }, 2500);
  }

  function stopPolling() {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }

  async function refreshFiles(threadId = state.currentId) {
    if (!threadId) return;
    try {
      const response = await fetch(`/api/tasks/${encodeURIComponent(threadId)}/files`, { cache: "no-store" });
      if (!response.ok) return;
      const data = await response.json();
      const session = state.sessions.find((item) => item.id === threadId);
      if (session) {
        session.files = data.files || [];
        persistSessions();
        if (threadId === state.currentId) renderFiles(session);
      }
    } catch (error) {
      console.warn("Failed to refresh files", error);
    }
  }

  async function refreshDataProfiles(threadId = state.currentId) {
    if (!threadId) return [];
    try {
      const session = state.sessions.find((item) => item.id === threadId);
      const params = new URLSearchParams();
      if (session?.query) params.set("query", session.query);
      if (session?.analysisDateFrom) params.set("date_from", session.analysisDateFrom);
      if (session?.analysisDateTo) params.set("date_to", session.analysisDateTo);
      const suffix = params.toString() ? `?${params.toString()}` : "";
      const response = await fetch(`/api/tasks/${encodeURIComponent(threadId)}/data-profiles${suffix}`, { cache: "no-store" });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "数据概览刷新失败");
      const profiles = Array.isArray(data.profiles) ? data.profiles.map(compactDataProfile) : [];
      if (session) {
        session.dataProfiles = profiles;
        session.crossFileSummary = compactCrossFileSummary(data.cross_file_summary);
        session.analysisHistory = compactAnalysisHistory(data.history);
        session.analysisHistoryTrend = compactHistoryTrend(data.history_trend);
        session.analysisConfig = compactAnalysisConfig(data.config);
        persistSessions();
        if (threadId === state.currentId) renderDataProfiles(session);
      }
      return profiles;
    } catch (error) {
      console.warn("Failed to refresh data profiles", error);
      if (threadId === state.currentId) toast(error.message || "数据概览刷新失败", "error");
      return [];
    }
  }

  async function applyAnalysisDateRange(clear = false) {
    const session = getCurrentSession();
    if (!session?.id) {
      toast("请先选择一个会话", "error");
      return;
    }
    let dateFrom = clear ? "" : String(elements.analysisDateFrom?.value || "");
    let dateTo = clear ? "" : String(elements.analysisDateTo?.value || "");
    if (Boolean(dateFrom) !== Boolean(dateTo)) {
      toast("开始日期和结束日期需要同时填写", "error");
      return;
    }
    if (dateFrom && dateTo && dateFrom > dateTo) {
      [dateFrom, dateTo] = [dateTo, dateFrom];
      toast("已自动调整日期先后顺序");
    }
    session.analysisDateFrom = dateFrom;
    session.analysisDateTo = dateTo;
    session.updatedAt = new Date().toISOString();
    persistSessions();
    renderDataProfiles(session);
    await refreshDataProfiles(session.id);
    toast(clear ? "已恢复全量数据" : "日期范围已应用", "success");
  }
  function configFromControls() {
    let warning = Math.max(0, Math.min(100, Number(elements.refundWarningThreshold?.value || 10))) / 100;
    let critical = Math.max(0, Math.min(100, Number(elements.refundCriticalThreshold?.value || 20))) / 100;
    if (warning > critical) [warning, critical] = [critical, warning];
    const current = compactAnalysisConfig(getCurrentSession()?.analysisConfig);
    return { ...current, dedup_strategy: elements.analysisDedupStrategy?.value || "exact", refund_warning: warning, refund_critical: critical, store_gap_ratio: Math.max(1, Math.min(100, Number(elements.storeGapThreshold?.value || 25))) / 100 };
  }

  async function saveAnalysisConfig(config, message = "分析设置已保存") {
    const session = getCurrentSession();
    if (!session?.id) { toast("请先选择一个会话", "error"); return false; }
    try {
      const response = await fetch(`/api/tasks/${encodeURIComponent(session.id)}/analysis-config`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(compactAnalysisConfig(config)) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "分析设置保存失败");
      session.analysisConfig = compactAnalysisConfig(data.config);
      persistSessions();
      renderDataProfiles(session);
      await refreshDataProfiles(session.id);
      toast(message, "success");
      return true;
    } catch (error) { toast(error.message || "分析设置保存失败", "error"); return false; }
  }

  async function saveFieldMapping(button) {
    const session = getCurrentSession();
    const fileName = button?.dataset.saveFieldMapping;
    const editor = button?.closest(".field-mapping-editor");
    if (!session || !fileName || !editor) return;
    const mapping = {};
    editor.querySelectorAll("select[data-field-map]").forEach((select) => { if (select.value) mapping[select.dataset.fieldMap] = select.value; });
    const config = compactAnalysisConfig(session.analysisConfig);
    config.field_mappings = { ...config.field_mappings, [fileName]: mapping };
    await saveAnalysisConfig(config, `${fileName} 字段映射已保存`);
  }

  async function deleteAnalysisHistory(historyId) {
    const session = getCurrentSession();
    if (!session?.id || !historyId || !window.confirm("删除这个报告历史版本？")) return;
    try {
      const response = await fetch(`/api/tasks/${encodeURIComponent(session.id)}/analysis-history/${encodeURIComponent(historyId)}`, { method: "DELETE" });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "历史版本删除失败");
      session.analysisHistory = compactAnalysisHistory(data.history);
      session.analysisHistoryTrend = compactHistoryTrend(data.trend);
      persistSessions();
      renderDataProfiles(session);
      toast("历史版本已删除", "success");
    } catch (error) { toast(error.message || "历史版本删除失败", "error"); }
  }
  async function exportCurrentAnalysis(format) {
    const session = getCurrentSession();
    if (!session?.id) {
      toast("请先选择一个会话", "error");
      return;
    }
    const query = String(session.query || "").trim();
    if (!query) {
      toast("当前会话没有可导出的分析问题", "error");
      return;
    }
    const button = document.querySelector('[data-analysis-export="' + format + '"]');
    if (button) {
      button.disabled = true;
      button.dataset.originalText = button.textContent;
      button.textContent = "生成中…";
    }
    try {
      const response = await fetch("/api/tasks/" + encodeURIComponent(session.id) + "/analysis-export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query,
          output_format: format,
          date_from: session.analysisDateFrom || null,
          date_to: session.analysisDateTo || null,
        }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.detail || "报告生成失败");
      session.crossFileSummary = compactCrossFileSummary(data.cross_file_summary);
      session.analysisHistory = compactAnalysisHistory(data.history);
      await Promise.all([refreshFiles(session.id), refreshDataProfiles(session.id)]);
      if (data.file?.path) {
        window.location.href = "/api/download?path=" + encodeURIComponent(data.file.path);
      }
      toast((format === "pdf" ? "PDF" : "Markdown") + " 报告已生成", "success");
    } catch (error) {
      toast(error.message || "报告生成失败", "error");
    } finally {
      if (button) {
        button.disabled = false;
        button.textContent = button.dataset.originalText || (format === "pdf" ? "导出 PDF" : "导出 Markdown");
      }
    }
  }

  function renderAttachments() {
    elements.attachmentList.innerHTML = state.selectedFiles.map((file, index) => `
      <span class="attachment-chip"><span title="${escapeHtml(file.name)}">${escapeHtml(file.name)}</span><button type="button" data-attachment-index="${index}" aria-label="移除文件">×</button></span>
    `).join("");
  }

  async function uploadSelectedFiles(threadId) {
    if (!state.selectedFiles.length) return { files: [], dataFiles: [] };
    const formData = new FormData();
    state.selectedFiles.forEach((file) => formData.append("files", file));
    formData.append("thread_id", threadId);
    const response = await fetch("/api/upload", { method: "POST", body: formData });
    if (!response.ok) {
      const detail = await response.json().catch(() => ({}));
      throw new Error(detail.detail || "文件上传失败");
    }
    const data = await response.json();
    return {
      files: Array.isArray(data.files) ? data.files : [],
      dataFiles: Array.isArray(data.data_files) ? data.data_files : [],
    };
  }

  async function submitTask(queryOverride = null) {
    const query = String(queryOverride ?? elements.queryInput.value).trim();
    if (!query && !state.selectedFiles.length) {
      toast("先输入问题，或者添加一个需要分析的文件");
      elements.queryInput.focus();
      return;
    }
    const current = getCurrentSession();
    if (current && (current.status === "running" || current.status === "uploading")) {
      toast("当前任务还在运行，请先停止或等待完成");
      return;
    }

    const session = ensureCurrentSession();
    const finalQuery = query || "请分析我上传的文件，提取核心内容、关键数据、结论和风险。";
    const attachmentNames = state.selectedFiles.map((file) => file.name);
    session.query = finalQuery;
    session.title = finalQuery.replace(/\s+/g, " ").slice(0, 28);
    session.outputFormat = elements.outputFormat.value;
    session.status = state.selectedFiles.length ? "uploading" : "running";
    session.progress = state.selectedFiles.length ? 5 : 8;
    session.currentStep = state.selectedFiles.length ? "正在上传附件" : "正在连接智能体";
    session.updatedAt = new Date().toISOString();
    session.events = [];
    session.files = [];
    session.sources = [];
    session.messages.push({ id: makeId(), role: "user", content: finalQuery, attachments: attachmentNames, timestamp: session.updatedAt });
    moveSessionToTop(session);
    persistSessions();
    renderCurrent();
    elements.queryInput.value = "";
    autoResizeTextarea();

    await connectSocket(session.id);

    try {
      const uploadResult = await uploadSelectedFiles(session.id);
      if (uploadResult.files.length) toast(`已上传 ${uploadResult.files.length} 个文件`, "success");
      if (uploadResult.dataFiles.length || session.dataProfiles.length) {
        session.currentStep = "正在生成本次问题的数据分析";
        renderCurrent();
        const profiles = await refreshDataProfiles(session.id);
        if (uploadResult.dataFiles.length && profiles.length) toast(`已识别 ${profiles.length} 个数据文件`, "success");
      }
      state.selectedFiles = [];
      elements.fileInput.value = "";
      renderAttachments();

      session.status = "running";
      session.currentStep = "智能体正在理解任务";
      session.progress = 8;
      renderCurrent();

      const response = await fetch("/api/task", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: finalQuery, thread_id: session.id, output_format: session.outputFormat }),
      });
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || "任务启动失败");
      }
      startPolling(session.id);
    } catch (error) {
      session.status = "failed";
      session.progress = 100;
      session.currentStep = error.message || "任务启动失败";
      session.updatedAt = new Date().toISOString();
      persistSessions();
      renderCurrent();
      toast(session.currentStep, "error");
    }
  }

  function startNewChat() {
    const active = getCurrentSession();
    if (active && active.status === "running") {
      toast("当前任务会继续在后台运行，可在左侧历史中返回查看");
    }
    closeSocket();
    stopPolling();
    state.currentId = makeId();
    state.selectedFiles = [];
    elements.fileInput.value = "";
    elements.queryInput.value = "";
    elements.outputFormat.value = "answer";
    renderAttachments();
    renderCurrent();
    elements.queryInput.focus();
    closeMobileSidebar();
  }

  async function selectSession(threadId) {
    state.currentId = threadId;
    const session = getCurrentSession();
    renderCurrent();
    closeMobileSidebar();
    await connectSocket(threadId);
    const task = await fetchTask(threadId, true);
    await Promise.all([refreshFiles(threadId), refreshDataProfiles(threadId)]);
    if (task?.status === "running") startPolling(threadId);
  }

  async function stopCurrentTask() {
    const session = getCurrentSession();
    if (!session || !["running", "uploading"].includes(session.status)) return;
    elements.stopButton.disabled = true;
    try {
      const response = await fetch(`/api/tasks/${encodeURIComponent(session.id)}/cancel`, { method: "POST" });
      if (!response.ok) throw new Error("停止任务失败");
      toast("正在停止任务…");
    } catch (error) {
      toast(error.message, "error");
      elements.stopButton.disabled = false;
    }
  }

  function retryCurrentTask() {
    const session = getCurrentSession();
    if (!session?.query) return;
    const query = session.query;
    const format = session.outputFormat;
    startNewChat();
    elements.queryInput.value = query;
    elements.outputFormat.value = format;
    autoResizeTextarea();
    submitTask();
  }

  function removeSession(threadId) {
    state.sessions = state.sessions.filter((item) => item.id !== threadId);
    if (state.currentId === threadId) startNewChat();
    persistSessions();
    renderCurrent();
  }

  function clearHistory() {
    const current = getCurrentSession();
    state.sessions = current && current.messages?.length ? [current] : [];
    persistSessions();
    renderHistory();
    toast("其他本地历史记录已清理");
  }

  function autoResizeTextarea() {
    elements.queryInput.style.height = "auto";
    elements.queryInput.style.height = `${Math.min(elements.queryInput.scrollHeight, 150)}px`;
  }

  function syncMobileOverlay() {
    const visible = elements.sidebar.classList.contains("open") || elements.inspector.classList.contains("open");
    elements.mobileOverlay.classList.toggle("visible", visible);
  }

  function openMobileSidebar() {
    elements.inspector.classList.remove("open");
    elements.sidebar.classList.add("open");
    syncMobileOverlay();
  }

  function openMobileInspector() {
    elements.sidebar.classList.remove("open");
    elements.inspector.classList.add("open");
    syncMobileOverlay();
  }

  function closeMobilePanels() {
    elements.sidebar.classList.remove("open");
    elements.inspector.classList.remove("open");
    syncMobileOverlay();
  }

  function closeMobileSidebar() {
    closeMobilePanels();
  }

  elements.composerForm.addEventListener("submit", (event) => {
    event.preventDefault();
    submitTask();
  });
  elements.applyAnalysisDateRange?.addEventListener("click", () => applyAnalysisDateRange(false));
  elements.clearAnalysisDateRange?.addEventListener("click", () => applyAnalysisDateRange(true));
  elements.analysisSettingsToggle?.addEventListener("click", () => {
    const panel = elements.analysisSettingsPanel;
    if (!panel) return;
    const willOpen = panel.hidden;
    panel.hidden = !willOpen;
    elements.analysisSettingsToggle.setAttribute("aria-expanded", String(willOpen));
  });
  elements.saveAnalysisSettings?.addEventListener("click", () => saveAnalysisConfig(configFromControls()));
  elements.resetAnalysisSettings?.addEventListener("click", () => saveAnalysisConfig(compactAnalysisConfig(null), "已恢复默认分析设置"));  elements.queryInput.addEventListener("input", autoResizeTextarea);
  elements.queryInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submitTask();
    }
  });
  elements.attachButton.addEventListener("click", () => elements.fileInput.click());
  elements.fileInput.addEventListener("change", () => {
    const incoming = Array.from(elements.fileInput.files || []);
    const existing = new Set(state.selectedFiles.map((file) => `${file.name}:${file.size}`));
    state.selectedFiles.push(...incoming.filter((file) => !existing.has(`${file.name}:${file.size}`)));
    renderAttachments();
  });
  elements.attachmentList.addEventListener("click", (event) => {
    const button = event.target.closest("[data-attachment-index]");
    if (!button) return;
    state.selectedFiles.splice(Number(button.dataset.attachmentIndex), 1);
    renderAttachments();
  });
  elements.historyList.addEventListener("click", (event) => {
    const remove = event.target.closest("[data-remove-id]");
    if (remove) {
      event.stopPropagation();
      removeSession(remove.dataset.removeId);
      return;
    }
    const item = event.target.closest("[data-session-id]");
    if (item) selectSession(item.dataset.sessionId);
  });
  elements.dataProfileList.addEventListener("click", (event) => {
    const historyDelete = event.target.closest("[data-history-delete]");
    if (historyDelete) { deleteAnalysisHistory(historyDelete.dataset.historyDelete); return; }
    const mappingSave = event.target.closest("[data-save-field-mapping]");
    if (mappingSave) { saveFieldMapping(mappingSave); return; }
    const exportButton = event.target.closest("[data-analysis-export]");
    if (exportButton) {
      exportCurrentAnalysis(exportButton.dataset.analysisExport);
      return;
    }
    const button = event.target.closest("[data-profile-question]");
    if (!button) return;
    try {
      elements.queryInput.value = decodeURIComponent(button.dataset.profileQuestion || "");
    } catch {
      elements.queryInput.value = button.textContent || "";
    }
    autoResizeTextarea();
    elements.queryInput.focus();
    toast("问题已填入输入框");
  });
  elements.fileList.addEventListener("click", (event) => {
    const button = event.target.closest("[data-file-index]");
    if (!button) return;
    const file = getCurrentSession()?.files?.[Number(button.dataset.fileIndex)];
    if (file?.path) window.location.href = `/api/download?path=${encodeURIComponent(file.path)}`;
  });
  elements.newChatButton.addEventListener("click", startNewChat);
  elements.clearHistoryButton.addEventListener("click", clearHistory);
  elements.retryButton.addEventListener("click", retryCurrentTask);
  elements.stopButton.addEventListener("click", stopCurrentTask);
  elements.refreshFilesButton.addEventListener("click", () => refreshFiles());
  elements.openDocsButton.addEventListener("click", () => window.open("/docs", "_blank", "noopener"));
  elements.mobileMenuButton.addEventListener("click", openMobileSidebar);
  elements.inspectorToggleButton.addEventListener("click", openMobileInspector);
  elements.mobileOverlay.addEventListener("click", closeMobilePanels);
  document.querySelectorAll(".starter-card").forEach((button) => {
    button.addEventListener("click", () => {
      elements.queryInput.value = button.dataset.prompt || "";
      if (button.dataset.output) elements.outputFormat.value = button.dataset.output;
      autoResizeTextarea();
      elements.queryInput.focus();
    });
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeMobilePanels();
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      startNewChat();
    }
  });
  window.addEventListener("beforeunload", closeSocket);

  if (state.sessions.length) {
    state.currentId = state.sessions[0].id;
    renderCurrent();
    connectSocket(state.currentId);
    fetchTask(state.currentId, true);
  } else {
    state.currentId = makeId();
    renderCurrent();
  }
  hydrateServerHistory();
  checkHealth();
  window.setInterval(checkHealth, 15000);
})();




