/* TestFlow 控制台交互：触发运行、详情页实时轮询，无外部依赖。 */
(function () {
  "use strict";

  var STATUS_LABELS = {
    passed: "通过",
    failed: "失败",
    error: "错误",
    running: "运行中",
    queued: "排队中",
    skipped: "跳过"
  };
  var TERMINAL = { passed: true, failed: true, error: true };
  var busy = false;

  function noticeBox() {
    return document.getElementById("run-notice");
  }

  function hideNotice() {
    var box = noticeBox();
    if (box) {
      box.hidden = true;
      box.textContent = "";
    }
  }

  function showNotice(message) {
    var box = noticeBox();
    if (!box) {
      window.alert(message);
      return;
    }
    box.textContent = message;
    box.hidden = false;
    if (typeof box.scrollIntoView === "function") {
      box.scrollIntoView({ block: "nearest" });
    }
  }

  function runButtons() {
    return Array.prototype.slice.call(document.querySelectorAll("[data-run-suite]"));
  }

  function setBusy(active, clicked) {
    busy = active;
    runButtons().forEach(function (button) {
      if (active) {
        if (!button.disabled && !button.dataset.idleText) {
          button.dataset.idleText = button.textContent;
        }
        button.disabled = true;
        if (button === clicked) {
          button.textContent = "正在提交…";
        }
      } else {
        if (button.dataset.idleText !== undefined) {
          button.disabled = false;
          button.textContent = button.dataset.idleText;
          delete button.dataset.idleText;
        }
      }
    });
  }

  async function startRun(suite, button) {
    if (busy) {
      return;
    }
    setBusy(true, button);
    hideNotice();
    try {
      var target = document.getElementById("target-system");
      var body = { suite: suite };
      var systemId = button.dataset.systemId || (target && target.value);
      if (systemId) {
        body.system_id = systemId;
      }
      var account = document.getElementById("test-account");
      var selectedAccount = (button && button.getAttribute("data-account-id")) || (account && account.value);
      if (selectedAccount && suite !== "unit" && suite !== "perf") {
        body.account_id = selectedAccount;
      }
      var response = await fetch("/api/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json", "Accept": "application/json" },
        body: JSON.stringify(body)
      });
      var data = null;
      try {
        data = await response.json();
      } catch (parseError) {
        data = null;
      }
      if (!response.ok) {
        var detail = data && data.detail;
        if (Array.isArray(detail)) {
          detail = detail.map(function (item) { return item.msg || JSON.stringify(item); }).join("；");
        }
        throw new Error(detail || "请求失败（HTTP " + response.status + "）");
      }
      window.location.assign((data && data.redirect) || "/runs");
    } catch (error) {
      showNotice((error && error.message) || "无法连接测试服务，请确认 TestFlow 仍在运行。");
      setBusy(false, button);
    }
  }

  function initRunButtons() {
    document.addEventListener("click", function (event) {
      var element = event.target instanceof Element ? event.target.closest("[data-run-suite]") : null;
      if (!element || element.disabled) {
        return;
      }
      event.preventDefault();
      startRun(element.getAttribute("data-run-suite"), element);
    });
  }

  function initAccountFilter() {
    var target = document.getElementById("target-system");
    var account = document.getElementById("test-account");
    if (!target) {
      return;
    }
    var linkedView = Boolean(target.closest("[data-selection-context]"));
    var accountView = Boolean(target.closest("[data-account-context]"));

    function updateView() {
      if (!linkedView) {
        return;
      }
      var url = new URL(window.location.href);
      url.searchParams.delete("system_id");
      url.searchParams.delete("account_id");
      if (target.value) {
        url.searchParams.set("system_id", target.value);
      }
      if (account && account.value) {
        url.searchParams.set("account_id", account.value);
      }
      if (url.href !== window.location.href) {
        window.location.assign(url.href);
      }
    }

    function updateOptions() {
      if (!account) {
        return;
      }
      Array.prototype.forEach.call(account.options, function (option) {
        var linkedSystem = option.getAttribute("data-system-id") || "";
        option.hidden = Boolean(option.value && target.value && (linkedSystem || accountView) && linkedSystem !== target.value);
        option.disabled = option.hidden;
        if (option.selected && option.hidden) {
          account.value = "";
        }
      });
    }
    target.addEventListener("change", function () {
      if (linkedView && !target.value && account && (accountView || account.selectedOptions[0]?.dataset.systemId)) {
        account.value = "";
      }
      updateOptions();
      updateView();
    });
    if (account) {
      account.addEventListener("change", function () {
        var option = account.options[account.selectedIndex];
        var linkedSystem = option && option.dataset.systemId;
        if (linkedSystem && !target.value) {
          target.value = linkedSystem;
        }
        updateOptions();
        updateView();
      });
    }
    updateOptions();
  }

  function setText(selector, value) {
    var element = document.querySelector(selector);
    if (element) {
      element.textContent = String(value);
    }
  }

  function initRunWatch() {
    var config = document.getElementById("run-config");
    if (!config) {
      return;
    }
    var runId = config.getAttribute("data-run-id");
    var current = config.getAttribute("data-status") || "";
    if (!runId || (current !== "queued" && current !== "running")) {
      return;
    }

    async function tick() {
      try {
        var response = await fetch("/api/runs/" + encodeURIComponent(runId), {
          headers: { "Accept": "application/json" },
          cache: "no-store"
        });
        if (response.status === 404) {
          showNotice("执行记录不存在或已被移除。");
          return;
        }
        if (!response.ok) {
          throw new Error("HTTP " + response.status);
        }
        var data = await response.json();
        var statusElement = document.querySelector("[data-live-status]");
        if (statusElement) {
          statusElement.className = "pill big " + data.status;
          statusElement.textContent = STATUS_LABELS[data.status] || data.status;
        }
        setText("[data-live-total]", data.total == null ? 0 : data.total);
        setText("[data-live-passed]", data.passed == null ? 0 : data.passed);
        setText("[data-live-failed]", data.failed == null ? 0 : data.failed);
        setText("[data-live-errors]", data.errors == null ? 0 : data.errors);
        setText("[data-live-skipped]", data.skipped == null ? 0 : data.skipped);
        var rate = data.pass_rate;
        setText("[data-live-rate]", rate === null || rate === undefined ? "—" : Number(rate).toFixed(1) + "%");
        if (TERMINAL[data.status] || data.status !== current) {
          window.location.reload();
          return;
        }
      } catch (error) {
        /* 网络抖动或服务短暂不可用：保持页面，继续重试。 */
      }
      window.setTimeout(tick, 1500);
    }
    window.setTimeout(tick, 1000);
  }

  function initIdleWatch() {
    var watch = document.getElementById("idle-watch");
    if (!watch || watch.getAttribute("data-active") !== "1") {
      return;
    }
    if (document.getElementById("run-config")) {
      return;
    }
    async function tick() {
      try {
        var response = await fetch("/api/active", {
          headers: { "Accept": "application/json" },
          cache: "no-store"
        });
        if (response.ok) {
          var active = await response.json();
          if (Array.isArray(active) && active.length === 0) {
            window.location.reload();
            return;
          }
        }
      } catch (error) {
        /* 忽略单次失败，下个周期继续。 */
      }
      window.setTimeout(tick, 1500);
    }
    window.setTimeout(tick, 1500);
  }

  function init() {
    initRunButtons();
    initAccountFilter();
    initRunWatch();
    initIdleWatch();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
