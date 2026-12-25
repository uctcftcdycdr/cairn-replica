const state = {
  projects: [],
  selectedId: null,
  board: null,
  filter: "all",
};

const projectNav = document.querySelector("#project-nav");
const projectView = document.querySelector("#project-view");
const projectDialog = document.querySelector("#project-dialog");
const entryDialog = document.querySelector("#entry-dialog");
const toast = document.querySelector("#toast");
let toastTimer;

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...options.headers,
    },
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `Request failed (${response.status})`);
  return result;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}

function showToast(message, isError = false) {
  toast.textContent = message;
  toast.classList.toggle("error", isError);
  toast.classList.add("visible");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => toast.classList.remove("visible"), 3200);
}

function countEntries(project) {
  return Number(project.entry_count || 0);
}

function render() {
  renderNavigation();
  renderSummary();
  renderProjectView();
}

function renderNavigation() {
  if (!state.projects.length) {
    projectNav.innerHTML = '<p class="nav-empty">Your projects will appear here.</p>';
    return;
  }
  projectNav.innerHTML = state.projects.map((project) => `
    <button class="project-nav-item ${project.id === state.selectedId ? "selected" : ""} ${project.status === "completed" ? "completed" : ""}"
      type="button" data-project-id="${escapeHtml(project.id)}">
      <span class="nav-project-dot" aria-hidden="true"></span>
      <span class="project-nav-name">${escapeHtml(project.title)}</span>
    </button>
  `).join("");
}

function renderSummary() {
  const active = state.projects.filter((project) => project.status === "active").length;
  const entries = state.projects.reduce((sum, project) => sum + countEntries(project), 0);
  document.querySelector("#active-count").textContent = String(active);
  document.querySelector("#entry-count").textContent = String(entries);
}

function renderProjectView() {
  const project = state.projects.find((item) => item.id === state.selectedId);
  if (!project || !state.board) {
    document.querySelector("#section-title").textContent = "Projects";
    document.querySelector("#section-count").textContent = String(state.projects.length);
    projectView.innerHTML = state.projects.length ? renderProjectGrid() : renderEmptyState();
    return;
  }

  document.querySelector("#section-title").textContent = "Project board";
  document.querySelector("#section-count").textContent = String(state.board.entries.length);
  const entries = state.board.entries.filter((entry) => state.filter === "all" || entry.kind === state.filter);
  const entryList = entries.length
    ? entries.map(renderEntry).join("")
    : `<div class="board-empty">${state.board.entries.length ? "No entries in this view yet." : "Nothing on the board yet. Add the first fact, intent, or hint."}</div>`;

  projectView.innerHTML = `
    <button class="back-to-projects" id="back-to-projects" type="button">← All projects</button>
    <div class="detail-header">
      <div class="detail-header-row">
        <div>
          <p class="eyebrow"><span class="eyebrow-line"></span> ${project.status === "completed" ? "COMPLETED TRAIL" : "ACTIVE TRAIL"}</p>
          <h3>${escapeHtml(project.title)}</h3>
          <p class="detail-goal"><strong>Goal</strong> &nbsp;${escapeHtml(project.goal)}</p>
          <div class="detail-origin"><strong>Starting point</strong><span>${escapeHtml(project.origin)}</span></div>
        </div>
        <div class="detail-actions">
          ${entryAction("fact", "＋", "Add fact")}
          ${entryAction("intent", "↗", "Add intent")}
          ${entryAction("hint", "✳", "Add hint")}
          ${project.status === "active" ? '<button class="button button-quiet button-small" id="complete-project" type="button">Mark complete</button>' : ""}
        </div>
      </div>
    </div>
    <div class="board-toolbar">
      <span class="board-toolbar-label">The board <span aria-hidden="true">·</span> ${state.board.entries.length} ${state.board.entries.length === 1 ? "entry" : "entries"}</span>
      <div class="filter-group" role="group" aria-label="Filter board entries">
        ${filterButton("all", "All")}
        ${filterButton("fact", "Facts")}
        ${filterButton("intent", "Intents")}
        ${filterButton("hint", "Hints")}
      </div>
    </div>
    <div class="entry-list">${entryList}</div>
  `;
}

function entryAction(kind, icon, label) {
  return `<button class="button button-small button-${kind}" type="button" data-add-kind="${kind}"><span aria-hidden="true">${icon}</span>${label}</button>`;
}

function filterButton(value, label) {
  return `<button class="filter-button ${state.filter === value ? "active" : ""}" type="button" data-filter="${value}" aria-pressed="${state.filter === value}">${label}</button>`;
}

function renderEntry(entry) {
  const symbols = { fact: "✓", intent: "↗", hint: "✳" };
  const date = new Date(entry.created_at);
  const timestamp = Number.isNaN(date.getTime())
    ? ""
    : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
  return `
    <article class="entry-item">
      <span class="entry-icon ${escapeHtml(entry.kind)}" aria-hidden="true">${symbols[entry.kind] || "•"}</span>
      <div class="entry-body">
        <p class="entry-kind">${escapeHtml(entry.kind)}</p>
        <p class="entry-content">${escapeHtml(entry.content)}</p>
      </div>
      <div class="entry-meta">${escapeHtml(entry.source)}${timestamp ? ` · ${escapeHtml(timestamp)}` : ""}</div>
    </article>
  `;
}

function renderProjectGrid() {
  return `<div class="project-grid">${state.projects.map((project) => `
    <article class="project-card" tabindex="0" role="button" data-project-id="${escapeHtml(project.id)}" aria-label="Open ${escapeHtml(project.title)}">
      <div class="project-card-top">
        <h3 class="project-card-title">${escapeHtml(project.title)}</h3>
        <span class="project-status ${project.status === "completed" ? "completed" : ""}">${project.status === "completed" ? "Complete" : "In progress"}</span>
      </div>
      <p class="project-card-goal">${escapeHtml(project.goal)}</p>
      <div class="project-card-bottom">
        <span>${escapeHtml(project.origin)}</span>
        <span class="entry-count">${countEntries(project)} ${countEntries(project) === 1 ? "entry" : "entries"}</span>
      </div>
    </article>
  `).join("")}</div>`;
}

function renderEmptyState() {
  return `
    <div class="empty-state">
      <span class="empty-mark" aria-hidden="true">⌁</span>
      <h3>Your first trail starts here.</h3>
      <p>Every exploration needs a starting point and a goal. Create a project and let the board take shape.</p>
      <button class="button button-primary" type="button" data-open-project>Create your first project <span aria-hidden="true">→</span></button>
    </div>
  `;
}

async function refreshProjects(preferredId = state.selectedId) {
  const result = await api("/projects");
  state.projects = result.projects;
  const storedId = window.localStorage.getItem("cairn-selected-project");
  state.selectedId = state.projects.some((project) => project.id === preferredId)
    ? preferredId
    : state.projects.some((project) => project.id === storedId) ? storedId : null;
  if (state.selectedId) {
    state.board = await api(`/projects/${encodeURIComponent(state.selectedId)}/board`);
    window.localStorage.setItem("cairn-selected-project", state.selectedId);
  } else {
    state.board = null;
    window.localStorage.removeItem("cairn-selected-project");
  }
  render();
}

function openProjectDialog() {
  document.querySelector("#project-error").textContent = "";
  document.querySelector("#project-form").reset();
  projectDialog.showModal();
  document.querySelector("#project-title").focus();
}

document.querySelector("#new-project").addEventListener("click", openProjectDialog);
document.querySelector("#new-project-side").addEventListener("click", openProjectDialog);
projectView.addEventListener("click", async (event) => {
  const openButton = event.target.closest("[data-open-project]");
  if (openButton) return openProjectDialog();

  if (event.target.closest("#back-to-projects")) {
    state.selectedId = null;
    state.board = null;
    window.localStorage.removeItem("cairn-selected-project");
    render();
    return;
  }

  const card = event.target.closest("[data-project-id]");
  if (card) {
    if (card.matches(".project-card") && event.type === "click") {
      state.selectedId = card.dataset.projectId;
      state.filter = "all";
      await refreshProjects(state.selectedId);
      return;
    }
  }

  const filter = event.target.closest("[data-filter]");
  if (filter) {
    state.filter = filter.dataset.filter;
    renderProjectView();
    return;
  }

  const addButton = event.target.closest("[data-add-kind]");
  if (addButton) {
    const kind = addButton.dataset.addKind;
    document.querySelector("#entry-kind").value = kind;
    document.querySelector("#entry-dialog-title").textContent = `Add a ${kind}`;
    document.querySelector("#entry-content-label").textContent = ({
      fact: "What have you confirmed?",
      intent: "What direction should be explored?",
      hint: "What should the team keep in mind?",
    })[kind];
    document.querySelector("#entry-content").value = "";
    document.querySelector("#entry-error").textContent = "";
    entryDialog.showModal();
    document.querySelector("#entry-content").focus();
    return;
  }

  if (event.target.closest("#complete-project")) {
    try {
      await api(`/projects/${encodeURIComponent(state.selectedId)}/complete`, { method: "POST" });
      await refreshProjects(state.selectedId);
      showToast("Project marked complete.");
    } catch (error) {
      showToast(error.message, true);
    }
  }
});

projectView.addEventListener("keydown", async (event) => {
  const card = event.target.closest(".project-card");
  if (card && (event.key === "Enter" || event.key === " ")) {
    event.preventDefault();
    await refreshProjects(card.dataset.projectId);
  }
});

projectNav.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-project-id]");
  if (!button) return;
  state.filter = "all";
  try {
    await refreshProjects(button.dataset.projectId);
  } catch (error) {
    showToast(error.message, true);
  }
});

document.querySelector("#project-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const submit = event.currentTarget.querySelector('[type="submit"]');
  submit.disabled = true;
  try {
    const project = await api("/projects", {
      method: "POST",
      body: JSON.stringify({
        title: form.get("title"),
        origin: form.get("origin"),
        goal: form.get("goal"),
      }),
    });
    projectDialog.close();
    state.filter = "all";
    await refreshProjects(project.id);
    showToast("Your new project is ready.");
  } catch (error) {
    document.querySelector("#project-error").textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});

document.querySelector("#entry-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget);
  const kind = String(form.get("kind"));
  const submit = event.currentTarget.querySelector('[type="submit"]');
  submit.disabled = true;
  try {
    await api(`/projects/${encodeURIComponent(state.selectedId)}/${kind}s`, {
      method: "POST",
      body: JSON.stringify({ content: form.get("content") }),
    });
    entryDialog.close();
    await refreshProjects(state.selectedId);
    showToast(`${kind[0].toUpperCase()}${kind.slice(1)} added to the board.`);
  } catch (error) {
    document.querySelector("#entry-error").textContent = error.message;
  } finally {
    submit.disabled = false;
  }
});

document.querySelectorAll("[data-close]").forEach((button) => {
  button.addEventListener("click", () => document.getElementById(button.dataset.close).close());
});

for (const dialog of [projectDialog, entryDialog]) {
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
}

refreshProjects().catch((error) => {
  projectView.innerHTML = `<div class="empty-state"><h3>Couldn't load the workspace.</h3><p>${escapeHtml(error.message)}</p><button class="button button-quiet" type="button" id="retry-load">Try again</button></div>`;
  projectView.querySelector("#retry-load").addEventListener("click", () => refreshProjects().catch(showToast));
});
