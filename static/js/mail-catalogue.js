const search = document.getElementById('mail-model-search');
const groups = [...document.querySelectorAll('.mail-model-group')];
const initial = groups.map(group => group.open);
const normalize = text => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
search.addEventListener('input', () => {
  const query = normalize(search.value.trim());
  let matches = 0;
  groups.forEach((group, index) => {
    const category = group.querySelector('summary').textContent;
    const links = [...group.querySelectorAll('a')];
    links.forEach(link => { link.hidden = !normalize(category + ' ' + link.textContent).includes(query); });
    const count = links.filter(link => !link.hidden).length;
    matches += count;
    group.hidden = !count;
    group.open = query ? Boolean(count) : initial[index];
  });
  document.getElementById('mail-model-empty').hidden = Boolean(matches);
});
