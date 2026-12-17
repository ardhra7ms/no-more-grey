(() => {
  const hanger = document.querySelector("[data-playlist-hanger]");
  const note = document.querySelector("[data-playlist-note]");
  if (!hanger || !note) return;

  let pinned = false;
  let settleTimer;

  const liftNote = () => {
    window.clearTimeout(settleTimer);
    hanger.classList.remove("is-settling");
    void hanger.offsetWidth;
    hanger.classList.add("is-raised");
  };

  const settleNote = () => {
    hanger.classList.remove("is-raised", "is-settling");
    void hanger.offsetWidth;
    hanger.classList.add("is-settling");
    settleTimer = window.setTimeout(() => hanger.classList.remove("is-settling"), 2300);
  };

  const closePlaylist = () => {
    pinned = false;
    hanger.open = false;
  };

  note.addEventListener("pointerdown", liftNote);
  note.addEventListener("pointercancel", settleNote);
  note.addEventListener("click", (event) => {
    event.preventDefault();
    settleNote();
    pinned = !pinned;
    hanger.open = pinned;
  });

  hanger.addEventListener("pointerenter", (event) => {
    if (event.pointerType === "mouse") hanger.open = true;
  });
  hanger.addEventListener("pointerleave", () => {
    if (!pinned && !hanger.contains(document.activeElement)) hanger.open = false;
  });
  hanger.addEventListener("focusout", (event) => {
    if (!hanger.contains(event.relatedTarget)) closePlaylist();
  });
  document.addEventListener("pointerdown", (event) => {
    if (!hanger.contains(event.target)) closePlaylist();
  });
  hanger.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      note.focus();
      closePlaylist();
    }
  });
})();
