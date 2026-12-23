const menuToggle = document.querySelector("[data-menu-toggle]");

if (menuToggle) {
  menuToggle.addEventListener("click", () => {
    const isOpen = document.body.classList.toggle("menu-open");
    menuToggle.setAttribute("aria-expanded", String(isOpen));
  });
}

const groupSelect = document.querySelector("[data-period-group-select]");
const groupInfo = document.querySelector("[data-period-group-info]");

if (groupSelect && groupInfo) {
  const updateGroupInfo = () => {
    const option = groupSelect.options[groupSelect.selectedIndex];
    if (!option || !option.dataset.career) {
      groupInfo.textContent = "Selecciona un grupo para consultar su carrera, nivel y turno.";
      return;
    }
    groupInfo.textContent = `Carrera: ${option.dataset.career}. Nivel: ${option.dataset.level}. Turno: ${option.dataset.shift}.`;
  };

  groupSelect.addEventListener("change", updateGroupInfo);
  updateGroupInfo();
}
