/* Gives every table cell the heading of its column, so the phone layout in
   mobile.css can print "الحالة" above the value instead of a bare word.
   It also marks the cell that carries the identifier and the one that carries
   a status badge, so those two lead the card. The desktop table never reads
   any of this; the attributes are only used below the mobile breakpoint. */
(function () {
  function markTable(table) {
    var heads = [];
    var ths = table.querySelectorAll('thead th');
    for (var i = 0; i < ths.length; i += 1) {
      heads.push((ths[i].textContent || '').trim());
    }
    if (!heads.length) return;

    var rows = table.querySelectorAll('tbody tr');
    for (var r = 0; r < rows.length; r += 1) {
      var cells = rows[r].children;
      if (cells.length !== heads.length) continue;   /* an empty-state row spans the table */

      for (var c = 0; c < cells.length; c += 1) {
        var td = cells[c];
        if (!td.getAttribute('data-label')) td.setAttribute('data-label', heads[c]);
        td.classList.remove('mt-first', 'mt-badge', 'mt-actions');
      }

      /* the identifier: the cell holding the reference link, else the first */
      var first = cells[0];
      for (var f = 0; f < cells.length; f += 1) {
        if (cells[f].querySelector('a.tref')) { first = cells[f]; break; }
      }
      first.classList.add('mt-first');

      /* the status: the first cell that carries a badge */
      for (var b = 0; b < cells.length; b += 1) {
        if (cells[b] !== first && cells[b].querySelector('.badge')) {
          cells[b].classList.add('mt-badge');
          break;
        }
      }

      /* buttons in a cell become a full-width action row */
      for (var a = 0; a < cells.length; a += 1) {
        if (cells[a].querySelector('a.btn, button.btn')) {
          cells[a].classList.add('mt-actions');
          break;
        }
      }
    }
  }

  function run() {
    var tables = document.querySelectorAll('table.table');
    for (var t = 0; t < tables.length; t += 1) markTable(tables[t]);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', run);
  } else {
    run();
  }
})();
