"use strict";

(function () {
  var input = document.querySelector("#q");
  var chips = Array.prototype.slice.call(document.querySelectorAll(".chips button"));
  var stories = Array.prototype.slice.call(document.querySelectorAll(".story"));
  var groups = Array.prototype.slice.call(document.querySelectorAll(".day-group"));
  var months = Array.prototype.slice.call(document.querySelectorAll(".month"));
  var empty = document.querySelector("#empty");
  var countEl = document.querySelector("#result-count");
  if (!input || !chips.length) return;

  var slugToName = {
    all: "all",
    undertale: "Undertale",
    deltarune: "Deltarune",
    "ace-attorney": "Ace Attorney",
    persona: "Persona",
    "genshin-impact": "Genshin Impact"
  };

  var franchise = "all";
  var slug = "all";
  var timer = 0;

  function norm(value) {
    return (value || "")
      .toLowerCase()
      .replace(/[’‘]/g, "'")
      .replace(/[“”]/g, '"');
  }

  function apply(updateUrl) {
    var query = norm(input.value.trim());
    var shown = 0;
    groups.forEach(function (group) {
      var visible = 0;
      Array.prototype.forEach.call(group.querySelectorAll(".story"), function (story) {
        var okFranchise = franchise === "all" || story.getAttribute("data-franchise") === franchise;
        var hay = norm(story.getAttribute("data-search"));
        var okQuery = !query || hay.indexOf(query) !== -1;
        var ok = okFranchise && okQuery;
        story.hidden = !ok;
        if (ok) {
          visible += 1;
          shown += 1;
        }
      });
      group.hidden = visible === 0;
    });

    months.forEach(function (month) {
      var any = Array.prototype.some.call(month.querySelectorAll(".day-group"), function (group) {
        return !group.hidden;
      });
      var note = month.querySelector(".month-empty");
      if (note) note.hidden = any;
    });

    var filtering = franchise !== "all" || query.length > 0;
    document.querySelectorAll(".cal a[data-date]").forEach(function (day) {
      var group = document.getElementById("day-" + day.getAttribute("data-date"));
      day.classList.toggle("is-dim", filtering && (!group || group.hidden));
    });

    if (empty) empty.hidden = shown !== 0;
    if (countEl) {
      countEl.textContent = shown === 1 ? "1 story" : shown + " stories";
    }

    if (updateUrl && window.history && window.history.replaceState) {
      var url = new URL(window.location.href);
      if (slug === "all") url.searchParams.delete("franchise");
      else url.searchParams.set("franchise", slug);
      var raw = input.value.trim();
      if (raw) url.searchParams.set("q", raw);
      else url.searchParams.delete("q");
      window.history.replaceState(null, "", url);
    }
  }

  function selectChip(chip, updateUrl) {
    franchise = chip.getAttribute("data-franchise") || "all";
    slug = chip.getAttribute("data-slug") || "all";
    chips.forEach(function (other) {
      other.setAttribute("aria-pressed", other === chip ? "true" : "false");
    });
    apply(updateUrl);
  }

  chips.forEach(function (chip) {
    chip.addEventListener("click", function () {
      selectChip(chip, true);
    });
  });

  input.addEventListener("input", function () {
    window.clearTimeout(timer);
    timer = window.setTimeout(function () {
      apply(true);
    }, 120);
  });

  var params = new URLSearchParams(window.location.search);
  var initialSlug = params.get("franchise");
  var initialQuery = params.get("q");
  if (initialQuery) input.value = initialQuery;
  if (initialSlug && slugToName[initialSlug] && initialSlug !== "all") {
    var match = chips.filter(function (chip) {
      return chip.getAttribute("data-slug") === initialSlug;
    })[0];
    if (match) selectChip(match, false);
    else apply(false);
  } else {
    apply(false);
  }
})();
