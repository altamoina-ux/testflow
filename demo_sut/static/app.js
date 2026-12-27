(() => {
  "use strict";

  const STATUS_LABELS = { todo: "待办", doing: "进行中", done: "已完成" };
  const PRIORITY_LABELS = { high: "高优先级", medium: "中优先级", low: "低优先级" };
  const $ = (selector) => document.querySelector(selector);

  const ui = {
    openForm: $("#open-form"),
    formPanel: $("#form-panel"),
    form: $("#task-form"),
    title: $("#title-input"),
    description: $("#desc-input"),
    priority: $("#priority-select"),
    due: $("#due-input"),
    tag: $("#tag-input"),
    formError: $("#form-error"),
    submit: $("#submit-task"),
    closeForm: $("#close-form"),
    cancelForm: $("#cancel-form"),
    tabs: Array.from(document.querySelectorAll("[data-status-filter]")),
    search: $("#search-input"),
    list: $("#task-list"),
    empty: $("#empty-state"),
    meta: $("#list-meta"),
    errorBanner: $("#error-banner"),
    toast: $("#toast"),
    statTotal: $("#stat-total"),
    statTodo: $("#stat-todo"),
    statDoing: $("#stat-doing"),
    statDone: $("#stat-done"),
  };

  const state = { status: "all", q: "", tasks: [] };
  let toastTimer = null;
  let searchTimer = null;
  let loadSeq = 0;

  function make(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function errorMessage(payload, fallback) {
    const detail = payload && payload.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const parts = detail.map((item) => {
        if (item && typeof item.msg === "string") {
          return item.msg.replace(/^Value error,\s*/, "");
        }
        return "";
      }).filter(Boolean);
      if (parts.length) return parts.join("；");
    }
    return fallback;
  }

  async function api(path, options = {}) {
    const config = { ...options, headers: { Accept: "application/json", ...(options.headers || {}) } };
    if (config.body !== undefined && typeof config.body !== "string") {
      config.headers["Content-Type"] = "application/json";
      config.body = JSON.stringify(config.body);
    }
    const response = await fetch(path, config);
    if (response.status === 204) return null;
    let payload = null;
    try { payload = await response.json(); } catch (_) { /* 非 JSON 错误响应 */ }
    if (!response.ok) {
      const error = new Error(errorMessage(payload, `请求失败（HTTP ${response.status}）`));
      error.status = response.status;
      throw error;
    }
    return payload;
  }

  function showToast(message) {
    ui.toast.textContent = message;
    ui.toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => ui.toast.classList.remove("show"), 2400);
  }

  function showBanner(message) {
    ui.errorBanner.textContent = message;
    ui.errorBanner.hidden = false;
  }

  function syncTabs() {
    for (const tab of ui.tabs) {
      const active = tab.dataset.statusFilter === state.status;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-pressed", active ? "true" : "false");
    }
  }

  function renderStats(stats) {
    const todo = Number(stats.todo || 0);
    const doing = Number(stats.doing || 0);
    const done = Number(stats.done || 0);
    ui.statTodo.textContent = String(todo);
    ui.statDoing.textContent = String(doing);
    ui.statDone.textContent = String(done);
    ui.statTotal.textContent = String(todo + doing + done);
  }

  function renderTask(task) {
    const item = make("article", "task-item");
    item.dataset.taskId = String(task.id);
    item.dataset.status = task.status;

    const check = make("button", "check", "✓");
    check.type = "button";
    check.dataset.action = "toggle";
    check.title = task.status === "done" ? "恢复为待办" : "标记完成";
    check.setAttribute(
      "aria-label",
      task.status === "done" ? `将「${task.title}」恢复为待办` : `将「${task.title}」标记为已完成`
    );

    const main = make("div", "task-main");
    const titleRow = make("div", "task-title-row");
    titleRow.append(make("h3", "task-title", task.title));
    titleRow.append(make("span", `badge priority-${task.priority}`, PRIORITY_LABELS[task.priority] || task.priority));
    main.append(titleRow);

    if (task.description) {
      main.append(make("p", "task-desc", task.description));
    }

    const meta = make("div", "task-meta");
    if (task.tag) meta.append(make("span", "task-tag", `#${task.tag}`));
    meta.append(make("span", `status-chip status-${task.status}`, STATUS_LABELS[task.status] || task.status));
    if (task.due_date) meta.append(make("span", "due", `截止 ${task.due_date}`));
    main.append(meta);

    const remove = make("button", "delete-btn", "删除");
    remove.type = "button";
    remove.dataset.action = "delete";
    remove.setAttribute("aria-label", `删除任务「${task.title}」`);

    item.append(check, main, remove);
    return item;
  }

  function renderTasks() {
    ui.list.replaceChildren();
    for (const task of state.tasks) ui.list.append(renderTask(task));

    const count = state.tasks.length;
    const filtered = Boolean(state.q) || state.status !== "all";
    ui.meta.textContent = filtered ? `找到 ${count} 个任务` : `共 ${count} 个任务`;

    ui.empty.hidden = count > 0;
    if (count === 0) {
      let heading = "这里还很安静";
      let hint = "点击右上角「新建任务」，把第一件要做的事记下来。";
      if (state.q) {
        heading = "没有找到匹配的任务";
        hint = "换个关键词，或清空搜索看看全部任务。";
      } else if (state.status !== "all") {
        heading = "该状态下暂无任务";
        hint = "切换其他状态，或点击「新建任务」添加一个。";
      }
      ui.empty.replaceChildren(make("strong", "", heading), make("span", "", hint));
    }
  }

  async function loadTasks() {
    const seq = ++loadSeq;
    const params = new URLSearchParams();
    if (state.status !== "all") params.set("status", state.status);
    if (state.q) params.set("q", state.q);
    const query = params.toString();
    try {
      const data = await api(`/api/tasks${query ? `?${query}` : ""}`);
      if (seq !== loadSeq) return;
      state.tasks = Array.isArray(data.items) ? data.items : [];
      ui.errorBanner.hidden = true;
      renderStats(data.stats || {});
      renderTasks();
    } catch (error) {
      if (seq !== loadSeq) return;
      showBanner(`加载任务失败：${error.message}`);
    }
  }

  function openForm() {
    ui.form.reset();
    ui.priority.value = "medium";
    ui.formError.hidden = true;
    ui.formError.textContent = "";
    ui.formPanel.hidden = false;
    ui.title.focus();
  }

  function closeForm() {
    ui.formPanel.hidden = true;
    ui.formError.hidden = true;
    ui.openForm.focus();
  }

  function showFormError(message) {
    ui.formError.textContent = message;
    ui.formError.hidden = false;
  }

  async function submitForm(event) {
    event.preventDefault();
    const title = ui.title.value.trim();
    if (!title) {
      showFormError("请输入任务标题。");
      ui.title.focus();
      return;
    }
    if (Array.from(title).length > 80) {
      showFormError("标题不能超过 80 个字符。");
      ui.title.focus();
      return;
    }
    const payload = {
      title,
      description: ui.description.value.trim(),
      priority: ui.priority.value,
      status: "todo",
      tag: ui.tag.value.trim(),
    };
    if (ui.due.value) payload.due_date = ui.due.value;

    ui.formError.hidden = true;
    ui.submit.disabled = true;
    ui.submit.textContent = "创建中…";
    try {
      await api("/api/tasks", { method: "POST", body: payload });
      ui.formPanel.hidden = true;
      ui.form.reset();
      state.status = "all";
      state.q = "";
      ui.search.value = "";
      syncTabs();
      await loadTasks();
      showToast("任务已创建");
    } catch (error) {
      showFormError(error.message || "创建任务失败，请稍后再试。");
    } finally {
      ui.submit.disabled = false;
      ui.submit.textContent = "创建任务";
    }
  }

  async function handleListClick(event) {
    const button = event.target.closest("[data-action]");
    if (!button) return;
    const item = button.closest(".task-item");
    if (!item) return;
    const taskId = Number(item.dataset.taskId);
    const task = state.tasks.find((candidate) => candidate.id === taskId);
    if (!task) return;

    if (button.dataset.action === "toggle") {
      const nextStatus = task.status === "done" ? "todo" : "done";
      button.disabled = true;
      try {
        await api(`/api/tasks/${taskId}`, { method: "PUT", body: { status: nextStatus } });
        await loadTasks();
        showToast(nextStatus === "done" ? `已完成「${task.title}」` : "已恢复为待办");
      } catch (error) {
        showBanner(`更新任务失败：${error.message}`);
        button.disabled = false;
      }
    } else if (button.dataset.action === "delete") {
      button.disabled = true;
      try {
        await api(`/api/tasks/${taskId}`, { method: "DELETE" });
        await loadTasks();
        showToast(`已删除「${task.title}」`);
      } catch (error) {
        showBanner(`删除任务失败：${error.message}`);
        button.disabled = false;
      }
    }
  }

  function init() {
    ui.openForm.addEventListener("click", openForm);
    ui.closeForm.addEventListener("click", closeForm);
    ui.cancelForm.addEventListener("click", closeForm);
    ui.form.addEventListener("submit", submitForm);
    ui.list.addEventListener("click", handleListClick);
    for (const tab of ui.tabs) {
      tab.addEventListener("click", () => {
        state.status = tab.dataset.statusFilter;
        syncTabs();
        loadTasks();
      });
    }
    ui.search.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        state.q = ui.search.value.trim();
        loadTasks();
      }, 180);
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !ui.formPanel.hidden) closeForm();
    });
    syncTabs();
    loadTasks();
  }

  init();
})();

