(() => {
  const field = document.getElementById("comment");
  const count = document.getElementById("comment-count");
  if (!field || !count) return;
  const update = () => { count.textContent = `${Array.from(field.value).length}/500`; };
  field.addEventListener("input", update);
  update();
})();
