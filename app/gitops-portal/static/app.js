(function () {
  const form = document.getElementById('change-form');
  if (!form) return;
  const cards = Array.from(form.querySelectorAll('.template-card'));
  const groups = Array.from(form.querySelectorAll('.dynamic-field-group'));
  const previewName = document.getElementById('preview-template');
  const previewSummary = document.getElementById('preview-summary');
  const previewFile = document.getElementById('preview-file');
  const previewAction = document.getElementById('preview-action');
  const previewIcon = document.getElementById('preview-icon');
  const submitBtn = document.getElementById('submit-btn');
  const nameInput = document.getElementById('change_name');
  const counter = document.getElementById('change-counter');

  function selectedCard() {
    return cards.find((card) => {
      const input = card.querySelector('input[type=radio]');
      return input && input.checked;
    });
  }

  function syncFields(card) {
    if (!card) return;
    const id = card.dataset.templateId;
    groups.forEach((group) => {
      const active = group.dataset.template === id;
      group.hidden = !active;
      group.querySelectorAll('input, select, textarea').forEach((el) => {
        el.disabled = !active;
      });
    });
    cards.forEach((c) => c.classList.toggle('selected', c === card));
    if (previewName) previewName.textContent = card.dataset.templateName || '';
    if (previewSummary) previewSummary.textContent = card.dataset.templateSummary || '';
    if (previewFile) previewFile.textContent = card.dataset.templateFile || '';
    if (previewAction) previewAction.textContent = 'operation: ' + (card.dataset.templateAction || '');
    if (previewIcon) {
      const icon = card.querySelector('.tpl-icon');
      const accentClass = icon ? Array.from(icon.classList).find((x) => x.startsWith('icon-')) : 'icon-blue';
      previewIcon.className = 'config-icon ' + (accentClass || 'icon-blue');
      previewIcon.textContent = icon ? icon.textContent : '✦';
    }
  }

  cards.forEach((card) => {
    const input = card.querySelector('input[type=radio]');
    if (!input) return;
    input.addEventListener('change', () => {
      if (input.disabled) return;
      syncFields(card);
    });
    card.addEventListener('click', (ev) => {
      if (ev.target && ev.target.closest && ev.target.closest('a')) return;
      if (input.disabled) return;
      input.checked = true;
      syncFields(card);
    });
    card.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' || ev.key === ' ') {
        ev.preventDefault();
        if (!input.disabled) {
          input.checked = true;
          syncFields(card);
        }
      }
    });
    card.tabIndex = input.disabled ? -1 : 0;
  });

  syncFields(selectedCard() || cards.find((c) => !c.classList.contains('unavailable')) || cards[0]);

  function updateCounter() {
    if (!nameInput || !counter) return;
    counter.textContent = nameInput.value.length + '/60';
  }
  if (nameInput) {
    nameInput.addEventListener('input', updateCounter);
    updateCounter();
  }

  form.addEventListener('submit', () => {
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.innerHTML = 'Vytváram merge request…';
    }
  });

  function availabilitySignature(root) {
    return Array.from(root.querySelectorAll('.template-card'))
      .map((c) => c.dataset.templateId + ':' + (c.classList.contains('unavailable') ? '0' : '1'))
      .join(',');
  }

  // Availability changes when a merge request lands on main. Refresh the page
  // before the user submits a stale form (tab switch back, bfcache, idle tab).
  async function refreshIfStale() {
    if (document.hidden) return;
    try {
      const resp = await fetch(window.location.href, {
        credentials: 'same-origin',
        cache: 'no-store',
        headers: { Accept: 'text/html' },
      });
      if (!resp.ok) return;
      const html = await resp.text();
      const doc = new DOMParser().parseFromString(html, 'text/html');
      const freshForm = doc.getElementById('change-form');
      if (!freshForm) {
        if (!doc.querySelector('.template-card')) window.location.reload();
        return;
      }
      if (availabilitySignature(freshForm) !== availabilitySignature(form)) {
        window.location.reload();
      }
    } catch (err) {
      // Offline or session redirect: keep the current page.
    }
  }

  window.addEventListener('pageshow', (ev) => {
    if (ev.persisted) window.location.reload();
  });
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) refreshIfStale();
  });
  window.setInterval(refreshIfStale, 30000);
})();
