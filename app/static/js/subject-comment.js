(() => {
  const field = document.getElementById('subject-comment');
  const count = document.getElementById('subject-comment-count');
  if (!field || !count) return;
  const update = () => {
    const length = Array.from(field.value.replace(/\r\n?/g, '\n')).length;
    count.textContent = `${length}/500`;
    field.setCustomValidity(length > 500 ? 'El comentario admite hasta 500 caracteres.' : '');
  };
  field.addEventListener('input', update);
  update();
})();
