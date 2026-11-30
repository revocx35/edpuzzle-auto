"""A local rehearsal page.

Edpuzzle cannot be replayed on demand, so this page mirrors the markup the
solver relies on (radio choices inside a card, a Submit/Continue pair, a
feedback node, an open-ended editor, and a Finish button) and runs its own tiny
state machine. A self-test job drives it exactly like a real assignment, which
proves the answering path without an account or an unfinished assignment.
"""

FIXTURE_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Rehearsal assignment — Edpuzzle Auto self-test</title>
  <style>
    body { margin: 0; font: 15px/1.5 -apple-system, Segoe UI, Roboto, sans-serif;
           background: #0b0f14; color: #e8eef7; }
    header { padding: 14px 22px; border-bottom: 1px solid #1d2733; display: flex;
             justify-content: space-between; }
    main { padding: 26px; max-width: 920px; margin: 0 auto; }
    .stage { background: #121a24; border: 1px solid #223040; border-radius: 14px; padding: 22px; }
    .prompt { font-size: 19px; margin-bottom: 16px; }
    .choice { display: flex; gap: 10px; align-items: center; padding: 10px 12px;
              border: 1px solid #223040; border-radius: 10px; margin-bottom: 9px; cursor: pointer; }
    .choice:hover { border-color: #2f6fed; }
    input[type="radio"], input[type="checkbox"] { accent-color: #2f6fed; }
    textarea { width: 100%; min-height: 110px; background: #0d141c; color: #e8eef7;
               border: 1px solid #223040; border-radius: 10px; padding: 12px; font: inherit; }
    button { margin-top: 14px; background: #2f6fed; color: white; border: 0; border-radius: 9px;
             padding: 10px 18px; font: inherit; cursor: pointer; }
    button[disabled] { background: #253044; color: #6c7b8f; cursor: not-allowed; }
    .feedback { margin-top: 14px; font-weight: 600; }
    .feedback.correct { color: #35c07a; }
    .feedback.incorrect { color: #ef6a6a; }
    .hidden { display: none; }
    video { width: 100%; max-width: 520px; background: #000; border-radius: 10px; }
    .meta { color: #8b9bb0; font-size: 13px; }
  </style>
</head>
<body>
<header>
  <strong>Rehearsal assignment</strong>
  <span class="meta" id="progress">Progress 0%</span>
</header>
<main>
  <section class="stage" id="overview">
    <h2>Chemical reactions — rehearsal</h2>
    <p class="meta">A stand-in assignment used to check the solver end to end.</p>
    <button id="start">Start</button>
  </section>

  <section class="stage hidden" id="player">
    <div id="videohost"></div>
    <p class="meta" id="clock">0:00</p>
  </section>

  <section class="stage question-card hidden" id="card">
    <div class="prompt" id="prompt" data-test-id="question-prompt"></div>
    <div id="choices"></div>
    <div id="editor"></div>
    <button id="submit" disabled>Submit</button>
    <div class="feedback" id="feedback"></div>
    <button id="continue" class="hidden">Continue</button>
  </section>

  <section class="stage hidden" id="finishcard">
    <p class="meta">All questions answered.</p>
    <button id="finish">Finish</button>
  </section>

  <section class="stage hidden" id="done">
    <h2>You finished!</h2>
    <p class="meta">Rehearsal complete — the solver pressed Finish.</p>
  </section>
</main>

<script>
(function () {
  var QUESTIONS = [
    { prompt: "What does work equal in physics?", choices: ["W = F * d", "W = m * a", "W = P / t"] },
    { prompt: "In your own words, why does a balloon of hydrogen and oxygen make a loud bang?",
      open: true }
  ];

  var index = -1;
  var answered = 0;
  var progress = document.getElementById("progress");
  var card = document.getElementById("card");
  var promptEl = document.getElementById("prompt");
  var choicesEl = document.getElementById("choices");
  var editorEl = document.getElementById("editor");
  var submitEl = document.getElementById("submit");
  var feedbackEl = document.getElementById("feedback");
  var continueEl = document.getElementById("continue");
  var clock = document.getElementById("clock");
  var selected = [];

  // A video element that reports itself as playing, so the solver's player
  // checks behave exactly as they do against a real embed.
  var t = 0;
  setInterval(function () {
    t = Math.min(t + 1, 599);
    clock.textContent = Math.floor(t / 60) + ":" + String(Math.floor(t % 60)).padStart(2, "0");
  }, 1000);

  // Like the real assignment page: nothing to play until the player is opened.
  function mountVideo() {
    var v = document.createElement("video");
    v.muted = true;
    v.setAttribute("playsinline", "");
    Object.defineProperty(v, "duration", { get: function () { return 600; } });
    Object.defineProperty(v, "currentTime", { get: function () { return t; }, set: function (x) { t = x; } });
    Object.defineProperty(v, "paused", { get: function () { return false; } });
    Object.defineProperty(v, "ended", { get: function () { return false; } });
    document.getElementById("videohost").appendChild(v);
  }

  function render() {
    var q = QUESTIONS[index];
    choicesEl.innerHTML = "";
    editorEl.innerHTML = "";
    feedbackEl.textContent = "";
    feedbackEl.className = "feedback";
    feedbackEl.removeAttribute("data-test-id");
    continueEl.classList.add("hidden");
    submitEl.disabled = true;
    if (q.open) {
      var ta = document.createElement("textarea");
      ta.setAttribute("role", "textbox");
      ta.setAttribute("data-test-id", "response");
      ta.addEventListener("input", function () { submitEl.disabled = ta.value.trim().length === 0; });
      editorEl.appendChild(ta);
    } else {
      q.choices.forEach(function (text, i) {
        var label = document.createElement("label");
        label.className = "choice";
        label.setAttribute("data-test-id", "choice-" + i);
        var input = document.createElement("input");
        input.type = "radio";
        input.name = "single-choice";
        input.value = String(i);
        input.addEventListener("change", function () { submitEl.disabled = false; });
        var span = document.createElement("span");
        span.textContent = text;
        label.appendChild(input);
        label.appendChild(span);
        choicesEl.appendChild(label);
      });
    }
  }

  function showCard(i) {
    index = i;
    promptEl.textContent = QUESTIONS[i].prompt;
    card.classList.remove("hidden");
    render();
  }

  function next() {
    card.classList.add("hidden");
    if (index + 1 < QUESTIONS.length) {
      setTimeout(function () { showCard(index + 1); }, 1200);
    } else {
      document.getElementById("finishcard").classList.remove("hidden");
    }
  }

  document.getElementById("start").addEventListener("click", function () {
    document.getElementById("overview").classList.add("hidden");
    document.getElementById("player").classList.remove("hidden");
    mountVideo();
    showCard(0);
  });

  submitEl.addEventListener("click", function () {
    answered += 1;
    progress.textContent = "Progress " + Math.round(answered / QUESTIONS.length * 100) + "%";
    feedbackEl.textContent = "Correct!";
    feedbackEl.className = "feedback correct";
    feedbackEl.setAttribute("data-test-id", "feedback-content");
    var inputs = card.querySelectorAll("input");
    for (var i = 0; i < inputs.length; i += 1) { inputs[i].disabled = true; }
    var ta = card.querySelector("textarea");
    if (ta) { ta.disabled = true; ta.readOnly = true; }
    submitEl.disabled = true;
    continueEl.classList.remove("hidden");
    window.__FIXTURE__ = window.__FIXTURE__ || {};
    window.__FIXTURE__.lastAnswer = (ta ? ta.value : (card.querySelector("input:checked") || {}).value) || "";
  });

  continueEl.addEventListener("click", next);

  document.getElementById("finish").addEventListener("click", function () {
    document.getElementById("finishcard").classList.add("hidden");
    document.getElementById("player").classList.add("hidden");
    document.getElementById("done").classList.remove("hidden");
    progress.textContent = "Progress 100%";
    window.__FIXTURE__ = { answered: answered, finished: true };
  });
})();
</script>
</body>
</html>
"""
