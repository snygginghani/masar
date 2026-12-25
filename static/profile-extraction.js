let pendingCV = null;
let extracting = false;
let profileVersion = null;

function showSetup(visible) {
  $(".app-shell").inert = visible;
  $("#onboarding").hidden = !visible;
  if (visible) {
    $("#manual").hidden = Boolean(appState.profile);
    $("#explore").textContent = appState.profile || pendingCV ? "Back to details" : "Explore first";
    $(".quick-start h1").focus();
  }
}

function renderQuickProfile() {
  const online = appState.integrations.openrouter_connected;
  const ready = appState.profile?.cv_ready;
  const provider = appState.integrations.ai_provider || "OpenRouter";
  $("#match-file").textContent = ready ? appState.profile.cv_filename : "Start with your CV";
  $("#match-now").textContent = !ready ? "Upload CV" : appState.integrations.ai_connected ? "Match from CV" : "Connect AI";
  $("#new-match").hidden = !ready;
  $("#details-match").hidden = !ready;
  if (!matching && !searchInProgress) {
    $("#match-note").textContent = !ready ? "No form required." : !appState.integrations.ai_connected ?
      "Connect an AI provider to search." : matchDisclosure();
  }
  const local = $("#local-only");
  local.disabled = !appState.integrations.ai_connected;
  local.closest("label").hidden = local.disabled;
  const disclosure = "Autofill sends CV text to OpenRouter and its model provider. Usage charges may apply.";
  $(".quick-start .upload-notice").textContent = local.disabled
    ? "Local mode. Connect OpenRouter in Settings for AI suggestions."
    : local.checked ? "Only this computer will read your CV." : "Choosing a CV saves it locally and starts matching. " + matchDisclosure();
  $(".quick-fill .upload-notice").textContent = online ? disclosure + " " + matchDisclosure() : "Connect OpenRouter in Settings for AI suggestions.";
  $("#extract-profile").hidden = !(pendingCV || appState.profile?.cv_ready);
  $("#extract-profile").textContent = !online ? "Connect OpenRouter" : pendingCV ? "Autofill from new CV" : "Autofill from saved CV";
  if (pendingCV) {
    $("#cv-state").hidden = false;
    $("#cv-state").textContent = "Preview · " + pendingCV.name;
  }
}

function showSuggestions(result, before) {
  const form = $("#profile-form");
  $$(".cv-hint", form).forEach(node => node.remove());
  const items = [...result.suggestions];
  $(".more-fields").open = items.some(item => $(".more-fields").contains(form.elements.namedItem(item.field)));
  const value = key => items.find(item => item.field === key)?.value || form.elements[key]?.value;
  const idea = (field, text) => {
    if (text && !value(field)) items.push({field, value:text, idea:true});
  };
  idea("disciplines", value("degree"));
  idea("search_locations", value("city") || value("country"));
  idea("preferred_roles", result.role_ideas?.join(", ") ||
    (value("disciplines") ? value("disciplines").split(",")[0] + " intern" : ""));
  let filled = 0, alternatives = 0;
  for (const item of items) {
    const input = form.elements.namedItem(item.field);
    if (!input || input.value === item.value) continue;
    const hint = document.createElement("details");
    hint.className = "cv-hint";
    const summary = document.createElement("summary");
    const change = document.createElement("button");
    change.type = "button";
    change.className = "text-button";
    const original = input.value;
    const replace = () => {
      input.value = item.value;
      dirtyForms.add(form.id);
      summary.textContent = item.idea ? "Search idea · edit or remove" : "From CV · see source";
      change.textContent = original ? "Restore previous value" : "Remove suggestion";
      change.onclick = () => { input.value = original; hint.remove(); };
    };
    if (!original && !before[item.field]) { replace(); filled++; }
    else {
      alternatives++;
      summary.textContent = "Suggested · " + item.value;
      change.textContent = "Use suggestion";
      change.onclick = replace;
    }
    const quote = document.createElement("p");
    quote.textContent = item.evidence || "An optional starting point for your search.";
    hint.append(summary, quote, change);
    input.after(hint);
    input.addEventListener("input", () => hint.remove(), {once:true});
  }
  $("#extraction-status").textContent = [result.notice, filled + " fields filled", alternatives + " alternatives",
    "Edit any value before saving. All edits are optional."].filter(Boolean).join(" · ");
}

async function previewProfile(file, ai) {
  if (extracting) return;
  const form = $("#profile-form");
  const before = Object.fromEntries(new FormData(form));
  const edits = new Set();
  const track = event => edits.add(event.target.name);
  form.addEventListener("input", track);
  const status = $("#extraction-status");
  if (file && file !== pendingCV && pendingCV) {
    if (!confirm("Replace the pending CV? Remove old suggestions before saving if they no longer apply.")) return;
  }
  const version = appState.profile?.updated_at || null;
  const model = $("#extraction-model").value;
  showSetup(false);
  navigate("profile");
  extracting = true;
  status.textContent = ai ? "Reading your CV and preparing suggestions…" : "Reading your CV locally…";
  $(".quick-fill").setAttribute("aria-busy","true");
  const controls = $$(".quick-save button, #cv-input, #restart-upload, #extract-profile");
  controls.forEach(control => control.disabled = true);
  try {
    let result;
    if (file) {
      const data = new FormData();
      data.append("file", file);
      data.append("consent", String(ai));
      data.append("model", model);
      result = await api("/api/cv/preview", {method:"POST", body:data});
      pendingCV = file;
      dirtyForms.add(form.id);
    } else {
      result = await api("/api/profile/extract", {method:"POST", body:JSON.stringify({consent:true, model})});
    }
    profileVersion = version;
    edits.forEach(key => before[key] = "edited");
    showSuggestions(result, before);
    renderQuickProfile();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    form.removeEventListener("input", track);
    extracting = false;
    $(".quick-fill").removeAttribute("aria-busy");
    controls.forEach(control => control.disabled = false);
  }
}

async function submitProfile(event) {
  event.preventDefault();
  if (extracting) return;
  const form = event.currentTarget;
  const search = event.submitter === $("#save-search");
  if (search && !form.elements.ai_consent.checked) {
    form.elements.ai_consent.focus();
    return toast("Allow CV matching first", "Check the matching box above or choose Save profile.", "error");
  }
  if (search && !pendingCV && !appState.profile?.cv_ready) {
    return toast("Choose a CV first", "Matching requires a readable CV.", "error");
  }
  const button = event.submitter || $(".quick-save button");
  setButtonBusy(button, true, "Saving");
  form.inert = true;
  try {
    if (profileVersion !== null || pendingCV) {
      const current = await api("/api/state");
      if ((current.profile?.updated_at || null) !== profileVersion)
        throw new Error("Your saved profile changed. Refresh and preview the CV again.");
    }
    if (pendingCV) {
      const data = new FormData();
      data.append("file", pendingCV);
      data.append("profile", JSON.stringify(formProfile(form)));
      await api("/api/cv", {method:"POST", body:data});
    } else await saveProfile(form);
    cvMatchVersion = "";
    pendingCV = null;
    profileVersion = null;
    dirtyForms.delete(form.id);
    $$(".cv-hint", form).forEach(node => node.remove());
    $("#extraction-status").textContent = "";
    if (search) $$("#job-keywords,#job-location,#job-discipline,#job-country").forEach(el => el.value = "");
    await refreshState();
    $("#profile-save-status").textContent = "Saved";
    if (search) {
      form.inert = false;
      navigate("discover");
      await discoverLiveJobs();
    } else toast("Profile saved", "Your changes are ready for matching.");
  } catch (error) { toast("Profile error", error.message, "error"); }
  finally { form.inert = false; setButtonBusy(button, false); }
}

async function checkEmails(event) {
  const button = event.currentTarget;
  const report = $("#email-report");
  button.closest(".view").querySelector(button.id === "check-emails" ? "#jobs-list" : "#application-list").before(report);
  const other = button.id === "check-emails" ? $("#check-drafts") : $("#check-emails");
  other.disabled = true;
  setButtonBusy(button, true, "Checking sources");
  report.hidden = false;
  report.textContent = "Checking published addresses across saved opportunities…";
  try {
    const {results, pages} = await api("/api/jobs/check-emails", {method:"POST", body:"{}"});
    if (!results.length) {
      report.textContent = "No business emails yet. Search roles with recruiting contacts enabled or find contacts for saved companies.";
      return;
    }
    const found = results.filter(item => item.status === "published");
    const labels = {published:"On source page", missing:"Not found", unavailable:"Source unavailable"};
    report.innerHTML = '<div class="quick-links"><h3>' + found.length + ' of ' + results.length +
      ' contacts confirmed on ' + pages + ' pages</h3><button type="button" class="text-button" id="copy-emails">Copy confirmed emails</button></div>' +
      '<p>Publication only. Inbox delivery is unknown. No messages sent.</p>' +
      results.map(item => '<div class="email-line"><strong>' + escapeHTML(item.company) + '</strong><span>' +
        escapeHTML(item.email) + '</span><span>' + labels[item.status] + '</span>' +
        (item.url ? '<a class="source-link" target="_blank" rel="noreferrer" href="' + escapeHTML(item.url) + '">Source ↗</a>' : '') + '</div>').join("");
    $("#copy-emails").hidden = !found.length;
    $("#copy-emails").onclick = async () => {
      try {
        await navigator.clipboard.writeText([...new Set(found.map(item => item.email))].join(", "));
        toast("Copied", "Published email addresses copied.");
      } catch { toast("Clipboard unavailable", "Select the emails to copy them manually.", "error"); }
    };
  } catch (error) { report.textContent = error.message; }
  finally { other.disabled = false; setButtonBusy(button, false); }
}

function bindQuickProfile() {
  $("#check-emails").onclick = $("#check-drafts").onclick = checkEmails;
  $("#profile-form").addEventListener("input", () => $("#profile-save-status").textContent = "");
  $("#local-only").onchange = renderQuickProfile;
  $("#explore").onclick = () => { showSetup(false); navigate(appState.profile || pendingCV ? "profile" : "discover"); };
  $("#manual").onclick = () => { showSetup(false); navigate("settings"); };
  $("#match-now").onclick = $("#details-match").onclick = () => startMatch();
  $("#new-match").onclick = () => showSetup(true);
  $("#restart-upload").onclick = () => showSetup(true);
  $("#profile-form").onsubmit = submitProfile;
  $("#extract-profile").onclick = () => appState.integrations.openrouter_connected ?
    previewProfile(pendingCV, true) : navigate("settings");
  $("#extraction-prices").onclick = async () => {
    const note = $("#extraction-price-note");
    try {
      const data = await api("/api/profile/extraction-options");
      note.textContent = data.models.map(m => m.label + " $" + m.input_per_million + " / $" + m.output_per_million).join(" · ") + " per million input / output tokens.";
    } catch (e) { note.textContent = e.message; }
  };
  $("#cv-input").onclick = () => showSetup(true);
  {
    const input = $("#start-file");
    const zone = input.closest("label");
    const accept = file => {
      if (file) startMatch(file);
      input.value = "";
    };
    input.onchange = () => accept(input.files[0]);
    zone.ondragover = event => { event.preventDefault(); zone.classList.add("is-dragging"); };
    zone.ondragleave = () => zone.classList.remove("is-dragging");
    zone.ondrop = event => { event.preventDefault(); zone.classList.remove("is-dragging"); accept(event.dataTransfer.files[0]); };
  }
}

let cvMatchVersion = "";
let matching = false;
let matchSummary = "";

function matchDisclosure() {
  const ai = appState.integrations;
  const targets = ai.openrouter_connected && ai.ai_provider !== "openrouter"
    ? "OpenRouter and " + ai.ai_provider : ai.ai_provider || "your AI provider";
  return "Matching uses CV text with " + targets + " and web search. Usage charges may apply.";
}

async function startMatch(file = null) {
  if (matching || extracting || searchInProgress) return;
  if (!file && !appState.profile?.cv_ready) return showSetup(true);
  if (!file && !appState.integrations.ai_connected) return navigate("settings");
  const replace = Boolean(file && appState.profile);
  if (replace && !confirm("Replace the current CV and its details with this file? Unsent drafts will need approval again.")) return;
  const live = appState.integrations.ai_connected && (!file || !$("#local-only").checked);
  const data = new FormData();
  if (file) data.append("file", file);
  data.append("replace", String(replace));
  data.append("consent", String(Boolean(live && appState.integrations.openrouter_connected)));
  data.append("model", $("#extraction-model").value);
  matching = true;
  showSetup(false);
  navigate("discover");
  const note = $("#match-note");
  note.textContent = "Reading your CV…";
  const controls = $$("#match-now,#new-match,#details-match,#restart-upload,#cv-input,#extract-profile,#discover-button,.quick-save button");
  controls.forEach(button => button.disabled = true);
  setButtonBusy($("#match-now"), true, "Reading CV");
  try {
    const result = await api("/api/cv/start", {method:"POST", body:data});
    if (file) {
      dirtyForms.delete("profile-form");
      $("#profile-form").reset();
      $$(".cv-hint").forEach(hint => hint.remove());
      $("#extraction-status").textContent = "";
      pendingCV = profileVersion = null;
      await refreshState();
    }
    const facts = result.facts;
    const roles = facts.preferred_roles || result.role_ideas?.length && result.role_ideas || facts.skills?.slice(0,4) || [];
    const city = facts.search_locations?.[0] || facts.city || (facts.country ? "" : "Remote");
    $("#job-location").value = city;
    $("#job-country").value = facts.country || "";
    $("#job-keywords").value = roles.join(", ");
    $("#job-discipline").value = facts.disciplines?.join(", ") || facts.degree || "";
    cvMatchVersion = live ? result.version : "";
    if (!live) {
      note.textContent = "CV saved locally. Choose Match from CV when ready to use AI.";
      return;
    }
    const topic = roles.slice(0,3).join(", ") || $("#job-discipline").value || "CV skills";
    matchSummary = [result.notice ? "Basic extraction only" : "", !facts.preferred_roles && result.role_ideas?.length ? "Search ideas — " + topic : topic, city, facts.country].filter(Boolean).join(" · ");
    note.textContent = matchSummary + " · Finding roles and checking sources…";
    $("#include-contacts").checked = true;
    $("#include-outreach").checked = true;
    setButtonBusy($("#match-now"), false);
    setButtonBusy($("#match-now"), true, "Finding roles");
    await discoverLiveJobs(cvMatchVersion);
  } catch (error) {
    note.textContent = error.message;
  } finally {
    matching = false;
    controls.forEach(button => button.disabled = false);
    setButtonBusy($("#match-now"), false);
    $("#match-now").textContent = !appState.profile?.cv_ready ? "Upload CV" : appState.integrations.ai_connected ? "Match from CV" : "Connect AI";
  }
}
