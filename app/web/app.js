(function () {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const state = {
    identity: 2,
    courses: [],
    coursesLoaded: false,
    selectedCourse: null,
    lessons: [],
    lessonsLoading: false,
    lessonsError: "",
    lessonsRequest: 0,
    selected: new Map(),
    previews: new Map(),
    expanded: new Set(),
    jobs: [],
    status: null,
    wasLoggedIn: false,
    courseFilter: "",
    loadingCourses: false,
    startingDownloads: false,
    toastTimer: null,
    pollTimer: null,
  };

  const tones = [
    ["#7c7afb", "#b18ffe"],
    ["#ff8458", "#ff9e7c"],
    ["#3a95ff", "#66c0ff"],
    ["#00b3c9", "#2ad2bf"],
    ["#12a56b", "#53ce9b"],
    ["#e8699f", "#f59ac1"],
  ];

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    }[ch]));
  }

  function toast(message, kind = "") {
    const el = $("#toast");
    if (!el) return;
    el.textContent = message;
    el.className = "toast show" + (kind ? " " + kind : "");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => { el.className = "toast"; }, 3200);
  }

  async function api(path, options = {}) {
    const init = {
      method: options.method || "GET",
      headers: { "Content-Type": "application/json" },
      ...options,
    };
    if (options.body && typeof options.body !== "string") {
      init.body = JSON.stringify(options.body);
    }
    const resp = await fetch(path, init);
    let data = {};
    try { data = await resp.json(); } catch (_) {}
    if (resp.status === 401) {
      handleLoggedOut();
      throw new Error(data.detail || "登录态已过期，请重新登录");
    }
    if (!resp.ok) {
      throw new Error(data.detail || `请求失败（HTTP ${resp.status}）`);
    }
    return data;
  }

  // ---------- 状态与登录 ----------

  function setStatus(status) {
    state.status = status;
    const chip = $("#loginStatus");
    const text = $("#loginStatusText");
    const banner = $("#loginBanner");
    const bannerText = $("#loginBannerText");
    const loginBtn = $("#loginBtn");
    if (!chip || !text) return;
    chip.classList.remove("ok", "wait", "bad");
    if (status.logged_in) {
      chip.classList.add("ok");
      const name = status.user && status.user.name ? status.user.name : "";
      const school = status.user && status.user.school ? " · " + status.user.school : "";
      text.textContent = "已登录" + (name ? "：" + name + school : "");
      loginBtn.textContent = "重新登录";
      banner.classList.add("hidden");
    } else if (status.login_window_open) {
      chip.classList.add("wait");
      text.textContent = "等待扫码登录…";
      loginBtn.textContent = "切到登录窗口";
      banner.classList.remove("hidden");
      bannerText.textContent = "登录窗口已打开，请扫码。二维码过期时在窗口中刷新。";
    } else {
      chip.classList.add("bad");
      text.textContent = "未登录";
      loginBtn.textContent = "登录";
      banner.classList.remove("hidden");
      bannerText.textContent = "点击右侧按钮，在浏览器窗口中扫码登录。";
    }
    if (status.download_dir) {
      const dir = $("#downloadDir");
      if (dir) dir.textContent = status.download_dir;
    }
  }

  function handleLoggedOut() {
    state.wasLoggedIn = false;
    state.courses = [];
    state.coursesLoaded = false;
    state.selectedCourse = null;
    state.lessons = [];
    state.selected.clear();
    state.previews.clear();
    state.expanded.clear();
    renderCourses();
    renderLessonArea();
    if (state.status) {
      setStatus({ ...state.status, logged_in: false, user: null });
    } else {
      setStatus({ logged_in: false, user: null, login_window_open: false });
    }
  }

  async function handleStatus(status) {
    const was = state.wasLoggedIn;
    setStatus(status);
    if (status.logged_in) {
      if (!was) {
        state.wasLoggedIn = true;
        await loadCourses();
      }
    } else {
      if (was) {
        handleLoggedOut();
        setStatus(status);
      }
      state.wasLoggedIn = false;
    }
  }

  async function poll() {
    clearTimeout(state.pollTimer);
    try {
      const resp = await fetch("/api/status");
      if (resp.ok) {
        await handleStatus(await resp.json());
      }
    } catch (_) {
      // 页面关闭或本地服务重启期间保持安静，下一轮继续。
    }
    const active = state.jobs.some((j) => j.status === "queued" || j.status === "running");
    if (active) {
      try { await loadJobs(); } catch (_) {}
    }
    const fast = active || (state.status && state.status.login_window_open);
    state.pollTimer = setTimeout(poll, fast ? 1200 : 3200);
  }

  // ---------- 课程 ----------

  async function loadCourses() {
    if (state.loadingCourses) return;
    state.loadingCourses = true;
    state.coursesLoaded = false;
    renderCourses();
    let failure = "";
    try {
      const data = await api(`/api/courses?identity=${state.identity}`);
      state.courses = data.courses || [];
      state.coursesLoaded = true;
      if (state.selectedCourse) {
        const found = state.courses.find((c) => c.classroom_id === state.selectedCourse.classroom_id);
        if (!found) {
          state.selectedCourse = null;
          state.lessons = [];
          state.selected.clear();
          state.previews.clear();
          state.expanded.clear();
        }
      }
    } catch (err) {
      state.courses = [];
      state.coursesLoaded = false;
      failure = err.message;
      toast(err.message, "error");
    } finally {
      state.loadingCourses = false;
      renderCourses(failure);
      renderLessonArea();
    }
  }

  function filteredCourses() {
    const key = state.courseFilter.trim().toLowerCase();
    if (!key) return state.courses;
    return state.courses.filter((c) =>
      [c.course_name, c.classroom_name, c.teacher].some((v) => String(v || "").toLowerCase().includes(key))
    );
  }

  function renderCourses(error = "") {
    const list = $("#courseList");
    const count = $("#courseCount");
    if (!list) return;
    if (!state.status || !state.status.logged_in) {
      if (count) count.textContent = "登录后加载课程";
      list.innerHTML = emptyHtml("☁", "登录后可查看课程", "点击右上角登录，在浏览器窗口中扫码。");
      return;
    }
    if (state.loadingCourses) {
      if (count) count.textContent = "正在加载课程…";
      list.innerHTML = skeletonHtml(5);
      return;
    }
    if (error) {
      if (count) count.textContent = "加载失败";
      list.innerHTML = emptyHtml("!", "课程加载失败", esc(error));
      return;
    }
    const courses = filteredCourses();
    if (count) {
      count.textContent = state.courseFilter
        ? `找到 ${courses.length} / ${state.courses.length} 门`
        : `共 ${state.courses.length} 门课程`;
    }
    if (!courses.length) {
      list.innerHTML = emptyHtml("⌕", state.courses.length ? "没有匹配的课程" : "暂无课程", "换个关键词试试，或切换到另一页签。");
      return;
    }
    list.innerHTML = courses.map((c, idx) => {
      const tone = tones[(c.course_name || "").length % tones.length];
      const selected = state.selectedCourse && state.selectedCourse.classroom_id === c.classroom_id;
      const meta = [c.teacher, c.classroom_name].filter(Boolean).join(" · ") || "暂无班级信息";
      return `
        <button class="course-item ${selected ? "selected" : ""}" type="button"
          data-cid="${esc(c.classroom_id)}" title="${esc(c.course_name)}">
          <span class="course-tone" style="--tone-1:${tone[0]};--tone-2:${tone[1]}"></span>
          <span class="course-main">
            <span class="course-name">${esc(c.course_name)}</span>
            <span class="course-meta">${esc(meta)}</span>
          </span>
          <span class="course-arrow">›</span>
        </button>`;
    }).join("");
  }

  async function selectCourse(cid) {
    const course = state.courses.find((c) => c.classroom_id === cid);
    if (!course) return;
    state.selectedCourse = course;
    state.lessons = [];
    state.lessonsError = "";
    state.selected.clear();
    state.previews.clear();
    state.expanded.clear();
    state.lessonsRequest += 1;
    const token = state.lessonsRequest;
    renderCourses();
    renderLessonArea();
    state.lessonsLoading = true;
    renderLessonArea();
    try {
      const data = await api(`/api/courses/${encodeURIComponent(cid)}/lessons`);
      if (token !== state.lessonsRequest) return;
      state.lessons = data.lessons || [];
    } catch (err) {
      if (token !== state.lessonsRequest) return;
      state.lessonsError = err.message;
      toast(err.message, "error");
    } finally {
      if (token === state.lessonsRequest) {
        state.lessonsLoading = false;
        renderLessonArea();
      }
    }
  }

  // ---------- 课堂 ----------

  function renderLessonArea() {
    const heading = $("#lessonHeading");
    const sub = $("#lessonSub");
    const toolbar = $("#lessonToolbar");
    const list = $("#lessonList");
    if (!list) return;
    const course = state.selectedCourse;
    if (!course) {
      if (heading) heading.textContent = "选择课堂";
      if (sub) sub.textContent = "从左侧选择一门课程后查看课堂";
      if (toolbar) toolbar.classList.add("hidden");
      list.innerHTML = emptyHtml("▤", "先选择一门课程", "左侧课程加载完成后，点击课程查看其中的课堂。");
      return;
    }
    if (heading) heading.textContent = course.course_name;
    if (sub) sub.textContent = course.classroom_name || course.teacher || "";
    if (toolbar) toolbar.classList.remove("hidden");
    updateToolbar();

    if (state.lessonsLoading) {
      list.innerHTML = skeletonHtml(6);
      return;
    }
    if (state.lessonsError) {
      list.innerHTML = emptyHtml("!", "课堂加载失败", esc(state.lessonsError));
      return;
    }
    if (!state.lessons.length) {
      list.innerHTML = emptyHtml("▤", "这门课程暂无课堂记录", "只展示“课堂”类型的学习记录。");
      return;
    }
    list.innerHTML = state.lessons.map((lesson) => {
      const id = lesson.lesson_id;
      const checked = state.selected.has(id);
      const expanded = state.expanded.has(id);
      const tags = [];
      if (lesson.finished) tags.push('<span class="tag tag-green">已结束</span>');
      if (lesson.attended) tags.push('<span class="tag tag-soft">已签到</span>');
      let preview = "";
      if (expanded) {
        const p = state.previews.get(id);
        if (!p || p.loading) {
          preview = `<div class="preview-box preview-loading">正在解析课件列表…</div>`;
        } else if (p.error) {
          preview = `<div class="preview-box preview-error">${esc(p.error)}</div>`;
        } else {
          const items = (p.data.presentations || []).map((pres, i) => `
            <div class="preview-item">
              <span class="preview-index">${String(i + 1).padStart(2, "0")}</span>
              <span class="preview-title">${esc(pres.title)}</span>
              <span class="preview-count">${pres.slide_count} 页</span>
            </div>`).join("");
          preview = `<div class="preview-box">
            <div>共 ${p.data.presentations.length} 个课件 · ${p.data.total_slides} 页幻灯片</div>
            <div class="preview-list">${items}</div>
          </div>`;
        }
      }
      return `
        <div class="lesson-row ${checked ? "selected" : ""}" data-lid="${esc(id)}">
          <label class="check-wrap" title="选择这个课堂">
            <input type="checkbox" data-check="${esc(id)}" ${checked ? "checked" : ""}>
          </label>
          <div class="lesson-main">
            <div class="lesson-title-row">
              <span class="lesson-title">${esc(lesson.title)}</span>
              <span class="lesson-tags">${tags.join("")}</span>
            </div>
            <div class="lesson-meta">${esc(lesson.date || "日期未知")}${lesson.activity_id ? " · 课堂 " + esc(lesson.activity_id) : ""}</div>
            ${preview}
          </div>
          <div class="lesson-actions">
            <button class="link-btn" type="button" data-preview="${esc(id)}">${expanded ? "收起" : "查看课件"}</button>
          </div>
        </div>`;
    }).join("");
  }

  function updateToolbar() {
    const toolbar = $("#lessonToolbar");
    const selectAll = $("#selectAll");
    const count = $("#selectedCount");
    const button = $("#downloadBtn");
    if (!toolbar) return;
    const total = state.lessons.length;
    const picked = state.selected.size;
    if (count) count.textContent = `已选 ${picked} 个`;
    if (selectAll) {
      selectAll.checked = total > 0 && picked === total;
      selectAll.indeterminate = picked > 0 && picked < total;
      selectAll.disabled = total === 0;
    }
    if (button) {
      button.disabled = picked === 0 || state.startingDownloads;
      button.textContent = state.startingDownloads ? "正在加入任务…" : picked ? `下载所选课件（${picked}）` : "下载所选课件";
    }
  }

  function syncRowSelection() {
    document.querySelectorAll(".lesson-row").forEach((row) => {
      const id = row.getAttribute("data-lid");
      const checked = state.selected.has(id);
      row.classList.toggle("selected", checked);
      const box = row.querySelector('input[type="checkbox"]');
      if (box) box.checked = checked;
    });
    updateToolbar();
  }

  async function togglePreview(id) {
    if (state.expanded.has(id)) {
      state.expanded.delete(id);
      renderLessonArea();
      return;
    }
    state.expanded.add(id);
    if (!state.previews.has(id)) {
      state.previews.set(id, { loading: true });
      renderLessonArea();
      try {
        const data = await api(`/api/lessons/${encodeURIComponent(id)}/preview`);
        state.previews.set(id, { loading: false, data, error: "" });
      } catch (err) {
        state.previews.set(id, { loading: false, data: null, error: err.message });
      }
    }
    renderLessonArea();
  }

  async function startDownloads() {
    if (state.startingDownloads || !state.selected.size || !state.selectedCourse) return;
    state.startingDownloads = true;
    updateToolbar();
    const picked = state.lessons.filter((l) => state.selected.has(l.lesson_id));
    let ok = 0;
    let fail = 0;
    for (const lesson of picked) {
      try {
        const data = await api("/api/downloads", {
          method: "POST",
          body: {
            classroom_id: state.selectedCourse.classroom_id,
            course_name: state.selectedCourse.course_name,
            classroom_name: state.selectedCourse.classroom_name || "",
            lesson_id: lesson.lesson_id,
            activity_id: lesson.activity_id || "",
            lesson_title: lesson.title,
            lesson_date: lesson.date || "",
          },
        });
        state.jobs.unshift(data.job);
        ok += 1;
      } catch (err) {
        fail += 1;
        toast(err.message, "error");
      }
    }
    state.startingDownloads = false;
    state.selected.clear();
    renderLessonArea();
    renderJobs();
    if (ok) {
      toast(`已加入 ${ok} 个下载任务${fail ? "，另有 " + fail + " 个失败" : ""}`, fail ? "" : "success");
      loadJobs().catch(() => {});
      clearTimeout(state.pollTimer);
      state.pollTimer = setTimeout(poll, 400);
    }
  }

  // ---------- 任务 ----------

  async function loadJobs() {
    const data = await api("/api/jobs");
    state.jobs = data.jobs || [];
    renderJobs();
  }

  const statusNames = { queued: "排队中", running: "下载中", done: "已完成", error: "失败" };

  function renderJobs() {
    const list = $("#jobList");
    if (!list) return;
    if (!state.jobs.length) {
      list.innerHTML = emptyHtml("⇩", "还没有下载任务", "勾选课堂后点击“下载所选课件”，任务会显示在这里。");
      return;
    }
    list.innerHTML = state.jobs.map((job) => {
      const total = Number(job.total) || 0;
      const done = Number(job.done) || 0;
      const pct = total > 0 ? Math.min(100, Math.round(done / total * 100)) : (job.status === "done" ? 100 : 0);
      const cls = job.status || "queued";
      const statusName = statusNames[cls] || cls;
      const progressText = total > 0 ? `${done} / ${total} 页` : (cls === "done" ? "全部完成" : "准备中");
      let actions = "";
      if (job.status === "done") {
        if (job.pdf_path) actions += `<button class="btn btn-ghost btn-xs" type="button" data-open="${esc(job.pdf_path)}">打开 PDF</button>`;
        if (job.output_dir) actions += `<button class="btn btn-ghost btn-xs" type="button" data-open="${esc(job.output_dir)}">打开目录</button>`;
        actions += `<button class="btn btn-ghost btn-xs" type="button" data-retry="${esc(job.id)}">重新下载</button>`;
      } else if (job.status === "error") {
        actions += `<button class="btn btn-ghost btn-xs" type="button" data-retry="${esc(job.id)}">重试</button>`;
      }
      return `
        <div class="job-item ${esc(cls)}">
          <div class="job-top">
            <div>
              <div class="job-title">${esc(job.lesson_title)}</div>
              <div class="job-course">${esc(job.course_name)}${job.lesson_date ? " · " + esc(job.lesson_date) : ""}</div>
            </div>
            <span class="job-status ${esc(cls)}">${esc(statusName)}</span>
          </div>
          <div class="progress-wrap">
            <div class="progress"><div class="progress-bar" style="width:${pct}%"></div></div>
            <span class="progress-text">${esc(progressText)}</span>
          </div>
          <div class="job-message">${esc(job.message || "")}</div>
          ${job.pdf_path ? `<div class="job-path">${esc(job.pdf_path)}</div>` : ""}
          ${actions ? `<div class="job-actions">${actions}</div>` : ""}
        </div>`;
    }).join("");
  }

  async function openPath(path) {
    try {
      await api("/api/open", { method: "POST", body: { path } });
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function retryJob(id) {
    const job = state.jobs.find((j) => j.id === id);
    if (!job) return;
    try {
      const data = await api("/api/downloads", {
        method: "POST",
        body: {
          classroom_id: job.classroom_id,
          course_name: job.course_name,
          classroom_name: job.classroom_name || "",
          lesson_id: job.lesson_id,
          activity_id: job.activity_id || "",
          lesson_title: job.lesson_title,
          lesson_date: job.lesson_date || "",
        },
      });
      state.jobs.unshift(data.job);
      renderJobs();
      toast("已重新加入下载任务", "success");
      loadJobs().catch(() => {});
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function clearJobs() {
    try {
      const data = await api("/api/jobs/clear", { method: "POST" });
      if (!data.removed) {
        toast("没有已完成或失败的任务");
        return;
      }
      await loadJobs();
      toast("已清除记录");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // ---------- 模板与事件 ----------

  function emptyHtml(icon, title, text) {
    return `<div class="empty">
      <div class="empty-icon">${icon}</div>
      <strong>${title}</strong>
      <span>${text}</span>
    </div>`;
  }

  function skeletonHtml(n) {
    return Array.from({ length: n }, () => '<div class="skeleton"></div>').join("");
  }

  async function openLogin() {
    try {
      await api("/api/login", { method: "POST" });
      toast("登录窗口已打开，请扫码");
      setTimeout(poll, 500);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function bindEvents() {
    $("#loginBtn")?.addEventListener("click", openLogin);
    $("#bannerLoginBtn")?.addEventListener("click", openLogin);
    $("#refreshBtn")?.addEventListener("click", () => {
      if (!state.status || !state.status.logged_in) {
        toast("请先登录");
        return;
      }
      loadCourses();
    });
    $("#clearJobsBtn")?.addEventListener("click", clearJobs);

    $("#identityTabs")?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-identity]");
      if (!btn) return;
      const identity = Number(btn.getAttribute("data-identity"));
      if (identity === state.identity) return;
      state.identity = identity;
      document.querySelectorAll("#identityTabs .seg-btn").forEach((b) => {
        b.classList.toggle("active", Number(b.getAttribute("data-identity")) === identity);
      });
      state.courses = [];
      state.coursesLoaded = false;
      state.selectedCourse = null;
      state.lessons = [];
      state.selected.clear();
      state.previews.clear();
      state.expanded.clear();
      renderCourses();
      renderLessonArea();
      if (state.status && state.status.logged_in) loadCourses();
    });

    $("#courseSearch")?.addEventListener("input", (event) => {
      state.courseFilter = event.target.value || "";
      renderCourses();
    });

    $("#courseList")?.addEventListener("click", (event) => {
      const btn = event.target.closest(".course-item");
      if (!btn) return;
      selectCourse(btn.getAttribute("data-cid"));
    });

    $("#lessonList")?.addEventListener("change", (event) => {
      const box = event.target.closest("input[data-check]");
      if (!box) return;
      const id = box.getAttribute("data-check");
      if (box.checked) state.selected.set(id, true);
      else state.selected.delete(id);
      syncRowSelection();
    });

    $("#lessonList")?.addEventListener("click", (event) => {
      const btn = event.target.closest("[data-preview]");
      if (!btn) return;
      togglePreview(btn.getAttribute("data-preview"));
    });

    $("#selectAll")?.addEventListener("change", (event) => {
      if (event.target.checked) {
        state.lessons.forEach((l) => state.selected.set(l.lesson_id, true));
      } else {
        state.selected.clear();
      }
      renderLessonArea();
    });

    $("#downloadBtn")?.addEventListener("click", startDownloads);

    $("#jobList")?.addEventListener("click", (event) => {
      const openBtn = event.target.closest("[data-open]");
      if (openBtn) {
        openPath(openBtn.getAttribute("data-open"));
        return;
      }
      const retryBtn = event.target.closest("[data-retry]");
      if (retryBtn) {
        retryJob(retryBtn.getAttribute("data-retry"));
      }
    });
  }

  function init() {
    bindEvents();
    renderCourses();
    renderLessonArea();
    renderJobs();
    loadJobs().catch(() => {});
    poll();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
