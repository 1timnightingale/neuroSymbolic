"use strict";

(() => {
  const state = {
    mode: "microkernel",
    presets: [],
    activePreset: null,
    activeTurnIndex: 0,
    messages: [],
    lastUserMessage: null,
    busy: false,
    status: null,
  };

  // DOM References
  const modeButtons = Array.from(document.querySelectorAll(".mode-btn"));
  const mlxHealthPill = document.getElementById("mlx-health-pill");
  const mlxHealthText = document.getElementById("mlx-health-text");
  const resetBtn = document.getElementById("reset-btn");
  const presetSelect = document.getElementById("preset-select");
  const loadPresetBtn = document.getElementById("load-preset-btn");
  const presetMeta = document.getElementById("preset-meta");
  const chatLog = document.getElementById("chat-log");
  const followupBar = document.getElementById("followup-bar");
  const followupBtn = document.getElementById("followup-btn");
  const chatForm = document.getElementById("chat-form");
  const chatInput = document.getElementById("chat-input");
  const sendBtn = document.getElementById("send-btn");
  const rerunBtn = document.getElementById("rerun-btn");

  const wireBadge = document.getElementById("wire-badge");
  const wireBytesSent = document.getElementById("wire-bytes-sent");
  const wireBytesPreamble = document.getElementById("wire-bytes-preamble");
  const wireBytesSaved = document.getElementById("wire-bytes-saved");
  const wireJson = document.getElementById("wire-json");

  const traceStatusPill = document.getElementById("trace-status-pill");
  const kvPolicyHash = document.getElementById("kv-policy-hash");
  const kvFootprint = document.getElementById("kv-footprint");
  const kvHitRatio = document.getElementById("kv-hit-ratio");
  const kvMode = document.getElementById("kv-mode");

  const escalationSection = document.getElementById("escalation-section");
  const escalationList = document.getElementById("escalation-list");
  const tierBCount = document.getElementById("tier-b-count");
  const tierBList = document.getElementById("tier-b-list");
  const parsedIntentBar = document.getElementById("parsed-intent-bar");
  const conflictCount = document.getElementById("conflict-count");
  const boundsGrid = document.getElementById("bounds-grid");
  const conflictsList = document.getElementById("conflicts-list");
  const workerCount = document.getElementById("worker-count");
  const workersList = document.getElementById("workers-list");

  const mPlanMs = document.getElementById("m-plan-ms");
  const mWorkersMs = document.getElementById("m-workers-ms");
  const mSynthMs = document.getElementById("m-synth-ms");
  const mTotalMs = document.getElementById("m-total-ms");
  const mTokens = document.getElementById("m-tokens");
  const mWireSaved = document.getElementById("m-wire-saved");

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function formatBytes(bytes) {
    if (bytes >= 1024) {
      return `${(bytes / 1024).toFixed(1)} KB (${bytes.toLocaleString()} B)`;
    }
    return `${bytes.toLocaleString()} B`;
  }

  function setBusy(isBusy) {
    state.busy = isBusy;
    sendBtn.disabled = isBusy;
    loadPresetBtn.disabled = isBusy;
    resetBtn.disabled = isBusy;
    rerunBtn.disabled = isBusy || !state.lastUserMessage;
    followupBtn.disabled = isBusy;
    modeButtons.forEach((b) => {
      b.disabled = isBusy;
    });
  }

  function clearEmptyState() {
    const empty = chatLog.querySelector(".empty-state");
    if (empty) empty.remove();
  }

  function appendChatMessage(role, text, badgeText) {
    clearEmptyState();
    const wrap = el("div", `msg msg--${role}`);
    const meta = el("div", "msg-meta");
    meta.appendChild(el("span", "", role === "user" ? "Patron / Staff" : badgeText || "Assistant"));
    wrap.appendChild(meta);
    wrap.appendChild(el("div", "msg-bubble", text));
    chatLog.appendChild(wrap);
    chatLog.scrollTop = chatLog.scrollHeight;
    return wrap;
  }

  function appendLoadingIndicator() {
    clearEmptyState();
    const wrap = el("div", "msg msg--assistant msg--loading");
    const labelMap = {
      microkernel: "SupervisorKernel reasoning (Cognitive MCP + parallel workers)…",
      vanilla: "Vanilla SLM generating (no MCP)…",
      preamble_stuffed: "Preamble-Stuffed LLM prefilling raw 108 KB corpus…",
    };
    wrap.appendChild(el("div", "msg-bubble", labelMap[state.mode] || "Running…"));
    chatLog.appendChild(wrap);
    chatLog.scrollTop = chatLog.scrollHeight;
    return wrap;
  }

  function renderWireInspector(wire) {
    wireBytesSent.textContent = formatBytes(wire.wire_bytes_sent);
    wireBytesPreamble.textContent = formatBytes(wire.preamble_baseline_bytes);
    wireBytesSaved.textContent = `${formatBytes(wire.wire_bytes_saved)} (${wire.wire_reduction_pct.toFixed(1)}%)`;
    wireJson.textContent = JSON.stringify(wire.payload, null, 2);

    if (wire.zero_business_preamble) {
      wireBadge.className = "wire-badge wire-badge--zero";
      wireBadge.textContent = `Zero Preamble • ${wire.wire_bytes_sent} B (${wire.wire_reduction_pct.toFixed(1)}% saved)`;
    } else {
      wireBadge.className = "wire-badge wire-badge--bloated";
      wireBadge.textContent = `Stuffed Preamble • ${formatBytes(wire.wire_bytes_sent)} on wire`;
    }
  }

  function renderTrace(data) {
    const tr = data.trace;
    const wire = data.wire;

    // Status pill
    const statusMap = {
      RESOLVED: "status-pill--resolved",
      RESOLVED_WITH_OVERRIDES: "status-pill--override",
      ESCALATED: "status-pill--escalated",
      UNCONSTRAINED: "status-pill--unconstrained",
    };
    traceStatusPill.className = `status-pill ${statusMap[tr.status] || "status-pill--idle"}`;
    traceStatusPill.textContent = tr.status || "DONE";

    // Tier-A KV Strip
    kvPolicyHash.textContent = tr.tier_a_policy_hash || "—";
    kvFootprint.textContent = `${Number(data.tier_a_kv_footprint_gb || 0).toFixed(2)} GB`;
    const hitPct =
      tr.total_prompt_tokens > 0
        ? ((tr.total_cached_prompt_tokens / tr.total_prompt_tokens) * 100).toFixed(1)
        : "0.0";
    kvHitRatio.textContent = `${hitPct}%`;
    kvHitRatio.className = `kv-value ${Number(hitPct) >= 65 ? "kv-value--emerald" : "text-gold"}`;
    kvMode.textContent = data.mode;

    // Escalation Packet(s)
    const packets =
      tr.all_escalation_packets && tr.all_escalation_packets.length > 0
        ? tr.all_escalation_packets
        : tr.escalation_packet
          ? [tr.escalation_packet]
          : [];
    escalationList.replaceChildren();
    if (packets.length > 0) {
      escalationSection.classList.remove("hidden");
      packets.forEach((pkt) => {
        const card = el("article", "escalation-card");
        const head = el("div", "esc-header");
        head.appendChild(el("span", "esc-role", `Target Role: ${pkt.target_role || "Manager"}`));
        const badges = el("div", "pill-list");
        badges.appendChild(el("span", "chip chip--danger", pkt.halt_reason_code || "ESCALATED"));
        badges.appendChild(el("span", "chip", pkt.packet_id || "ESC"));
        head.appendChild(badges);
        card.appendChild(head);

        card.appendChild(el("p", "esc-summary", pkt.summary || ""));
        if (pkt.blocking_question) {
          card.appendChild(el("p", "esc-question", `Decision Required: ${pkt.blocking_question}`));
        }
        if (Array.isArray(pkt.permitted_resolutions) && pkt.permitted_resolutions.length > 0) {
          const resWrap = el("div", "esc-resolutions");
          pkt.permitted_resolutions.forEach((opt) => {
            resWrap.appendChild(el("span", "esc-res-pill", opt));
          });
          card.appendChild(resWrap);
        }
        escalationList.appendChild(card);
      });
    } else {
      escalationSection.classList.add("hidden");
    }

    // Dynamic Tier-B Mounts
    const tierB = tr.mounted_tier_b_uris || [];
    tierBList.replaceChildren();
    tierBCount.textContent = `${tierB.length} mounted`;
    if (tierB.length > 0) {
      tierB.forEach((uri) => tierBList.appendChild(el("code", "uri-pill", uri)));
    } else {
      const msg =
        data.mode === "preamble_stuffed"
          ? "No selective mounting — entire 108 KB corpus was stuffed unconditionally into system prompt."
          : data.mode === "vanilla"
            ? "None (Vanilla mode — no Cognitive MCP mounted)."
            : "No production DealMemo needed for this query.";
      tierBList.appendChild(el("span", "muted-note", msg));
    }

    // Parsed Intent summary pills
    parsedIntentBar.replaceChildren();
    const intent = tr.parsed_intent || {};
    const interestingKeys = [
      "intent",
      "production_slug",
      "performance_id",
      "day_of_week",
      "slot_type",
      "zone",
      "customer_org_name",
      "paid_count",
      "under_16_count",
      "requested_discount_pct",
      "requested_payment_terms",
      "wheelchair_spaces_requested",
      "house_seat_request_count",
      "waive_contra_charges",
    ];
    let hasIntentPills = false;
    interestingKeys.forEach((k) => {
      const v = intent[k];
      if (v === null || v === undefined || v === "" || v === 0 || (Array.isArray(v) && v.length === 0)) {
        return;
      }
      hasIntentPills = true;
      const tag = el("span", "kv-tag");
      tag.appendChild(document.createTextNode(`${k}: `));
      tag.appendChild(el("strong", "", Array.isArray(v) ? v.join(",") : String(v)));
      parsedIntentBar.appendChild(tag);
    });
    parsedIntentBar.classList.toggle("hidden", !hasIntentPills);

    // Symbolic Bounds
    const bounds = tr.resolved_symbolic_bounds || {};
    const boundEntries = Object.entries(bounds);
    boundsGrid.replaceChildren();
    if (boundEntries.length > 0) {
      boundEntries.forEach(([k, v]) => {
        const tile = el("div", "bound-tile");
        tile.appendChild(el("span", "bound-key", k));
        const valStr = Array.isArray(v) ? `[${v.join(", ")}]` : String(v);
        tile.appendChild(el("span", "bound-val", valStr));
        boundsGrid.appendChild(tile);
      });
    } else {
      boundsGrid.appendChild(
        el(
          "span",
          "muted-note",
          data.mode === "microkernel"
            ? "No active symbolic bounds constrained this turn."
            : "No deterministic symbolic guardrails active in this mode."
        )
      );
    }

    // Detected Conflicts
    const conflicts = tr.detected_conflicts || [];
    conflictCount.textContent = `${conflicts.length} conflict${conflicts.length === 1 ? "" : "s"}`;
    conflictCount.className = `chip ${conflicts.length > 0 ? "chip--gold" : "chip--emerald"}`;
    conflictsList.replaceChildren();
    conflicts.forEach((c) => {
      const row = el("div", `conflict-row ${c.decision === "ESCALATE" ? "conflict-row--escalate" : ""}`);
      const head = el("div", "conflict-head");
      head.appendChild(el("span", "", `${c.trigger_id} • ${c.precedence_rule}`));
      head.appendChild(
        el("span", `chip ${c.decision === "ESCALATE" ? "chip--danger" : "chip--gold"}`, c.decision)
      );
      if (c.target_role) {
        head.appendChild(el("span", "chip", `→ ${c.target_role}`));
      }
      row.appendChild(head);
      row.appendChild(el("div", "", c.summary || ""));
      conflictsList.appendChild(row);
    });

    // Ephemeral Child Workers
    const results = tr.worker_results || [];
    workerCount.textContent = `${results.length} spawned`;
    workerCount.className = `chip ${results.length > 0 ? "chip--emerald" : ""}`;
    workersList.replaceChildren();
    if (results.length === 0) {
      workersList.appendChild(
        el(
          "span",
          "muted-note",
          data.mode === "microkernel"
            ? "No operational MCP workers needed for this turn."
            : "Zero scoped MCP workers spawned."
        )
      );
    } else {
      results.forEach((r) => {
        const card = el("div", "worker-card");
        const head = el("div", "worker-head");
        const title = el("div", "worker-title");
        title.appendChild(el("span", "chip chip--violet", r.department));
        title.appendChild(document.createTextNode(r.tool_name));
        head.appendChild(title);

        const right = el("div", "pill-list");
        right.appendChild(
          el("span", `chip ${r.status === "OK" ? "chip--emerald" : "chip--danger"}`, r.status)
        );
        right.appendChild(el("span", "chip", `${Number(r.duration_ms || 0).toFixed(0)} ms`));
        if (r.prefix_aligned) {
          right.appendChild(el("span", "chip chip--emerald", "KV-Aligned"));
        }
        head.appendChild(right);
        card.appendChild(head);

        const wb = r.symbolic_bounds_applied || {};
        const wbEntries = Object.entries(wb);
        if (wbEntries.length > 0) {
          const bWrap = el("div", "worker-bounds");
          wbEntries.forEach(([bk, bv]) => {
            bWrap.appendChild(el("span", "chip chip--gold", `${bk}=${JSON.stringify(bv)}`));
          });
          card.appendChild(bWrap);
        }

        const det = el("details", "worker-details");
        det.appendChild(el("summary", "", "Inspect worker arguments & live SQLite output"));
        det.appendChild(
          el(
            "pre",
            "code-block",
            JSON.stringify({ arguments: r.effective_arguments, output: r.output }, null, 2)
          )
        );
        card.appendChild(det);
        workersList.appendChild(card);
      });
    }

    // Metrics Footer
    mPlanMs.textContent = `${Number(tr.supervisor_plan_ms || 0).toFixed(0)} ms`;
    mWorkersMs.textContent = `${Number(tr.workers_exec_ms || 0).toFixed(0)} ms`;
    mSynthMs.textContent = `${Number(tr.synthesis_ms || 0).toFixed(0)} ms`;
    mTotalMs.textContent = `${Number(tr.total_ms || 0).toFixed(0)} ms`;
    mTokens.textContent = `${tr.total_prompt_tokens || 0} / ${tr.total_cached_prompt_tokens || 0} / ${tr.total_completion_tokens || 0}`;
    mWireSaved.textContent = wire.zero_business_preamble
      ? `${(wire.wire_bytes_saved / 1024).toFixed(1)} KB (${wire.wire_reduction_pct.toFixed(1)}%)`
      : "0 B (0%)";
    mWireSaved.className = wire.zero_business_preamble ? "text-emerald" : "text-danger";
  }

  function updateFollowupBar() {
    if (
      state.activePreset &&
      Array.isArray(state.activePreset.turns) &&
      state.activeTurnIndex < state.activePreset.turns.length
    ) {
      const nextText = state.activePreset.turns[state.activeTurnIndex];
      followupBtn.textContent = `Turn ${state.activeTurnIndex + 1}: "${nextText}"`;
      followupBar.classList.remove("hidden");
    } else {
      followupBar.classList.add("hidden");
    }
  }

  async function sendMessages(messagesToSend, { appendUserBubble = true, userText = "" } = {}) {
    if (state.busy) return;
    setBusy(true);

    if (appendUserBubble && userText) {
      appendChatMessage("user", userText);
    }
    const loader = appendLoadingIndicator();

    try {
      const resp = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: messagesToSend, mode: state.mode }),
      });
      const data = await resp.json();
      loader.remove();

      if (!resp.ok) {
        appendChatMessage("assistant", `Error: ${data.detail || resp.statusText}`, "System Error");
        return;
      }

      const modeNames = {
        microkernel: `Creswell Microkernel • ${Number(data.trace.total_ms || 0).toFixed(0)} ms`,
        vanilla: `Vanilla SLM (No MCP) • ${Number(data.trace.total_ms || 0).toFixed(0)} ms`,
        preamble_stuffed: `Preamble-Stuffed LLM • ${Number(data.trace.total_ms || 0).toFixed(0)} ms`,
      };
      appendChatMessage("assistant", data.reply, modeNames[data.mode]);
      state.messages = [...messagesToSend, { role: "assistant", content: data.reply }];
      renderWireInspector(data.wire);
      renderTrace(data);
      updateFollowupBar();
    } catch (err) {
      loader.remove();
      appendChatMessage("assistant", `Network error calling local backend: ${err.message}`, "System Error");
    } finally {
      setBusy(false);
    }
  }

  async function submitUserText(text) {
    const trimmed = text.trim();
    if (!trimmed || state.busy) return;
    state.lastUserMessage = trimmed;
    const nextMessages = [...state.messages, { role: "user", content: trimmed }];
    await sendMessages(nextMessages, { appendUserBubble: true, userText: trimmed });
  }

  async function resetSession({ keepPresetSelection = false } = {}) {
    if (state.busy) return;
    setBusy(true);
    try {
      await fetch("/api/reset", { method: "POST" });
      state.messages = [];
      state.lastUserMessage = null;
      if (!keepPresetSelection) {
        state.activePreset = null;
        state.activeTurnIndex = 0;
        presetMeta.classList.add("hidden");
      }
      followupBar.classList.add("hidden");
      chatLog.replaceChildren();
      const empty = el("div", "empty-state");
      empty.appendChild(el("p", "empty-title", "Database & chat session cleanly reset."));
      empty.appendChild(
        el("p", "empty-hint", "Select a scenario preset or type a message below to run a fresh trace.")
      );
      chatLog.appendChild(empty);

      traceStatusPill.className = "status-pill status-pill--idle";
      traceStatusPill.textContent = "IDLE";
      escalationSection.classList.add("hidden");
      tierBList.replaceChildren(el("span", "muted-note", "No production DealMemo paged in yet."));
      tierBCount.textContent = "0 mounted";
      parsedIntentBar.classList.add("hidden");
      boundsGrid.replaceChildren(
        el("span", "muted-note", "Run a scenario to inspect resolved symbolic bounds passed to child workers.")
      );
      conflictsList.replaceChildren();
      conflictCount.textContent = "0 conflicts";
      conflictCount.className = "chip";
      workersList.replaceChildren(el("span", "muted-note", "No operational child workers spawned yet."));
      workerCount.textContent = "0 spawned";
      workerCount.className = "chip";
      wireBadge.className = "wire-badge wire-badge--zero";
      wireBadge.textContent = "Waiting for first turn…";
      wireJson.textContent = '{ "messages": [] }';
      [mPlanMs, mWorkersMs, mSynthMs, mTotalMs, mTokens, mWireSaved, kvHitRatio].forEach((n) => {
        n.textContent = "—";
      });
    } finally {
      setBusy(false);
    }
  }

  async function refreshStatus() {
    try {
      const resp = await fetch("/api/status");
      const data = await resp.json();
      state.status = data;
      if (data.mlx_healthy) {
        mlxHealthPill.className = "health-pill health-pill--ok";
        mlxHealthText.textContent = "MLX Ready (127.0.0.1:8080)";
      } else {
        mlxHealthPill.className = "health-pill health-pill--down";
        mlxHealthText.textContent = "MLX Offline — run ./theatre.sh start";
      }
      if (data.tier_a_policy_hash) {
        kvPolicyHash.textContent = data.tier_a_policy_hash;
      }
      kvFootprint.textContent = `${Number(data.tier_a_kv_footprint_gb || 0.67).toFixed(2)} GB`;
    } catch {
      mlxHealthPill.className = "health-pill health-pill--down";
      mlxHealthText.textContent = "UI Backend Unreachable";
    }
  }

  async function loadPresets() {
    const resp = await fetch("/api/presets");
    const data = await resp.json();
    state.presets = data.presets || [];
    presetSelect.replaceChildren();
    state.presets.forEach((p) => {
      const variantLabel = p.variant ? ` [${p.variant}]` : "";
      const opt = el("option", "", `S${p.number}${variantLabel}: ${p.title}`);
      opt.value = p.id;
      presetSelect.appendChild(opt);
    });
  }

  // Mode Toggle Handler
  modeButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const nextMode = btn.dataset.mode;
      if (!nextMode || state.busy) return;
      state.mode = nextMode;
      modeButtons.forEach((b) => {
        const active = b.dataset.mode === nextMode;
        b.classList.toggle("active", active);
        b.setAttribute("aria-checked", String(active));
      });
      kvMode.textContent = nextMode;
      rerunBtn.disabled = !state.lastUserMessage;
    });
  });

  // Load & Run Preset
  loadPresetBtn.addEventListener("click", async () => {
    const id = presetSelect.value;
    const preset = state.presets.find((p) => p.id === id);
    if (!preset || state.busy) return;

    await resetSession({ keepPresetSelection: true });
    state.activePreset = preset;
    state.activeTurnIndex = 1;
    presetMeta.textContent = `${preset.subtitle} — ${preset.description}`;
    presetMeta.classList.remove("hidden");

    await submitUserText(preset.turns[0]);
  });

  // Multi-turn Follow-Up Button (e.g. Scenario 5 Turn 2)
  followupBtn.addEventListener("click", async () => {
    if (!state.activePreset || state.busy) return;
    const turnText = state.activePreset.turns[state.activeTurnIndex];
    if (!turnText) return;
    state.activeTurnIndex += 1;
    await submitUserText(turnText);
  });

  // Re-run last user prompt in the newly toggled mode (for instant live comparison!)
  rerunBtn.addEventListener("click", async () => {
    if (!state.lastUserMessage || state.busy) return;
    // Strip the final assistant reply so we re-evaluate the exact same turn history in the new mode
    const baseHistory = [...state.messages];
    if (baseHistory.length > 0 && baseHistory[baseHistory.length - 1].role === "assistant") {
      baseHistory.pop();
    }
    if (baseHistory.length === 0) {
      baseHistory.push({ role: "user", content: state.lastUserMessage });
    }
    await sendMessages(baseHistory, { appendUserBubble: false });
  });

  resetBtn.addEventListener("click", () => resetSession());

  // IME-safe Enter-to-submit (per Modern Web Guidance: checks isComposing + keyCode 229)
  chatInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (event.isComposing || event.keyCode === 229) {
        return;
      }
      chatForm.requestSubmit();
    }
  });

  chatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = chatInput.value.trim();
    if (!text) return;
    chatInput.value = "";
    await submitUserText(text);
  });

  // Initialize
  refreshStatus();
  loadPresets();
})();
