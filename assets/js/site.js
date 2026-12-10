"use strict";

(function () {
  document.addEventListener(
    "error",
    function (event) {
      var target = event.target;
      if (target && target.tagName === "IMG") target.classList.add("is-broken");
    },
    true
  );

  var moods = [
    "sticker night",
    "bird mail",
    "no spoilers",
    "concert eve",
    "zine hour",
    "velvet moon",
    "objection energy",
    "waiting room",
    "merch watch",
    "letter day"
  ];
  var lines = [
    "KayBayZ is filled with news.",
    "The birds dropped off a letter.",
    "Spoilers stay outside.",
    "A new sticker for the notebook.",
    "The nest is open.",
    "Read it like a zine.",
    "Today's letter is on the desk.",
    "Four games, zero plot twists."
  ];
  var day = Math.floor(Date.now() / 86400000);
  var mood = document.querySelector("#mood-name");
  var line = document.querySelector("#mood-line");
  if (mood) mood.textContent = moods[day % moods.length];
  if (line) line.textContent = lines[day % lines.length];
})();
