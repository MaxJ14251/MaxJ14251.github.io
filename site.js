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
