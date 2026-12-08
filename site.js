// Sections fade in as they scroll into view. Skipped for reduced motion, old
// browsers and printing; without JavaScript everything is simply visible.
(function () {
  if (!("IntersectionObserver" in window)) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  var targets = document.querySelectorAll("main > section:not(:first-child)");
  var io = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
    });
  }, { rootMargin: "0px 0px -8% 0px" });
  // Measure everything first, then change classes, so the browser lays out once.
  // Anything already on screen at load stays put; only what's below fades in.
  var fold = window.innerHeight;
  var below = Array.prototype.filter.call(targets, function (el) {
    return el.getBoundingClientRect().top >= fold;
  });
  below.forEach(function (el) {
    el.classList.add("reveal");
    io.observe(el);
  });
  // A jump to #section must never land on an invisible section
  window.addEventListener("hashchange", function () {
    var t = document.querySelector(location.hash);
    var s = t && t.closest("section");
    if (s) s.classList.add("in");
  });
  window.addEventListener("beforeprint", function () {
    targets.forEach(function (el) { el.classList.add("in"); });
  });
})();

// Mobile menu. Without JavaScript the nav links simply stay visible (see styles.css).
(function () {
  var header = document.querySelector(".nav");
  var button = document.querySelector(".menu-toggle");
  var nav = document.getElementById("site-nav");
  if (!header || !button || !nav) return;

  button.hidden = false;

  function setOpen(open, returnFocus) {
    header.classList.toggle("open", open);
    button.setAttribute("aria-expanded", String(open));
    if (!open && returnFocus) button.focus();
  }

  button.addEventListener("click", function () {
    setOpen(button.getAttribute("aria-expanded") !== "true");
  });

  // Close when a link is chosen, on Escape, or on a click outside the header
  nav.addEventListener("click", function (e) {
    if (e.target.closest("a")) setOpen(false);
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && header.classList.contains("open")) setOpen(false, true);
  });
  document.addEventListener("click", function (e) {
    if (header.classList.contains("open") && !header.contains(e.target)) setOpen(false);
  });

  // Back to desktop width: reset
  window.matchMedia("(min-width: 821px)").addEventListener("change", function (m) {
    if (m.matches) setOpen(false);
  });
})();
