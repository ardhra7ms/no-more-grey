(() => {
  const letter = document.querySelector("#letter");
  const envelopeStage = document.querySelector(".envelope-stage");
  const openButton = document.querySelector("[data-open-letter]");
  const closeButton = document.querySelector("[data-close-letter]");
  const flipper = document.querySelector(".envelope-flipper");
  const flap = document.querySelector(".envelope-flap");
  const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  let opening = false;

  function setLetterState(isOpen, moveFocus) {
    letter.hidden = !isOpen;
    envelopeStage.hidden = isOpen;
    document.body.dataset.letterOpen = String(isOpen);
    openButton.setAttribute("aria-expanded", String(isOpen));
    document.querySelectorAll(".language-switch a").forEach((link) => {
      const url = new URL(link.href);
      url.hash = isOpen ? "letter" : "";
      link.href = url.href;
    });
    if (moveFocus) {
      const target = isOpen ? document.querySelector("#letter-title") : openButton;
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: "nearest", behavior: "instant" });
    }
  }

  closeButton.hidden = false;
  setLetterState(location.hash === "#letter", false);

  async function openLetter() {
    if (opening) return;
    opening = true;
    openButton.disabled = true;
    const firstFlip = flipper.animate(
      [{ transform: "rotateY(0deg)" }, { transform: "rotateY(90deg)" }],
      { duration: reducedMotion() ? 0 : 325, easing: "ease-in", fill: "forwards" }
    );
    await firstFlip.finished;
    envelopeStage.dataset.side = "back";
    const secondFlip = flipper.animate(
      [{ transform: "rotateY(90deg)" }, { transform: "rotateY(180deg)" }],
      { duration: reducedMotion() ? 0 : 325, easing: "ease-out", fill: "forwards" }
    );
    await secondFlip.finished;
    const flapAnimation = flap.animate(
      [{ transform: "rotateX(0deg)" }, { transform: "rotateX(180deg)" }],
      { duration: reducedMotion() ? 0 : 400, easing: "ease-in-out", fill: "forwards" }
    );
    await flapAnimation.finished;
    history.replaceState(null, "", "#letter");
    setLetterState(true, true);
    delete envelopeStage.dataset.side;
    firstFlip.cancel();
    secondFlip.cancel();
    flapAnimation.cancel();
    openButton.disabled = false;
    opening = false;
  }
  openButton.addEventListener("click", openLetter);
  closeButton.addEventListener("click", () => {
    history.replaceState(null, "", location.pathname + location.search);
    setLetterState(false, true);
  });
  window.addEventListener("hashchange", () => setLetterState(location.hash === "#letter", true));

  const dialog = document.querySelector("#share-dialog");
  const shareButton = document.querySelector("[data-open-share]");
  const status = document.querySelector("#share-status");
  const korean = document.documentElement.lang === "ko";
  const siteUrl = new URL("./", location.href);
  const isPublished = location.protocol === "https:" &&
    location.hostname === "ardhra7ms.github.io";

  shareButton.addEventListener("click", () => {
    status.textContent = "";
    document.querySelector("#share-description").textContent = isPublished
      ? (korean ? "QR 코드를 스캔해 편지를 열거나 저장해서 나눠 보세요." : "Scan to open the letter, or save the QR code to print and share.")
      : (korean ? "로컬 미리보기입니다. ardhra7ms의 GitHub Pages에 사이트를 게시하면 QR 코드를 다운로드할 수 있어요." : "This is a local preview. The downloadable QR code will appear here after the site is published through ardhra7ms on GitHub Pages.");
    document.querySelector("#published-sharing").hidden = !isPublished;
    if (isPublished) {
      const image = document.querySelector("#site-qr");
      image.hidden = false;
      image.onerror = () => {
        image.hidden = true;
        document.querySelector("#download-qr").hidden = true;
        status.textContent = korean ? "QR 코드를 불러오지 못했어요. 사이트 링크는 복사할 수 있어요." : "The QR code could not be loaded. You can still copy the site link.";
      };
      image.src = new URL("assets/site-qr.svg", siteUrl).href;
      const download = document.querySelector("#download-qr");
      download.hidden = false;
      download.href = image.src;
    }
    dialog.showModal();
  });
  dialog.addEventListener("close", () => shareButton.focus());
  document.querySelector("[data-close-share]").addEventListener("click", () => dialog.close());
  document.querySelector("#copy-link").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(siteUrl.href);
      status.textContent = korean ? "사이트 링크를 복사했어요." : "Site link copied.";
    } catch (error) {
      status.textContent = korean ? `링크를 복사하지 못했어요. 이 주소를 직접 복사해 주세요: ${siteUrl.href}` : `The link could not be copied. Copy this address instead: ${siteUrl.href}`;
      console.error("Could not copy site link:", error);
    }
  });
})();
