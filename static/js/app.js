document.addEventListener("DOMContentLoaded", () => {
  // Show / hide password
  document.querySelectorAll("[data-toggle-password]").forEach(button => {
    button.addEventListener("click", () => {
      const input = document.getElementById(button.dataset.togglePassword);
      if (!input) return;
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      button.textContent = show ? "Hide" : "Show";
      button.setAttribute("aria-label", show ? "Hide password" : "Show password");
    });
  });

  // Mobile sidebar
  const menu = document.getElementById("menuToggle");
  const sidebar = document.getElementById("sidebar");
  const scrim = document.getElementById("sidebarScrim");
  if (menu && sidebar) menu.addEventListener("click", () => sidebar.classList.toggle("sidebar-open"));
  if (scrim && sidebar) scrim.addEventListener("click", () => sidebar.classList.remove("sidebar-open"));

  // Confirmation before destructive actions
  document.querySelectorAll("form[data-confirm]").forEach(form => {
    form.addEventListener("submit", event => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  // Status dropdowns that save on change
  document.querySelectorAll("select[data-autosubmit]").forEach(select => {
    select.addEventListener("change", () => select.form.submit());
  });

  // Print buttons (no inline onclick)
  document.querySelectorAll("[data-print]").forEach(b => b.addEventListener("click", () => window.print()));

  // Choosing a course fills in its fee (student & admission forms)
  document.querySelectorAll("select[data-course-fees]").forEach(select => {
    const fees = Object.fromEntries(select.dataset.courseFees.split("|").filter(Boolean).map(p => p.split("=")));
    const feeInput = select.form && select.form.querySelector("input[name='course_fee']");
    if (!feeInput) return;
    let lastAuto = feeInput.value;
    select.addEventListener("change", () => {
      // Only overwrite if the admin hasn't typed a custom (discounted) fee.
      if (fees[select.value] !== undefined && (feeInput.value === "" || feeInput.value === lastAuto)) {
        feeInput.value = fees[select.value];
        lastAuto = feeInput.value;
        feeInput.classList.add("flash");
        setTimeout(() => feeInput.classList.remove("flash"), 600);
      }
    });
  });

  // Client-side required-field check
  document.querySelectorAll("form[data-validate]").forEach(form => {
    form.addEventListener("submit", event => {
      let firstInvalid = null;
      form.querySelectorAll("input[required], select[required], textarea[required]").forEach(field => {
        field.classList.remove("invalid-field");
        if (!field.value.trim() || !field.checkValidity()) {
          field.classList.add("invalid-field");
          firstInvalid ||= field;
        }
      });
      if (firstInvalid) {
        event.preventDefault();
        firstInvalid.focus();
        firstInvalid.reportValidity();
      }
    });
  });

  // Press "/" anywhere to jump to the student search
  const search = document.getElementById("globalSearch");
  document.addEventListener("keydown", e => {
    if (e.key === "/" && search && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) {
      e.preventDefault();
      search.focus();
    }
  });

  // Count-up animation on dashboard numbers
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  document.querySelectorAll("[data-count]").forEach(el => {
    const target = parseInt(el.dataset.count, 10);
    if (reduce || !target) return;
    const start = performance.now();
    const step = t => {
      const k = Math.min(1, (t - start) / 900);
      el.textContent = Math.round(target * (1 - Math.pow(1 - k, 3)));
      if (k < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });

  // Stagger notices, then auto-hide success messages
  document.querySelectorAll(".notice").forEach((notice, index) => {
    notice.style.animationDelay = `${index * 80}ms`;
    if (notice.classList.contains("success") && notice.closest(".messages")) {
      setTimeout(() => { notice.style.transition = "opacity .4s"; notice.style.opacity = "0"; setTimeout(() => notice.remove(), 400); }, 5000);
    }
  });
});
