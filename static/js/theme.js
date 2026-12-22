/* The light/dark switch in the top bar.
 *
 * The theme is an attribute on <html>; theme.css holds both palettes, so the
 * flip is one attribute change and nothing on the page has to be rebuilt. The
 * choice is saved on the account (POST /theme) and mirrored into localStorage
 * so the next first paint already has it. If the save fails the page still
 * looks right; the next click tries again. */
(function () {
  "use strict";

  var KEY = "helpdesk-theme";
  var root = document.documentElement;
  var switches = document.querySelectorAll(".theme-switch");
  if (!switches.length) return;

  function current() {
    return root.getAttribute("data-theme") === "dark" ? "dark" : "light";
  }

  function paint(theme) {
    root.setAttribute("data-theme", theme);
    for (var i = 0; i < switches.length; i++) {
      var buttons = switches[i].querySelectorAll("button[data-theme-opt]");
      for (var j = 0; j < buttons.length; j++) {
        buttons[j].setAttribute(
          "aria-pressed",
          buttons[j].getAttribute("data-theme-opt") === theme ? "true" : "false"
        );
      }
    }
  }

  function keep(theme) {
    try {
      localStorage.setItem(KEY, theme);
    } catch (e) {
      /* Private mode or a full quota: the server copy is still the truth. */
    }
  }

  function save(theme) {
    fetch("/theme", {
      method: "POST",
      credentials: "same-origin",
      keepalive: true,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ theme: theme }),
    }).catch(function () {
      /* Offline or the app restarted mid-click: the localStorage copy carries
         the choice until the next successful save. */
    });
  }

  for (var s = 0; s < switches.length; s++) {
    switches[s].addEventListener("click", function (event) {
      var button = event.target.closest("button[data-theme-opt]");
      if (!button) return;
      var theme = button.getAttribute("data-theme-opt");
      if (theme !== "light" && theme !== "dark") return;
      if (theme === current()) return;
      paint(theme);
      keep(theme);
      save(theme);
    });
  }

  /* The page rendered with the account's saved theme; make this browser's copy
     agree with it so the next login starts in the same place. */
  paint(current());
  keep(current());
})();
