const resultFilters = document.querySelector('[data-mobile-result-filters]');
if (resultFilters) {
  const mobile = window.matchMedia('(max-width: 650px)');
  const adaptFilters = () => { resultFilters.open = !mobile.matches; };
  mobile.addEventListener('change', adaptFilters);
  adaptFilters();
}

document.querySelectorAll('[data-result-filter]').forEach((select) => {
  select.addEventListener('change', () => {
    const form = select.form;
    if (select.name === 'career_id' || select.name === 'period_id') {
      const group = form.elements.namedItem('period_group_id');
      if (group) group.value = '';
    }
    if (select.name === 'period_id') {
      ['version_id', 'subject_id', 'campaign_id'].forEach((name) => {
        const field = form.elements.namedItem(name);
        if (field) field.value = '';
      });
    }
    form.requestSubmit();
  });
});

document.querySelectorAll('[data-print-report]').forEach((button) => {
  button.addEventListener('click', () => window.print());
});
