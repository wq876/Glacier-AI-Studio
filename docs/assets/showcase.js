(() => {
  const compare = document.getElementById("compare");
  const range = document.getElementById("compareRange");

  if (compare && range) {
    const update = () => {
      compare.style.setProperty("--position", `${range.value}%`);
      range.setAttribute(
        "aria-valuetext",
        `原始影像占 ${range.value}%，模型识别占 ${100 - Number(range.value)}%`,
      );
    };
    range.addEventListener("input", update);
    update();
  }

  const video = document.getElementById("projectVideo");
  const trigger = document.getElementById("videoTrigger");

  if (video && trigger) {
    trigger.addEventListener("click", async () => {
      trigger.hidden = true;
      try {
        await video.play();
      } catch {
        trigger.hidden = false;
      }
    });

    video.addEventListener("play", () => {
      trigger.hidden = true;
    });
  }
})();
