// Small page-specific behaviors. Data attributes opt a page into each handler.
// Decode every label before opening print preview to avoid blank image pages.
document.querySelector('[data-print]')?.addEventListener('click', async () => {
  const images = [...document.querySelectorAll('.label-page img')];
  try { await Promise.all(images.map(image => image.decode())); window.print(); }
  catch { alert('A label image could not load. Reload this page before printing.'); }
});

// Listen only on the scan field: Enter elsewhere must keep its normal form behavior.
const scanInput = document.querySelector('[data-scan-form] input[name="serial"]');
if (scanInput) {
  scanInput.focus();
  scanInput.select();
  scanInput.addEventListener('keydown', event => {
    if (event.key === 'Enter' && !event.isComposing) {
      event.preventDefault();
      // Use native validation/submission so the existing CSRF token travels with the POST.
      scanInput.form.requestSubmit();
    }
  });
}

// Django formsets require sequential field prefixes and a matching TOTAL_FORMS count.
const recipeForm = document.querySelector('[data-recipe-form]');
if (recipeForm) {
  const total = recipeForm.querySelector('[name="ingredients-TOTAL_FORMS"]');
  const addButton = recipeForm.querySelector('[data-add-ingredient]');
  addButton.addEventListener('click', () => {
    const index = Number(total.value);
    if (index >= 100) return;
    const template = recipeForm.querySelector('[data-ingredient-template]');
    const rows = recipeForm.querySelector('[data-ingredient-rows]');
    const holder = document.createElement('div');
    // Clone the server-rendered empty form, replacing IDs, labels, and field names together.
    holder.innerHTML = template.innerHTML.replaceAll('__prefix__', String(index));
    const row = holder.firstElementChild;
    row.querySelector('[data-row-number]').textContent = index + 1;
    rows.appendChild(row);
    // Tell Django to validate the new row as part of the next recipe submission.
    total.value = index + 1;
    addButton.disabled = index + 1 >= 100;
    row.querySelector('select').focus();
  });
}

// Shopping-trip rows use a separate prefix and cap; the server enforces package totals.
const additionForm = document.querySelector('[data-addition-form]');
if (additionForm) {
  const total = additionForm.querySelector('[name="items-TOTAL_FORMS"]');
  const button = additionForm.querySelector('[data-add-trip-line]');
  button.disabled = Number(total.value) >= 50;
  button.addEventListener('click', () => {
    const index = Number(total.value);
    if (index >= 50) return;
    const holder = document.createElement('div');
    holder.innerHTML = additionForm.querySelector('[data-addition-template]').innerHTML.replaceAll('__prefix__', String(index));
    const row = holder.firstElementChild;
    row.querySelector('[data-row-number]').textContent = index + 1;
    additionForm.querySelector('[data-addition-rows]').appendChild(row);
    total.value = index + 1;
    // Keep existing row indexes stable; deleted rows are skipped by the server on save.
    button.disabled = index + 1 >= 50;
    row.querySelector('select').focus();
  });
}
