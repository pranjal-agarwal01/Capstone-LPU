/*
 * Part 3: capture the RMS category list from the Log Request form.
 *
 * The two Category Types use different forms (frmMtsMessage.aspx?ctype=R and ?ctype=M):
 * - Academic and Administrative Issues: Master Category > Category > Sub Category. RMS shows the
 *   dealing person only after a Sub Category is picked, and it differs per Sub Category, so the
 *   script picks each one in turn (about 560 requests; it took 3 minutes on 30 Oct 2026).
 * - Maintenance / Electrical Complaints: Category > Specific Category, with no dealing person;
 *   these requests go to whoever covers the Block the student picks, so the Block list is kept too.
 *
 * Read-only: it changes the dropdowns to see what loads, and never submits anything.
 *
 * 1. Sign in to UMS, open RMS > Log Request, press Agree & Proceed and pick a Category Type.
 * 2. Open the browser console (F12 > Console), paste this whole file and press Enter.
 *    Chrome asks you to type "allow pasting" the first time.
 * 3. Wait for "Done": it downloads rms_taxonomy_<type>.json. Move that file into data/raw/.
 * Repeat for the other Category Type, then run analysis/build_taxonomy.py.
 */
window.rmsTaxonomyRun = (async () => {
  const FORMS = [
    {
      type: 'Academic and Administrative Issues',
      master: 'ddlMCategory',
      category: 'ddlCategory',
      sub: 'ddlSubCategory',
      dealing: 'lblDealingOffical', // spelt as on the form
    },
    {
      type: 'Maintenance / Electrical Complaints',
      masterName: 'Maintenance / Electrical', // this form has no master level
      category: 'ddlSubCategory',
      sub: 'ddlSpecificCategory',
      blocks: 'ddlBlock',
    },
  ];
  const PAUSE_MS = 300; // between selections, to go easy on the server
  const START_WAIT_MS = 1500; // how long a dropdown change gets to start loading
  const LOAD_TIMEOUT_MS = 20000;

  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const byId = (id) => document.getElementById(id); // re-read each time: a partial update replaces the dropdowns

  // Each dropdown change is an ASP.NET partial-page update; wait until it has finished.
  const prm = window.Sys && Sys.WebForms && Sys.WebForms.PageRequestManager
    ? Sys.WebForms.PageRequestManager.getInstance()
    : null;

  function options(id) {
    const select = byId(id);
    if (!select) return [];
    return [...select.options]
      .map((o) => ({ value: o.value, name: clean(o.text) }))
      .filter((o) => o.value && o.value !== '0' && o.value !== '-1' && !/^-*\s*select\b/i.test(o.name));
  }

  async function choose(id, value) {
    const select = byId(id);
    if (!select) throw new Error(`Dropdown ${id} not found`);
    select.value = value;
    select.dispatchEvent(new Event('change', { bubbles: true }));
    const started = Date.now();
    while (!prm.get_isInAsyncPostBack() && Date.now() - started < START_WAIT_MS) await sleep(50);
    while (prm.get_isInAsyncPostBack()) {
      if (Date.now() - started > LOAD_TIMEOUT_MS) throw new Error(`Timed out loading after choosing ${value}`);
      await sleep(100);
    }
    await sleep(PAUSE_MS);
  }

  try {
    const form = FORMS.find((f) => byId(f.master || f.sub));
    if (!form) throw new Error('No RMS Log Request form on this page. Open it and pick a Category Type first.');
    if (!prm) throw new Error('This page does not use partial-page updates, so the script cannot follow it.');
    const dealingPerson = () => clean((byId(form.dealing) || {}).textContent) || null;

    const result = { captured_at: new Date().toISOString(), category_type: form.type, page: location.pathname, masters: [] };
    const masters = form.master ? options(form.master) : [{ value: '', name: form.masterName }];
    for (const [i, m] of masters.entries()) {
      window.rmsTaxonomyProgress = `${i + 1}/${masters.length} ${m.name}`;
      console.log(window.rmsTaxonomyProgress);
      if (form.master) await choose(form.master, m.value);
      const master = { ...m, categories: [] };
      for (const c of options(form.category)) {
        await choose(form.category, c.value);
        const subs = [];
        for (const s of options(form.sub)) {
          if (!form.dealing) {
            subs.push(s);
            continue;
          }
          await choose(form.sub, s.value);
          subs.push({ ...s, dealing_person: dealingPerson() });
        }
        // A Category with no Sub Categories shows its dealing person as soon as it is picked.
        const category = form.dealing && !subs.length ? { ...c, dealing_person: dealingPerson() } : { ...c };
        master.categories.push({ ...category, subs });
      }
      result.masters.push(master);
    }
    if (form.blocks) result.blocks = options(form.blocks);

    window.rmsTaxonomy = result;
    const subs = result.masters.flatMap((m) => m.categories.flatMap((c) => c.subs)).length;
    window.rmsTaxonomyProgress = `Done: ${result.masters.length} master categories, ${subs} sub-categories`;
    console.log(`${window.rmsTaxonomyProgress} (${result.category_type}).`);
    if (!window.rmsTaxonomyNoDownload) {
      const slug = result.category_type.toLowerCase().replace(/[^a-z]+/g, '_').replace(/^_|_$/g, '');
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' }));
      link.download = `rms_taxonomy_${slug}.json`;
      link.click();
    }
  } catch (err) {
    window.rmsTaxonomyError = err.message;
    console.error(`RMS capture stopped: ${err.message}`);
  }
})();
