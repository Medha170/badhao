/* Badhao — phone UI (vanilla JS, no build step) */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const state = { sessionId: null, exercises: [], restSeconds: 90, lang: "en-IN", nextUpName: null, nextUp: null, plan: null, user: null };

  // ------------------------------------------------------------ helpers
  async function api(path, options = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    if (res.status === 204) return null;
    let body = null;
    try {
      body = await res.json();
    } catch (_) {
      /* empty body */
    }
    if (!res.ok) {
      let detail = body && body.detail;
      if (Array.isArray(detail)) {
        // FastAPI validation errors: turn them into one readable line
        detail = detail
          .map((d) => `${(d.loc || []).slice(-1)[0] || "field"}: ${d.msg}`)
          .join("; ");
      }
      throw new Error(detail || `Request failed (${res.status})`);
    }
    return body;
  }

  function el(tag, props = {}, children = []) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (v === null || v === undefined) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    }
    for (const child of children) if (child) node.appendChild(child);
    return node;
  }

  let toastTimer = null;
  function toast(msg, isPr = false) {
    const t = $("toast");
    t.textContent = msg;
    t.classList.toggle("pr", isPr);
    t.classList.remove("hidden");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => t.classList.add("hidden"), 2200);
  }

  const fmt = (n) => {
    const v = Number(n);
    return Number.isInteger(v) ? String(v) : v.toFixed(1);
  };
  const timeOf = (iso) => new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const dateOf = (iso) =>
    new Date(iso).toLocaleDateString([], { day: "numeric", month: "short" }) + " · " + timeOf(iso);

  // a timed *lift* (plank, wall sit) is a hold; a stretch or a cardio machine is not
  function isHold(exerciseId) {
    const ex = state.exercises.find((e) => e.id === exerciseId);
    return !!ex && ex.kind === "lift";
  }

  function holdWord(exerciseId) {
    return isHold(exerciseId) ? " hold" : "";
  }

  function clock(seconds) {
    const s = Math.max(0, Math.round(seconds));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }

  // the form asks for reps or seconds depending on the lift ("plank" is a hold)
  function isCardio(exerciseId) {
    const ex = state.exercises.find((e) => e.id === exerciseId);
    return !!ex && ex.kind === "cardio";
  }

  // cardio is spoken and typed in minutes; a hold or a stretch is in seconds
  function durationLabel(seconds, exerciseId) {
    if (isCardio(exerciseId)) return `${Math.round(seconds / 60)} min`;
    return `${seconds} s${holdWord(exerciseId)}`;
  }

  function syncMeasureField() {
    const ex = state.exercises.find((e) => e.id === $("set-exercise").value);
    const timed = ex && ex.measure === "duration";
    $("field-reps").classList.toggle("hidden", !!timed);
    $("field-seconds").classList.toggle("hidden", !timed);
    if (timed) {
      const cardio = ex.kind === "cardio";
      $("set-seconds-label").textContent = cardio ? "Minutes" : "Seconds";
      $("set-seconds").value = cardio ? 15 : 40;
    }
  }

  function show(view) {
    $("toast").classList.add("hidden");
    document.querySelectorAll(".view").forEach((v) => v.classList.add("hidden"));
    $("view-" + view).classList.remove("hidden");
    document.querySelectorAll(".nav button").forEach((b) =>
      b.classList.toggle("active", b.dataset.view === view)
    );
    window.scrollTo(0, 0);
  }

  // ------------------------------------------------------------ exercises
  async function loadExercises() {
    const data = await api("/api/exercises");
    state.exercises = data.exercises;
    $("set-exercise").replaceChildren(
      ...state.exercises.map((ex) => el("option", { value: ex.id, text: ex.name }))
    );
    syncMeasureField();
  }

  // ------------------------------------------------------------ session
  async function startSession() {
    try {
      const s = await api("/api/sessions", { method: "POST", body: JSON.stringify({}) });
      state.sessionId = s.id;
      localStorage.setItem("badhao_session", String(s.id));
      await renderSession();
    } catch (e) {
      toast("Could not start a session: " + e.message);
    }
  }

  async function renderSession() {
    const s = await api(`/api/sessions/${state.sessionId}`);
    $("today-empty").classList.add("hidden");
    $("today-active").classList.remove("hidden");
    $("session-meta").textContent = "started " + timeOf(s.started_at);

    // substep 4: the plan for this session, and what is next
    state.nextUpName = s.next_up ? s.next_up.name : null;
    state.nextUp = s.next_up || null;
    const nu = $("next-up");
    if (s.next_up) {
      nu.textContent = `Next up: ${s.next_up.name} · set ${s.next_up.sets_done + 1} of ${s.next_up.sets_planned}`;
      nu.classList.remove("hidden");
      if (state.exercises.some((e) => e.id === s.next_up.exercise_id)) {
        $("set-exercise").value = s.next_up.exercise_id;   // pre-pick it in the form
        syncMeasureField();
      }
    } else if (s.plan && s.plan.length) {
      nu.textContent = "Plan complete — finish the session";
      nu.classList.remove("hidden");
    } else {
      nu.classList.add("hidden");
    }

    // timed next-up (a stretch, a plank, a cardio block) -> a countdown that offers to log itself
    const stretchBtn = $("btn-stretch");
    if (s.next_up && s.next_up.duration_seconds) {
      const secs = s.next_up.duration_seconds;
      stretchBtn.textContent = isCardio(s.next_up.exercise_id)
        ? `Start ${Math.round(secs / 60)} min timer`
        : `Start ${secs} s timer`;
      stretchBtn.classList.remove("hidden");
    } else {
      stretchBtn.classList.add("hidden");
    }

    const list = $("sets-list");
    list.replaceChildren();
    if (s.sets.length === 0) {
      list.appendChild(
        el("p", { class: "muted small center", text: "No sets yet — add your first one above." })
      );
    }

    // group the sets by exercise, keeping the order they were first logged in
    const groups = new Map();
    for (const set of s.sets) {
      if (!groups.has(set.exercise_id)) {
        groups.set(set.exercise_id, { name: set.exercise_name, sets: [] });
      }
      groups.get(set.exercise_id).sets.push(set);
    }

    for (const g of groups.values()) {
      const group = el("div", { class: "set-group" }, [
        el("div", { class: "set-group-head" }, [
          el("strong", { text: g.name }),
          el("span", {
            class: "muted small",
            text: `${g.sets.length} set${g.sets.length > 1 ? "s" : ""}`,
          }),
        ]),
      ]);
      for (const set of g.sets) {
        group.appendChild(
          el("div", { class: "set-row" }, [
            el("span", { class: "set-main" }, [
              el("span", {
                class: "kg",
                text:
                  set.duration_seconds != null
                    ? durationLabel(set.duration_seconds, set.exercise_id)
                    : `${fmt(set.weight_kg)} kg`,
              }),
              el("span", { text: set.duration_seconds != null ? "" : `  ×  ${set.reps} reps` }),
            ]),
            el("button", {
              class: "del",
              "aria-label": "Delete set",
              text: "×",
              onclick: () => removeSet(set.id),
            }),
          ])
        );
      }
      list.appendChild(group);
    }

    const tonnage = s.sets.reduce((sum, x) => sum + (x.reps ? x.weight_kg * x.reps : 0), 0);
    const held = s.sets.reduce((sum, x) => sum + (x.duration_seconds || 0), 0);
    $("total-sets").textContent = String(s.sets.length);
    $("total-tonnage").textContent = `${fmt(tonnage)} kg`;
    $("total-time-wrap").classList.toggle("hidden", held === 0);
    $("total-time").textContent = `${held} s`;
  }

  async function addSet(evt) {
    evt.preventDefault();
    if (!state.sessionId) return;
    const exercise_id = $("set-exercise").value;
    const weight_kg = Number($("set-weight").value) || 0;
    const ex = state.exercises.find((e) => e.id === exercise_id);
    const timed = ex && ex.measure === "duration";
    const cardio = timed && ex.kind === "cardio";
    const reps = Number($("set-reps").value);
    // the form takes minutes for a cardio machine, seconds for a hold or a stretch
    const entered = Number($("set-seconds").value);
    const seconds = cardio ? Math.round(entered * 60) : entered;
    if (!exercise_id || !(weight_kg >= 0) || (timed ? !(entered >= 1) : !(reps >= 1))) {
      toast(timed ? (cardio ? "Check the minutes" : "Check the seconds") : "Check the weight and reps");
      return;
    }
    const body = timed
      ? { exercise_id, weight_kg, duration_seconds: seconds, source: "manual" }
      : { exercise_id, weight_kg, reps, source: "manual" };
    const label = timed ? durationLabel(seconds, exercise_id) : `${fmt(weight_kg)} kg × ${reps}`;
    try {
      const res = await api(`/api/sessions/${state.sessionId}/sets`, {
        method: "POST",
        body: JSON.stringify(body),
      });
      toast(res.is_pr ? `PR! ${label}` : `Set added · ${label}`, res.is_pr);
      await renderSession();
      startRest(state.restSeconds, state.nextUpName);
    } catch (e) {
      toast("Could not add the set: " + e.message);
    }
  }

  async function removeSet(setId) {
    try {
      await api(`/api/sets/${setId}`, { method: "DELETE" });
      await renderSession();
    } catch (e) {
      toast("Could not delete: " + e.message);
    }
  }

  async function finishSession() {
    try {
      const s = await api(`/api/sessions/${state.sessionId}/finish`, { method: "POST" });
      stopRest(false);
      localStorage.removeItem("badhao_session");
      state.sessionId = null;
      $("today-active").classList.add("hidden");
      $("today-empty").classList.remove("hidden");
      renderSummary(s);
      show("summary");
    } catch (e) {
      toast("Could not finish the session: " + e.message);
    }
  }

  // ------------------------------------------------------------ summary
  function stat(label, value) {
    return el("div", { class: "stat" }, [
      el("span", { text: label }),
      el("strong", { text: value }),
    ]);
  }

  function renderSummary(s) {
    const view = $("view-summary");
    view.replaceChildren();

    view.appendChild(el("h2", { text: "Session done" }));
    const statCells = [
      stat("Tonnage", `${fmt(s.tonnage_kg)} kg`),
      stat("Sets", String(s.sets)),
      stat("Est. kcal", `≈ ${s.est_kcal}`),
    ];
    if (s.time_seconds) statCells.push(stat("Time", clock(s.time_seconds)));
    view.appendChild(el("div", { class: "stats" }, statCells));
    view.appendChild(
      el("p", {
        class: "muted small",
        text: "Calories are an estimate (MET × body weight × time), not a measurement.",
      })
    );

    view.appendChild(el("h3", { text: "Personal bests" }));
    if (s.prs.length === 0) {
      view.appendChild(
        el("p", { class: "muted small", text: "No PRs today. Next session: ek aur kilo." })
      );
    } else {
      for (const pr of s.prs) {
        let text;
        if (pr.duration_seconds != null) {
          text = pr.previous_best_seconds == null
            ? `${pr.duration_seconds} s · first time`
            : `${pr.duration_seconds} s (was ${pr.previous_best_seconds} s)`;
        } else {
          text = pr.previous_best_kg === null
            ? `${fmt(pr.weight_kg)} kg · first time`
            : `${fmt(pr.weight_kg)} kg (was ${fmt(pr.previous_best_kg)})`;
        }
        view.appendChild(
          el("div", { class: "pr" }, [el("span", { text: pr.name }), el("span", { class: "new", text })])
        );
      }
    }

    view.appendChild(el("h3", { text: "By exercise" }));
    for (const ex of s.per_exercise) {
      const n = `${ex.sets} set${ex.sets > 1 ? "s" : ""}`;
      const detail = ex.time_seconds
        ? `${n} · ${durationLabel(ex.time_seconds, ex.exercise_id)}`
        : `${n} · ${fmt(ex.tonnage_kg)} kg`;
      view.appendChild(
        el("div", { class: "pr" }, [el("span", { text: ex.name }), el("span", { class: "muted", text: detail })])
      );
    }

    view.appendChild(
      el("button", { class: "primary", text: "Back to today", onclick: () => show("today") })
    );
  }

  // ------------------------------------------------------------ coach
  let coachQuery = "";

  let coachSearchTimer = null;

  async function loadCoachList(q = coachQuery) {
    coachQuery = q;
    try {
      const data = await api("/api/exercises" + (q ? `?q=${encodeURIComponent(q)}` : ""));
      // a slow reply for an older query must not overwrite the newer one
      if (q !== $("coach-search").value && q !== "") return;
      const list = $("coach-list");
      list.replaceChildren();
      if (data.count === 0) {
        list.appendChild(
          el("p", {
            class: "muted small center",
            text: 'No lift matches that. Try "bench", "squat", "back" or "quads".',
          })
        );
        return;
      }
      for (const ex of data.exercises) {
        list.appendChild(
          el(
            "button",
            { class: "list-item", onclick: () => openCoach(ex.id) },
            [
              el("div", { text: ex.name }),
              el("div", {
                class: "sub",
                text: [...ex.primary_muscles, ex.equipment].filter(Boolean).join(" · "),
              }),
            ]
          )
        );
      }
    } catch (e) {
      toast("Could not load the library: " + e.message);
    }
  }

  // the 10 Indian languages Mayura covers, plus English
  const LANGUAGES = [
    { code: "en-IN", label: "English" },
    { code: "hi-IN", label: "हिंदी" },
    { code: "ta-IN", label: "தமிழ்" },
    { code: "te-IN", label: "తెలుగు" },
    { code: "bn-IN", label: "বাংলা" },
    { code: "mr-IN", label: "मराठी" },
    { code: "gu-IN", label: "ગુજરાતી" },
    { code: "kn-IN", label: "ಕನ್ನಡ" },
    { code: "ml-IN", label: "മലയാളം" },
    { code: "pa-IN", label: "ਪੰਜਾਬੀ" },
    { code: "od-IN", label: "ଓଡ଼ିଆ" },
  ];

  let coachExercise = null;

  async function openCoach(id) {
    try {
      coachExercise = await api(`/api/exercises/${id}`);
      $("coach-list").classList.add("hidden");
      $("coach-search").classList.add("hidden");
      $("coach-title").classList.add("hidden");
      await renderCoachDetail();
    } catch (e) {
      toast("Could not open that lift: " + e.message);
    }
  }

  async function setCoachLanguage(code) {
    state.lang = code;
    localStorage.setItem("badhao_lang", code);
    await renderCoachDetail();
  }

  async function renderCoachDetail() {
    const ex = coachExercise;
    if (!ex) return;
    const lang = state.lang || "en-IN";

    // Mayura: the cues and the commonest mistake in the chosen language
    let cues = ex.cues;
    let mistake = ex.mistake;
    if (lang !== "en-IN") {
      try {
        const t = await api(`/api/exercises/${ex.id}/translate`, {
          method: "POST",
          body: JSON.stringify({ language_code: lang }),
        });
        cues = t.cues;
        mistake = t.mistake;
      } catch (e) {
        toast("Could not translate: " + e.message);
      }
    }

    const detail = $("coach-detail");
    detail.classList.remove("hidden");
    detail.replaceChildren();

    detail.appendChild(el("button", { class: "back-link", text: "← All exercises", onclick: closeCoach }));
    detail.appendChild(el("h2", { text: ex.name }));
    detail.appendChild(
      el("div", { class: "chips" }, [
        ...ex.primary_muscles.map((m) => el("span", { class: "chip", text: m })),
        ...ex.secondary_muscles.map((m) => el("span", { class: "chip", text: m })),
      ])
    );
    if (ex.equipment) {
      detail.appendChild(el("p", { class: "muted small", text: `Equipment: ${ex.equipment}` }));
    }

    detail.appendChild(
      el(
        "div",
        { class: "lang-row" },
        LANGUAGES.map((l) =>
          el("button", {
            class: "chip-btn lang-chip" + (l.code === lang ? " on" : ""),
            text: l.label,
            onclick: () => setCoachLanguage(l.code),
          })
        )
      )
    );

    detail.appendChild(el("h3", { text: "How to do it" }));
    const cuesBox = el("div", { class: "card" });
    cues.forEach((c, i) => {
      cuesBox.appendChild(
        el("div", { class: "cue" }, [el("span", { class: "n", text: String(i + 1) }), el("span", { text: c })])
      );
    });
    detail.appendChild(cuesBox);

    detail.appendChild(el("h3", { text: "Commonest mistake" }));
    detail.appendChild(el("p", { text: mistake }));

    detail.appendChild(
      el("button", {
        class: "ghost",
        text: "Read the cues aloud",
        onclick: () => speakText(cues.join(". "), lang),
      })
    );

    const weightBox = el("div", { class: "review-box hidden" });
    detail.appendChild(
      el("button", { class: "ghost", text: "What weight next?", onclick: () => nextWeight(weightBox, ex.id) })
    );
    detail.appendChild(weightBox);

    detail.appendChild(
      el("a", {
        class: "video-link",
        href: ex.youtube_url,
        target: "_blank",
        rel: "noopener",
        text: "▶ Watch the video",
      })
    );
  }

  function closeCoach() {
    $("coach-detail").classList.add("hidden");
    $("coach-list").classList.remove("hidden");
    $("coach-search").classList.remove("hidden");
    $("coach-title").classList.remove("hidden");
  }


  // ------------------------------------------------------------ add a lift
  async function autofillLift() {
    const name = $("lift-name").value.trim();
    if (name.length < 2) {
      toast("Type the name of the lift first");
      $("lift-name").focus();
      return;
    }
    const btn = $("btn-lift-autofill");
    btn.disabled = true;
    btn.textContent = "Asking Sarvam 105B…";
    try {
      const r = await api("/api/exercises/autofill", {
        method: "POST",
        body: JSON.stringify({ name }),
      });
      const muscles = [...(r.primary_muscles || []), ...(r.secondary_muscles || [])].join(", ");
      if (muscles) $("lift-muscles").value = muscles;
      if (r.equipment) $("lift-equipment").value = r.equipment;
      if (r.cues && r.cues.length) $("lift-cues").value = r.cues.join("\n");
      if (r.mistake) $("lift-mistake").value = r.mistake;
      toast("Filled by Sarvam 105B — check it and save");
    } catch (e) {
      toast("Could not autofill: " + e.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "Autofill the rest with Sarvam 105B";
    }
  }

  async function addLift(evt) {
    evt.preventDefault();
    const name = $("lift-name").value.trim();
    if (!name) return;
    const split = (v) => v.split(",").map((x) => x.trim()).filter(Boolean);
    try {
      const ex = await api("/api/exercises", {
        method: "POST",
        body: JSON.stringify({
          name,
          primary_muscles: split($("lift-muscles").value),
          equipment: $("lift-equipment").value.trim(),
          cues: $("lift-cues").value.split("\n").map((c) => c.trim()).filter(Boolean),
          mistake: $("lift-mistake").value.trim(),
        }),
      });
      $("form-lift").classList.add("hidden");
      $("form-lift").reset();
      toast("Added " + ex.name);
      await loadExercises();
      $("coach-search").value = "";
      await loadCoachList("");
      await openCoach(ex.id);
    } catch (e) {
      toast("Could not add the lift: " + e.message);
    }
  }


  // ------------------------------------------------------------ plan (substep 1: the level)
  function renderLevel(p) {
    const box = $("plan-level");
    if (!p.level) {
      box.classList.add("hidden");
      return;
    }
    box.classList.remove("hidden");
    box.replaceChildren();
    box.appendChild(el("span", { class: "muted small", text: "Your level" }));
    box.appendChild(el("div", { class: "level-name", text: p.level.toUpperCase() }));
    box.appendChild(el("p", { class: "small", text: p.level_reason || "" }));
    box.appendChild(
      el("p", {
        class: "muted small",
        text: p.level_source === "sarvam-105b" ? "adjusted by Sarvam 105B" : "from your details",
      })
    );
  }

  function fillPlanForm(p) {
    const set = (id, v) => {
      $(id).value = v === null || v === undefined ? "" : v;
    };
    set("plan-age", p.age);
    set("plan-height", p.height_cm);
    set("plan-weight", p.body_weight_kg);
    set("plan-days", p.days_per_week);
    set("plan-exp", p.experience_months);
    if (p.goal) $("plan-goal").value = p.goal;
    $("plan-gender").value = p.gender || "";
  }

  function setPlanFormOpen(open) {
    $("form-plan").classList.toggle("hidden", !open);
    $("btn-edit-plan").classList.toggle("hidden", open);
  }


  function planRow(name, detail, exerciseId) {
    const row = el("div", { class: "plan-row" }, [
      el("span", { text: name }),
      el("span", { class: "muted small", text: detail }),
    ]);
    if (exerciseId) {
      row.appendChild(
        el("button", {
          class: "swap-btn",
          text: "swap",
          title: "Swap this exercise",
          onclick: () => openSwap(row, exerciseId),
        })
      );
    }
    return row;
  }

  // substep 3: "too hard" / "too easy" → pick another lift of the same movement
  function openSwap(row, exerciseId) {
    const next = row.nextElementSibling;
    if (next && next.classList.contains("swap-panel")) {
      next.remove();
      return;
    }
    const panel = el("div", { class: "swap-panel" }, [
      el("span", { class: "muted small", text: "Swap:" }),
      el("button", { class: "chip-btn", text: "Too hard", onclick: () => showAlternatives(panel, exerciseId, "easier") }),
      el("button", { class: "chip-btn", text: "Too easy", onclick: () => showAlternatives(panel, exerciseId, "harder") }),
    ]);
    row.after(panel);
  }

  async function showAlternatives(panel, exerciseId, direction) {
    try {
      const data = await api(`/api/exercises/${exerciseId}/alternatives?direction=${direction}`);
      panel.replaceChildren(el("span", { class: "muted small", text: direction === "easier" ? "Easier:" : "Harder:" }));
      if (!data.options.length) {
        panel.appendChild(el("span", { class: "muted small", text: "nothing to swap in" }));
        return;
      }
      for (const o of data.options) {
        panel.appendChild(
          el("button", { class: "chip-btn alt", text: o.name, onclick: () => applySwap(exerciseId, o.exercise_id) })
        );
      }
    } catch (e) {
      toast("Could not load alternatives: " + e.message);
    }
  }

  async function applySwap(exerciseId, replacementId) {
    try {
      await api("/api/plan/swap", {
        method: "POST",
        body: JSON.stringify({ exercise_id: exerciseId, replacement_id: replacementId }),
      });
      toast("Swapped");
      await loadPlanWeek();
    } catch (e) {
      toast("Could not swap: " + e.message);
    }
  }

  async function resetSwaps() {
    try {
      await api("/api/plan/swaps", { method: "DELETE" });
      toast("Swaps cleared");
      await loadPlanWeek();
    } catch (e) {
      toast("Could not clear swaps: " + e.message);
    }
  }

  const setDetail = (x) => (x.reps != null ? `${x.reps} reps` : `${x.duration_seconds} s`);

  // ------------------------------------------------------------ plan tabs
  let planTab = "generated";   // "split" | "generated" | "custom"
  let splitDraft = null;       // { split: [...], core_mode } — only "Save split" writes it

  function planTabBtn(key, label) {
    return el("button", {
      class: "tab-btn" + (planTab === key ? " on" : ""),
      text: label,
      onclick: () => setPlanTab(key),
    });
  }

  function setPlanTab(tab) {
    const p = state.plan;
    if (tab === "generated" && p && p.mode === "custom") {
      planTab = tab;
      setPlanMode("generated");
      return;
    }
    if (tab === "custom" && p && p.mode !== "custom" && (p.custom_days || []).length) {
      planTab = tab;
      setPlanMode("custom");
      return;
    }
    planTab = tab;
    if (tab !== "split") splitDraft = null;
    renderPlan(state.plan);
  }

  function renderPlan(p) {
    state.plan = p;
    const box = $("plan-week");
    box.replaceChildren();
    $("custom-builder").classList.add("hidden");

    box.appendChild(
      el("div", { class: "plan-tabs" }, [
        planTabBtn("split", "Week split"),
        planTabBtn("generated", "Badhao's plan"),
        planTabBtn("custom", "My own plan"),
      ])
    );

    const body = el("div", { class: "plan-tab-body" });
    box.appendChild(body);

    if (planTab === "split") return renderSplitTab(body, p);
    if (planTab === "custom") return renderCustomTab(body, p);
    return renderGeneratedTab(body, p);
  }

  function renderGeneratedTab(body, p) {
    body.appendChild(
      el("p", {
        class: "muted small",
        text:
          `${p.goal.replace("_", " ")} · ${p.reps} reps per main set · rest ${p.rest_seconds} s · ` +
          `cardio ${p.cardio_min} min`,
      })
    );

    const tweaked = p.tweaks && Object.keys(p.tweaks).length;
    if (tweaked) {
      const t = Object.entries(p.tweaks)
        .map(([k, v]) => `${k.replace("_", " ")} ${v}`)
        .join(" · ");
      body.appendChild(el("p", { class: "muted small", text: `Review tweaks applied: ${t}` }));
    }

    const reviewBox = el("div", { class: "review-box hidden" });
    const langSel = reviewLanguageSelect();
    const actions = [
      langSel,
      el("button", {
        class: "chip-btn",
        text: "Review my plan",
        onclick: () => reviewPlan(reviewBox, langSel.value),
      }),
    ];
    if (p.swaps && Object.keys(p.swaps).length) {
      actions.push(el("button", { class: "chip-btn", text: "Reset swaps", onclick: resetSwaps }));
    }
    if (tweaked) {
      actions.push(el("button", { class: "chip-btn", text: "Clear tweaks", onclick: clearTweaks }));
    }
    body.appendChild(el("div", { class: "day-actions" }, actions));
    body.appendChild(reviewBox);

    for (const d of p.days) body.appendChild(dayCard(d, p));
  }

  function renderCustomTab(body, p) {
    if (p.mode === "custom" && p.days.length) {
      const tweaked = p.tweaks && Object.keys(p.tweaks).length;
      if (tweaked) {
        const t = Object.entries(p.tweaks)
          .map(([k, v]) => `${k.replace("_", " ")} ${v}`)
          .join(" · ");
        body.appendChild(el("p", { class: "muted small", text: `Review tweaks applied: ${t}` }));
      }

      const reviewBox = el("div", { class: "review-box hidden" });
      const langSel = reviewLanguageSelect();
      const actions = [
        langSel,
        el("button", {
          class: "chip-btn",
          text: "Review my plan",
          onclick: () => reviewPlan(reviewBox, langSel.value),
        }),
        el("button", { class: "chip-btn", text: "Add another day", onclick: () => openCustomBuilder() }),
      ];
      if (tweaked) {
        actions.push(el("button", { class: "chip-btn", text: "Clear tweaks", onclick: clearTweaks }));
      }
      body.appendChild(el("div", { class: "day-actions" }, actions));
      body.appendChild(reviewBox);

      p.days.forEach((d, idx) => body.appendChild(dayCard(d, p, idx)));
      return;
    }
    body.appendChild(
      el("p", { class: "muted small", text: "No days in your own plan yet — build one below." })
    );
    openCustomBuilder();
  }

  function dayCard(d, p, customIndex) {
    const card = el("div", { class: "card day-card" });
    const body = el("div", { class: "day-body hidden" });
    const head = el("button", { class: "day-head", type: "button" }, [
      el("strong", { text: `Day ${d.day} · ${d.title}` }),
      el("span", { class: "muted small", text: `≈ ${d.estimated_min} min ▾` }),
    ]);
    head.addEventListener("click", () => body.classList.toggle("hidden"));
    card.appendChild(head);
    const custom = p.mode === "custom";
    const actions = [
      el("button", { class: "chip-btn", text: "Start this day", onclick: () => startDayFromPlan(d) }),
    ];
    if (!custom) {
      actions.push(
        el("button", { class: "chip-btn", text: "Change focus", onclick: () => openFocusPicker(card, d) })
      );
    }
    if (custom && customIndex != null) {
      actions.push(
        el("button", { class: "chip-btn", text: "Remove day", onclick: () => removeCustomDay(customIndex) })
      );
    }
    body.appendChild(el("div", { class: "day-actions" }, actions));

    const section = (title, rows) => {
      if (!rows.length) return;
      body.appendChild(el("div", { class: "plan-section-title", text: title }));
      rows.forEach((r) => body.appendChild(r));
    };

    section("Warm-up", d.warmup.map((w) => planRow(w.name, `${w.duration_seconds} s`)));
    if (d.cardio) section("Cardio", [planRow(d.cardio.name, `${d.cardio.duration_min} min`)]);
    section(
      "Main",
      d.main.map((m) =>
        planRow(m.name, `${m.sets} × ${setDetail(m)} · rest ${m.rest_seconds} s`, custom ? null : m.exercise_id)
      )
    );
    section(
      "Core",
      d.core.map((c) => planRow(c.name, `${c.sets} × ${setDetail(c)}`, custom ? null : c.exercise_id))
    );
    section("Cool-down", d.cooldown.map((w) => planRow(w.name, `${w.duration_seconds} s`)));
    card.appendChild(body);
    return card;
  }

  async function removeCustomDay(idx) {
    const existing = (state.plan && state.plan.custom_days) || [];
    const days = existing.filter((_, i) => i !== idx);
    try {
      await api("/api/plan/custom", { method: "PUT", body: JSON.stringify({ days }) });
      toast("Day removed");
      await loadPlanWeek();
    } catch (e) {
      toast("Could not remove the day: " + e.message);
    }
  }

  async function applyTweaks(tweaks) {
    try {
      await api("/api/plan/tweaks", { method: "POST", body: JSON.stringify({ tweaks }) });
      toast("Plan updated with the review's tweaks");
      await loadPlanWeek();
    } catch (e) {
      toast("Could not apply: " + e.message);
    }
  }

  async function clearTweaks() {
    try {
      await api("/api/plan/tweaks", { method: "DELETE" });
      toast("Tweaks cleared");
      await loadPlanWeek();
    } catch (e) {
      toast("Could not clear: " + e.message);
    }
  }

  function reviewLanguageSelect() {
    const sel = el("select", { class: "review-lang" });
    for (const l of LANGUAGES) {
      const o = el("option", { value: l.code, text: l.label });
      if (l.code === (state.lang || "en-IN")) o.selected = true;
      sel.appendChild(o);
    }
    return sel;
  }

  async function reviewPlan(box, language_code = "en-IN") {
    box.classList.remove("hidden");
    box.replaceChildren(
      el("p", { class: "muted small", text: "Reviewing your week with Token Factory (GLM-5.3 Flash)…" })
    );
    try {
      const r = await api("/api/plan/review", {
        method: "POST",
        body: JSON.stringify({ language_code: language_code || "en-IN" }),
      });
      box.replaceChildren();
      box.appendChild(
        el("p", { class: "small" }, [
          el("strong", { text: `Verdict: ${r.verdict_text || r.verdict}` }),
          el("span", { class: "muted small", text: `  · ${r.model}` }),
        ])
      );
      for (const n of r.notes) box.appendChild(el("p", { class: "small review-note", text: "· " + n }));

      const tw = r.tweaks || {};
      const keys = Object.keys(tw);
      if (keys.length) {
        box.appendChild(
          el("p", {
            class: "muted small",
            text: "Suggested: " + keys.map((k) => `${k.replace("_", " ")} ${tw[k]}`).join(" · "),
          })
        );
        box.appendChild(
          el("button", { class: "primary", text: "Apply to my plan", onclick: () => applyTweaks(tw) })
        );
      }
    } catch (e) {
      box.replaceChildren(el("p", { class: "muted small", text: "Could not review: " + e.message }));
    }
  }

  // ------------------------------------------------------------ substep 4: focus + start a day
  const FOCUS_LABELS = {
    full: "Full body", upper: "Upper", lower: "Lower", push: "Push",
    pull: "Pull", legs: "Legs", core: "Core", arms: "Arms",
  };

  function openFocusPicker(card, d) {
    const open = card.querySelector(".focus-panel");
    if (open) {
      open.remove();
      return;
    }
    const panel = el("div", { class: "swap-panel focus-panel" }, [
      el("span", { class: "muted small", text: "Make this day:" }),
      ...Object.entries(FOCUS_LABELS).map(([key, label]) =>
        el("button", {
          class: "chip-btn alt" + (d.focus === key ? " on" : ""),
          text: label,
          onclick: () => setDayFocus(d.day, key),
        })
      ),
      el("button", { class: "chip-btn", text: "Default", onclick: () => setDayFocus(d.day, "") }),
    ]);
    card.appendChild(panel);
  }

  async function setDayFocus(day, focus) {
    try {
      await api(`/api/plan/day/${day}/focus`, { method: "POST", body: JSON.stringify({ focus }) });
      toast(focus ? `Day ${day}: ${FOCUS_LABELS[focus]} day` : `Day ${day}: back to the plan`);
      await loadPlanWeek();
    } catch (e) {
      toast("Could not change the day: " + e.message);
    }
  }

  async function startDayFromPlan(day) {
    if (state.sessionId) {
      toast("Finish your current session first");
      return;
    }
    const plan = [];
    for (const w of day.warmup)
      plan.push({ exercise_id: w.exercise_id, name: w.name, sets: 1, duration_seconds: w.duration_seconds });
    if (day.cardio)
      plan.push({ exercise_id: day.cardio.exercise_id, name: day.cardio.name, sets: 1,
                  duration_seconds: day.cardio.duration_min * 60 });
    for (const m of day.main)
      plan.push({ exercise_id: m.exercise_id, name: m.name, sets: m.sets, reps: m.reps ?? null,
                  duration_seconds: m.duration_seconds ?? null, rest_seconds: m.rest_seconds ?? null });
    for (const c of day.core)
      plan.push({ exercise_id: c.exercise_id, name: c.name, sets: c.sets, reps: c.reps ?? null,
                  duration_seconds: c.duration_seconds ?? null });
    for (const w of day.cooldown)
      plan.push({ exercise_id: w.exercise_id, name: w.name, sets: 1, duration_seconds: w.duration_seconds });

    try {
      const s = await api("/api/sessions", {
        method: "POST",
        body: JSON.stringify({ note: `Day ${day.day} · ${day.title}`, plan }),
      });
      state.sessionId = s.id;
      localStorage.setItem("badhao_session", String(s.id));
      show("today");
      await renderSession();
      toast("Started · " + day.title);
      // the first "next up" is spoken the moment the day starts — the later ones
      // come from the rest timer
      if (state.nextUpName) {
        const line = `Next up: ${state.nextUpName}`;
        speechUrl(line, "en-IN").catch(() => {});
        sayClip(line, "en-IN");
      }
    } catch (e) {
      toast("Could not start the day: " + e.message);
    }
  }


  // ------------------------------------------------------------ substep 4b: split + own plan
  // ------------------------------------------------------------ week split (a draft; saved on the button)
  let customDraft = [];

  function renderSplitTab(body, p) {
    if (!splitDraft) splitDraft = { split: [...(p.split || [])], core_mode: p.core_mode || "daily" };
    const d = splitDraft;

    body.appendChild(el("p", { class: "muted small", text: "Pick a focus for each day, then save." }));

    const card = el("div", { class: "card" });
    p.days.forEach((day, i) => {
      const sel = el("select", { class: "split-select" });
      for (const [key, label] of Object.entries(FOCUS_LABELS)) {
        const opt = el("option", { value: key, text: label });
        if (key === (d.split[i] || day.focus)) opt.selected = true;
        sel.appendChild(opt);
      }
      sel.addEventListener("change", () => {
        d.split[i] = sel.value;
      });
      card.appendChild(el("div", { class: "split-row" }, [el("span", { text: `Day ${day.day}` }), sel]));
    });

    card.appendChild(
      el("div", { class: "swap-panel" }, [
        el("span", { class: "muted small", text: "Core:" }),
        el("button", {
          class: "chip-btn" + (d.core_mode === "daily" ? " on" : ""),
          text: "Every day",
          onclick: () => {
            d.core_mode = "daily";
            renderPlan(state.plan);
          },
        }),
        el("button", {
          class: "chip-btn" + (d.core_mode === "own_day" ? " on" : ""),
          text: "Own day",
          onclick: () => {
            d.core_mode = "own_day";
            renderPlan(state.plan);
          },
        }),
      ])
    );
    body.appendChild(card);

    body.appendChild(el("button", { class: "primary", text: "Save split", onclick: saveSplit }));
  }

  async function saveSplit() {
    if (!splitDraft) return;
    try {
      await api("/api/plan/split", {
        method: "PUT",
        body: JSON.stringify({ split: splitDraft.split, core_mode: splitDraft.core_mode }),
      });
      splitDraft = null;
      planTab = "generated";     // show the rebuilt week
      toast("Split saved");
      await loadPlanWeek();
    } catch (e) {
      toast("Could not save the split: " + e.message);
    }
  }

  async function setPlanMode(mode) {
    try {
      await api("/api/plan/mode", { method: "POST", body: JSON.stringify({ mode }) });
      await loadPlanWeek();
    } catch (e) {
      toast(e.message);
    }
  }

  function fillCustomExerciseSelect(query = "") {
    const sel = $("custom-exercise");
    const needle = (query || "").trim().toLowerCase();
    // only lifts here — the stretches and the cardio come from the app, not the user
    const lifts = state.exercises.filter((e) => e.kind === "lift");
    const matches = lifts.filter(
      (e) =>
        !needle ||
        `${e.name} ${(e.primary_muscles || []).join(" ")} ${e.equipment || ""}`.toLowerCase().includes(needle)
    );
    sel.replaceChildren(
      ...(matches.length
        ? matches.map((e) => el("option", { value: e.id, text: e.name }))
        : [el("option", { value: "", text: "No lift matches that" })])
    );
    $("custom-no-match").classList.toggle("hidden", !!matches.length);
    $("custom-no-match-text").textContent = matches.length
      ? ""
      : `No lift matches “${(query || "").trim()}” yet — add it in Coach first.`;
    syncCustomMeasure();
  }

  function syncCustomMeasure() {
    const ex = state.exercises.find((e) => e.id === $("custom-exercise").value);
    $("custom-reps-label").textContent = ex && ex.measure === "duration" ? "Seconds" : "Reps";
    $("custom-reps").value = ex && ex.measure === "duration" ? 30 : 10;
  }

  function openCustomBuilder() {
    $("custom-search").value = "";
    fillCustomExerciseSelect();
    customDraft = [];
    renderCustomDraft();
    $("custom-builder").classList.remove("hidden");
    $("custom-builder").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function renderCustomDraft() {
    const list = $("custom-list");
    list.replaceChildren();
    for (const it of customDraft) {
      list.appendChild(
        el("div", { class: "list-item" }, [
          el("div", {}, [
            el("div", { text: it.name }),
            el("div", { class: "sub", text: `${it.sets} × ${it.reps != null ? it.reps + " reps" : it.duration_seconds + " s"}` }),
          ]),
          el("button", {
            class: "del",
            text: "×",
            "aria-label": "Remove",
            onclick: () => {
              customDraft = customDraft.filter((x) => x !== it);
              renderCustomDraft();
            },
          }),
        ])
      );
    }
  }

  function addCustomExercise() {
    const ex = state.exercises.find((e) => e.id === $("custom-exercise").value);
    if (!ex) {
      toast("Search and pick a lift first");
      return;
    }
    const sets = Math.max(1, Number($("custom-sets").value) || 3);
    const n = Math.max(1, Number($("custom-reps").value) || 10);
    const item = { exercise_id: ex.id, name: ex.name, sets };
    if (ex.measure === "duration") item.duration_seconds = n;
    else item.reps = n;
    customDraft.push(item);
    renderCustomDraft();
  }

  async function saveCustomDay() {
    if (!customDraft.length) {
      toast("Add at least one exercise");
      return;
    }
    const existing = (state.plan && state.plan.custom_days) || [];
    const day = {
      title: $("custom-title").value.trim(),
      exercises: customDraft.map(({ exercise_id, sets, reps, duration_seconds }) => ({
        exercise_id, sets, reps: reps ?? null, duration_seconds: duration_seconds ?? null,
      })),
    };
    try {
      await api("/api/plan/custom", {
        method: "PUT",
        body: JSON.stringify({ days: [...existing, day] }),
      });
      $("custom-builder").classList.add("hidden");
      $("custom-title").value = "";
      customDraft = [];
      planTab = "custom";
      toast("Saved your day — tap Add another day for the next one");
      await loadPlanWeek();
    } catch (e) {
      toast("Could not save the day: " + e.message);
    }
  }

  async function loadPlanWeek() {
    try {
      const p = await api("/api/plan");
      renderPlan(p);
    } catch (e) {
      $("plan-week").replaceChildren(
        el("p", { class: "muted small", text: "Save your details above and your week appears here." })
      );
    }
  }

  async function loadPlan() {
    try {
      const p = await api("/api/profile");
      fillPlanForm(p);
      renderLevel(p);
      setPlanFormOpen(!p.level);   // details saved -> the form stays out of the way
      if (p.level) {
        await loadPlanWeek();
      } else {
        $("plan-week").replaceChildren(
          el("p", { class: "muted small", text: "Save your details above and your week appears here." })
        );
      }
    } catch (e) {
      toast("Could not load your details: " + e.message);
    }
  }

  async function savePlan(evt) {
    evt.preventDefault();
    const num = (id) => {
      const v = $(id).value;
      return v === "" ? null : Number(v);
    };
    const body = {
      age: num("plan-age"),
      height_cm: num("plan-height"),
      body_weight_kg: num("plan-weight"),
      days_per_week: num("plan-days"),
      experience_months: num("plan-exp"),
      goal: $("plan-goal").value,
      gender: $("plan-gender").value || null,
    };
    if (body.age === null || body.days_per_week === null || body.experience_months === null) {
      toast("Age, days per week and experience are needed");
      return;
    }
    try {
      const p = await api("/api/profile", { method: "PUT", body: JSON.stringify(body) });
      renderLevel(p);
      setPlanFormOpen(false);
      await loadPlanWeek();
      toast("Saved — level: " + (p.level || "—"));
    } catch (e) {
      toast("Could not save: " + e.message);
    }
  }

  // ------------------------------------------------------------ history
  async function loadHistory() {
    try {
      const data = await api("/api/sessions?limit=20");
      const list = $("history-list");
      list.replaceChildren();
      if (data.sessions.length === 0) {
        list.appendChild(el("p", { class: "muted small center", text: "No sessions yet." }));
        return;
      }
      for (const s of data.sessions) {
        list.appendChild(
          el("div", { class: "list-item" }, [
            el("div", { text: dateOf(s.started_at) }),
            el("div", {
              class: "sub",
              text: `${s.sets} sets · ${fmt(s.tonnage_kg)} kg${s.ended_at ? "" : " · in progress"}`,
            }),
          ])
        );
      }
    } catch (e) {
      toast("Could not load history: " + e.message);
    }
  }


  // ------------------------------------------------------------ voice log
  let recorder = null;
  let chunks = [];
  let voiceTimer = null;
  const VOICE_LIMIT_MS = 30000;   // Saaras REST takes clips up to 30 seconds

  function setVoiceButton(recording) {
    const b = $("btn-voice");
    b.textContent = recording ? "● Recording… tap to stop" : "Speak your set";
    b.classList.toggle("recording", recording);
  }

  async function toggleVoice() {
    if (recorder && recorder.state === "recording") {
      recorder.stop();
      return;
    }
    if (!navigator.mediaDevices || !window.MediaRecorder) {
      toast("This browser cannot record audio");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      chunks = [];
      recorder = new MediaRecorder(stream);
      recorder.ondataavailable = (e) => {
        if (e.data && e.data.size) chunks.push(e.data);
      };
      recorder.onstop = async () => {
        clearTimeout(voiceTimer);
        stream.getTracks().forEach((t) => t.stop());
        // the recorder's mimeType can be "audio/webm;codecs=opus" — Sarvam wants the bare type
        const mime = (recorder.mimeType || "audio/webm").split(";")[0];
        const blob = new Blob(chunks, { type: mime });
        setVoiceButton(false);
        await sendVoice(blob, mime);
      };
      recorder.start();
      setVoiceButton(true);
      clearTimeout(voiceTimer);
      voiceTimer = setTimeout(() => {
        if (recorder && recorder.state === "recording") {
          toast("30 seconds — stopping there");
          recorder.stop();
        }
      }, VOICE_LIMIT_MS);
    } catch (e) {
      toast("Mic permission needed: " + e.message);
    }
  }

  async function sendVoice(blob, mime) {
    const fd = new FormData();
    fd.append("file", blob, mime && mime.includes("mp4") ? "set.mp4" : "set.webm");
    toast("Listening…");
    try {
      const res = await fetch("/api/voice/parse", { method: "POST", body: fd });
      let body = {};
      try {
        body = await res.json();
      } catch (_) {
        /* not json */
      }
      if (!res.ok) throw new Error(body.detail || `voice parse failed (${res.status})`);
      showVoiceResult(body);
    } catch (e) {
      toast("Could not understand that: " + e.message);
    }
  }

  function showVoiceResult(res) {
    const box = $("voice-result");
    box.classList.remove("hidden");
    box.replaceChildren();
    box.appendChild(
      el("p", {
        class: "muted small",
        text:
          `Heard: “${res.transcript || "(nothing)"}”` +
          (res.parser === "llm" ? "  · matched by Sarvam 105B" : ""),
      })
    );
    if (!res.sets || res.sets.length === 0) {
      box.appendChild(
        el("p", {
          class: "small",
          text: "No set found in that. Try: “bench press 60 kg, 3 sets of 8”. If the lift is new, add it in Coach → Add a lift.",
        })
      );
      return;
    }
    for (const s of res.sets) {
      const main = s.duration_seconds != null
        ? durationLabel(s.duration_seconds, s.exercise_id)
        : `${fmt(s.weight_kg)} kg × ${s.reps} reps`;
      const note =
        `${main} · ${s.sets} set${s.sets > 1 ? "s" : ""}` +
        (s.missing && s.missing.length ? ` · check ${s.missing.join(", ")}` : "");
      box.appendChild(
        el("div", { class: "voice-row" }, [
          el("div", {}, [el("strong", { text: s.exercise_name }), el("div", { class: "muted small", text: note })]),
          el("button", { class: "add-btn", text: "Add", onclick: () => addVoiceSets(s) }),
        ])
      );
    }
    box.appendChild(
      el("button", {
        class: "ghost small-btn",
        text: "Dismiss",
        onclick: () => box.classList.add("hidden"),
      })
    );
  }

  async function addVoiceSets(s) {
    try {
      for (let i = 0; i < s.sets; i++) {
        const body = {
          exercise_id: s.exercise_id,
          weight_kg: s.weight_kg,
          source: "voice",
        };
        if (s.duration_seconds != null) body.duration_seconds = s.duration_seconds;
        else body.reps = s.reps;
        await api(`/api/sessions/${state.sessionId}/sets`, {
          method: "POST",
          body: JSON.stringify(body),
        });
      }
      $("voice-result").classList.add("hidden");
      toast(`Added ${s.sets} × ${s.exercise_name}`);
      await renderSession();
      startRest(state.restSeconds, state.nextUpName);
    } catch (e) {
      toast("Could not add: " + e.message);
    }
  }

  // ------------------------------------------------------------ speak
  const speechCache = new Map();

  function speechUrl(text, language_code = "hi-IN") {
    const key = language_code + "|" + text;
    if (!speechCache.has(key)) {
      speechCache.set(
        key,
        (async () => {
          const res = await fetch("/api/speak", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text, language_code }),
          });
          if (!res.ok) {
            let body = {};
            try {
              body = await res.json();
            } catch (_) {}
            throw new Error(body.detail || `speak failed (${res.status})`);
          }
          return URL.createObjectURL(await res.blob());
        })()
      );
    }
    return speechCache.get(key);
  }

  async function sayClip(text, language_code = "hi-IN") {
    try {
      const url = await speechUrl(text, language_code);
      await new Audio(url).play();
    } catch (_) {
      /* a spoken cue is a bonus — never let it break the timer */
    }
  }

  // Sarvam Prism: increase, hold or reduce — a probability, not a sentence
  async function nextWeight(box, exerciseId) {
    box.classList.remove("hidden");
    box.replaceChildren(el("p", { class: "muted small", text: "Asking Sarvam Prism…" }));
    try {
      const r = await api(`/api/exercises/${exerciseId}/next-weight`, { method: "POST" });
      box.replaceChildren();
      box.appendChild(
        el("p", { class: "small" }, [
          el("strong", { text: `Next: ${r.decision}` }),
          el("span", {
            class: "muted small",
            text: `  · ${Math.round((r.confidence || 0) * 100)}% sure · ${r.model}`,
          }),
        ])
      );
      box.appendChild(
        el("p", { class: "muted small", text: `Last best: ${fmt(r.last_best)} kg × ${r.last_reps} reps` })
      );
    } catch (e) {
      box.replaceChildren(el("p", { class: "muted small", text: e.message }));
    }
  }

  async function speakText(text, language_code = "en-IN") {
    toast("Speaking…");
    try {
      const url = await speechUrl(text, language_code);
      await new Audio(url).play();
    } catch (e) {
      toast("Could not speak: " + e.message);
    }
  }


  // ------------------------------------------------------------ stretch / timed-set timer
  let stretchTimer = null;
  let stretchState = null;

  function stopStretchTimer() {
    if (stretchTimer) clearInterval(stretchTimer);
    stretchTimer = null;
    $("stretch-card").classList.add("hidden");
    $("stretch-done").classList.add("hidden");
  }

  function startStretchTimer() {
    const nu = state.nextUp;
    if (!nu || !nu.duration_seconds) return;
    stopStretchTimer();
    stretchState = { exercise_id: nu.exercise_id, name: nu.name, seconds: nu.duration_seconds };
    let remaining = nu.duration_seconds;
    $("stretch-label").textContent = nu.name;
    $("stretch-time").textContent = clock(remaining);
    $("stretch-card").classList.remove("hidden");
    stretchTimer = setInterval(() => {
      remaining -= 1;
      $("stretch-time").textContent = clock(Math.max(remaining, 0));
      if (remaining <= 0) {
        clearInterval(stretchTimer);
        stretchTimer = null;
        $("stretch-card").classList.add("hidden");
        $("stretch-done-text").textContent = `Done with ${stretchState.name}?`;
        $("stretch-done").classList.remove("hidden");
      }
    }, 1000);
  }

  async function logStretch() {
    if (!stretchState || !state.sessionId) return;
    try {
      await api(`/api/sessions/${state.sessionId}/sets`, {
        method: "POST",
        body: JSON.stringify({ exercise_id: stretchState.exercise_id, duration_seconds: stretchState.seconds }),
      });
      toast(`Logged ${stretchState.name} · ${stretchState.seconds} s`);
      stretchState = null;
      stopStretchTimer();
      await renderSession();
      if (state.nextUpName) {
        const line = `Next up: ${state.nextUpName}`;
        speechUrl(line, "en-IN").catch(() => {});
        sayClip(line, "en-IN");
      }
    } catch (e) {
      toast("Could not log it: " + e.message);
    }
  }

  // ------------------------------------------------------------ rest timer
  const rest = { remaining: 0, id: null };

  function renderRest() {
    const left = Math.max(rest.remaining, 0);
    $("rest-time").textContent = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`;
  }

  function stopRest(announce) {
    if (rest.id) clearInterval(rest.id);
    rest.id = null;
    rest.remaining = 0;
    $("rest-card").classList.add("hidden");
    if (announce) toast("Rest over — ek aur set");
  }

  function startRest(seconds, nextUpName) {
    stopRest(false);
    rest.remaining = Math.max(5, Math.round(seconds || 90));
    $("rest-card").classList.remove("hidden");
    renderRest();
    // warm the clips now so the countdown plays on time: 10, 9, 8 ... in English,
    // then the app's tagline when the rest is over
    for (let n = 10; n >= 1; n--) speechUrl(String(n), "en-IN").catch(() => {});
    speechUrl("Rest over. Ek aur set.").catch(() => {});
    if (nextUpName) {
      const line = `Next up: ${nextUpName}`;
      speechUrl(line, "en-IN").catch(() => {});
      sayClip(line, "en-IN");
    }
    rest.id = setInterval(() => {
      rest.remaining -= 1;
      if (rest.remaining >= 1 && rest.remaining <= 10) sayClip(String(rest.remaining), "en-IN");
      if (rest.remaining <= 0) {
        sayClip("Rest over. Ek aur set.");
        stopRest(true);
        return;
      }
      renderRest();
    }, 1000);
  }

  // ------------------------------------------------------------ boot
  // ------------------------------------------------------------ accounts
  let authMode = "login";

  function renderAuthButton() {
    const signedIn = !!state.user;
    $("user-chip").textContent = signedIn ? state.user.username : "";
    $("user-chip").classList.toggle("hidden", !signedIn);
    $("btn-signout").classList.toggle("hidden", !signedIn);
    $("btn-auth").classList.toggle("hidden", signedIn);
  }

  function renderAuth() {
    const signup = authMode === "signup";
    $("auth-title").textContent = signup ? "Create your account" : "Sign in";
    $("auth-username-wrap").classList.toggle("hidden", !signup);
    $("auth-ident-label").textContent = signup ? "Email" : "Email or username";
    $("auth-submit").textContent = signup ? "Create account" : "Sign in";
    $("btn-auth-switch").textContent = signup
      ? "Already have an account? Sign in"
      : "New here? Create an account";
  }

  function openAuth(mode) {
    authMode = mode || "login";
    renderAuth();
    show("auth");
  }

  function gateToAuth() {
    document.body.classList.add("signed-out");
    document.querySelectorAll(".view").forEach((v) => v.classList.add("hidden"));
    renderAuth();
    $("view-auth").classList.remove("hidden");
  }

  async function submitAuth(evt) {
    evt.preventDefault();
    try {
      const r =
        authMode === "signup"
          ? await api("/api/auth/signup", {
              method: "POST",
              body: JSON.stringify({
                email: $("auth-ident").value.trim(),
                username: $("auth-username").value.trim(),
                password: $("auth-password").value,
              }),
            })
          : await api("/api/auth/login", {
              method: "POST",
              body: JSON.stringify({
                identifier: $("auth-ident").value.trim(),
                password: $("auth-password").value,
              }),
            });
      state.user = r.user;
      renderAuthButton();
      $("auth-password").value = "";
      toast(authMode === "signup" ? `Welcome, ${r.user.username}` : `Signed in as ${r.user.username}`);
      document.body.classList.remove("signed-out");
      show("today");
      await afterAuthChange();
    } catch (e) {
      toast(e.message);
    }
  }

  async function logout() {
    try {
      await api("/api/auth/logout", { method: "POST" });
    } catch (_) {}
    state.user = null;
    renderAuthButton();
    toast("Signed out");
    await afterAuthChange();
    gateToAuth();
  }

  async function afterAuthChange() {
    // the data now belongs to someone else (or nobody) — re-read what is on screen
    const saved = localStorage.getItem("badhao_session");
    state.sessionId = saved ? Number(saved) : null;
    if (state.sessionId) {
      try {
        await renderSession();
        return;
      } catch (_) {
        state.sessionId = null;
        localStorage.removeItem("badhao_session");
      }
    }
    $("today-active").classList.add("hidden");
    $("today-empty").classList.remove("hidden");
  }

  async function boot() {
    state.lang = localStorage.getItem("badhao_lang") || "en-IN";
    try {
      await loadExercises();
    } catch (e) {
      toast("Could not load exercises: " + e.message);
    }

    try {
      const p = await api("/api/profile");
      state.restSeconds = p.rest_seconds || 90;
    } catch (_) {
      state.restSeconds = 90;
    }

    try {
      const me = await api("/api/auth/me");
      state.user = me.user;
      $("btn-google").classList.toggle("hidden", !me.google);
    } catch (_) {
      state.user = null;
    }
    renderAuthButton();

    if (new URLSearchParams(location.search).get("auth_error")) {
      toast("Google sign-in was cancelled");
      history.replaceState(null, "", "/");
    }

    const saved = localStorage.getItem("badhao_session");
    if (saved) {
      state.sessionId = Number(saved);
      try {
        await renderSession();
      } catch (_) {
        state.sessionId = null;
        localStorage.removeItem("badhao_session");
      }
    }

    $("btn-auth").addEventListener("click", () => openAuth("login"));
    $("btn-signout").addEventListener("click", logout);
    $("form-auth").addEventListener("submit", submitAuth);
    $("btn-auth-switch").addEventListener("click", () =>
      openAuth(authMode === "signup" ? "login" : "signup")
    );

    $("btn-stretch").addEventListener("click", startStretchTimer);
    $("stretch-stop").addEventListener("click", () => {
      stretchState = null;
      stopStretchTimer();
    });
    $("stretch-yes").addEventListener("click", logStretch);
    $("stretch-no").addEventListener("click", () => {
      stretchState = null;
      stopStretchTimer();
    });

    $("btn-start").addEventListener("click", startSession);
    $("btn-voice").addEventListener("click", toggleVoice);
    $("form-set").addEventListener("submit", addSet);
    $("set-exercise").addEventListener("change", syncMeasureField);
    $("btn-finish").addEventListener("click", finishSession);
    $("form-plan").addEventListener("submit", savePlan);
    $("custom-exercise").addEventListener("change", syncCustomMeasure);
    $("custom-search").addEventListener("input", (e) => fillCustomExerciseSelect(e.target.value));
    $("btn-custom-to-coach").addEventListener("click", () => {
      const q = $("custom-search").value.trim();
      show("coach");
      $("form-lift").classList.remove("hidden");
      $("lift-name").value = q;
      $("lift-name").focus();
      $("form-lift").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    $("btn-custom-add").addEventListener("click", addCustomExercise);
    $("btn-custom-save").addEventListener("click", saveCustomDay);
    $("btn-custom-cancel").addEventListener("click", () => {
      $("custom-builder").classList.add("hidden");
      customDraft = [];
    });
    $("btn-edit-plan").addEventListener("click", () => {
      setPlanFormOpen(true);
      $("plan-age").focus();
    });
    $("rest-minus").addEventListener("click", () => {
      rest.remaining = Math.max(5, rest.remaining - 15);
      renderRest();
    });
    $("rest-plus").addEventListener("click", () => {
      rest.remaining += 15;
      renderRest();
    });
    $("rest-skip").addEventListener("click", () => stopRest(false));
    $("coach-search").addEventListener("input", (e) => {
      const q = e.target.value;
      clearTimeout(coachSearchTimer);
      coachSearchTimer = setTimeout(() => loadCoachList(q), 250);
    });
    $("btn-add-lift").addEventListener("click", () => $("form-lift").classList.toggle("hidden"));
    $("btn-lift-close").addEventListener("click", () => {
      $("form-lift").classList.add("hidden");
      $("form-lift").reset();
    });
    $("btn-lift-autofill").addEventListener("click", autofillLift);
    $("form-lift").addEventListener("submit", addLift);

    document.querySelectorAll(".nav button").forEach((b) => {
      b.addEventListener("click", () => {
        const view = b.dataset.view;
        show(view);
        if (view === "coach" && $("coach-detail").classList.contains("hidden")) loadCoachList();
        if (view === "plan") loadPlan();
        if (view === "history") loadHistory();
      });
    });

    if (!state.user) gateToAuth();   // everything sits behind the sign-in page
  }

  boot();

  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    });
  }
})();
