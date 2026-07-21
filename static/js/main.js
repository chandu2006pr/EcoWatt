// ==========================================================================
// EcoWatt — Core Frontend Behavior
// ==========================================================================

document.addEventListener("DOMContentLoaded", () => {
  initScrollReveal();
  initCounters();
  initThemeToggle();
  initSidebarToggle();
  initNavbarScroll();
});

// --------------------------------------------------------------------------
// Scroll-triggered fade-up reveals
// --------------------------------------------------------------------------
function initScrollReveal() {
  const targets = document.querySelectorAll(".fade-up");
  if (!targets.length) return;

  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("in-view");
          observer.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.15 }
  );

  targets.forEach((el) => observer.observe(el));
}

// --------------------------------------------------------------------------
// Animated statistic counters (data-count-to="1234" data-suffix="+")
// --------------------------------------------------------------------------
function initCounters() {
  const counters = document.querySelectorAll("[data-count-to]");
  if (!counters.length) return;

  const animate = (el) => {
    const target = parseFloat(el.dataset.countTo);
    const suffix = el.dataset.suffix || "";
    const decimals = el.dataset.decimals ? parseInt(el.dataset.decimals, 10) : 0;
    const duration = 1600;
    const start = performance.now();

    const step = (now) => {
      const progress = Math.min((now - start) / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      const value = target * eased;
      el.textContent = value.toLocaleString(undefined, {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
      }) + suffix;
      if (progress < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  };

  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          animate(entry.target);
          observer.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.4 }
  );

  counters.forEach((el) => observer.observe(el));
}

// --------------------------------------------------------------------------
// Dark / light mode toggle (persists via a cookie-free in-memory flag +
// data-theme attribute; defaults to dark per design spec)
// --------------------------------------------------------------------------
function initThemeToggle() {
  const toggleBtn = document.getElementById("themeToggle");
  if (!toggleBtn) return;

  const root = document.documentElement;
  const stored = window.__ecowattTheme || "dark";
  root.setAttribute("data-theme", stored);
  updateThemeIcon(toggleBtn, stored);

  toggleBtn.addEventListener("click", () => {
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    window.__ecowattTheme = next;
    updateThemeIcon(toggleBtn, next);
  });
}

function updateThemeIcon(btn, theme) {
  const icon = btn.querySelector("i");
  if (!icon) return;
  icon.className = theme === "dark" ? "bi bi-sun" : "bi bi-moon-stars";
}

// --------------------------------------------------------------------------
// Admin sidebar collapse on mobile
// --------------------------------------------------------------------------
function initSidebarToggle() {
  const toggle = document.querySelector(".sidebar-toggle-btn");
  const sidebar = document.querySelector(".admin-sidebar");
  if (!toggle || !sidebar) return;

  toggle.addEventListener("click", () => sidebar.classList.toggle("show"));

  document.addEventListener("click", (e) => {
    if (
      sidebar.classList.contains("show") &&
      !sidebar.contains(e.target) &&
      !toggle.contains(e.target)
    ) {
      sidebar.classList.remove("show");
    }
  });
}

// --------------------------------------------------------------------------
// Navbar shrink-on-scroll
// --------------------------------------------------------------------------
function initNavbarScroll() {
  const nav = document.getElementById("mainNavbar");
  if (!nav) return;
  window.addEventListener("scroll", () => {
    nav.style.boxShadow = window.scrollY > 20 ? "0 4px 20px rgba(0,0,0,0.35)" : "none";
  });
}

// --------------------------------------------------------------------------
// Shared Chart.js dark-theme defaults
// --------------------------------------------------------------------------
function ecowattChartDefaults() {
  if (typeof Chart === "undefined") return;
  Chart.defaults.color = "#94A3B8";
  Chart.defaults.font.family = "'Inter', sans-serif";
  Chart.defaults.borderColor = "rgba(248,250,252,0.06)";
}
ecowattChartDefaults();

function ecowattLineGradient(ctx, colorFrom, colorTo) {
  const gradient = ctx.createLinearGradient(0, 0, 0, 300);
  gradient.addColorStop(0, colorFrom);
  gradient.addColorStop(1, colorTo);
  return gradient;
}

// --------------------------------------------------------------------------
// Device toggle (dashboard + devices page)
// --------------------------------------------------------------------------
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-device-toggle]");
  if (!btn) return;

  const deviceId = btn.dataset.deviceToggle;
  btn.disabled = true;

  try {
    const res = await fetch(`/devices/toggle/${deviceId}`, { method: "POST" });
    const data = await res.json();
    if (data.status) {
      const row = document.querySelector(`[data-device-row="${deviceId}"]`);
      if (row) {
        const dot = row.querySelector(".status-dot");
        const label = row.querySelector(".status-label");
        dot.classList.toggle("online", data.status === "online");
        dot.classList.toggle("offline", data.status === "offline");
        if (label) label.textContent = data.status === "online" ? "Online" : "Offline";
        btn.textContent = data.status === "online" ? "Turn Off" : "Turn On";
      }
    }
  } catch (err) {
    console.error("Device toggle failed:", err);
  } finally {
    btn.disabled = false;
  }
});
