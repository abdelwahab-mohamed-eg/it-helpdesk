/* Quick search in the header: one box, grouped results, keyboard only.
 *
 * Typing asks the server for matches (debounced, one request in flight at a
 * time), the answer is rendered as a listbox, and ↑ ↓ Enter Esc drive it
 * without ever leaving the page or touching the mouse.
 */
(function () {
  'use strict';

  var box = document.getElementById('quick-search');
  if (!box) { return; }
  var input = document.getElementById('quick-search-input');
  var list = document.getElementById('quick-search-results');

  var items = [];        // flat list of every option, in display order
  var active = -1;       // index into items
  var timer = null;
  var controller = null;
  var lastQuery = '';

  function close() {
    list.hidden = true;
    list.innerHTML = '';
    input.setAttribute('aria-expanded', 'false');
    items = [];
    active = -1;
  }

  function open() {
    list.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }

  function setActive(index) {
    var options = list.querySelectorAll('.qs-item');
    if (!options.length) { return; }
    if (index < 0) { index = options.length - 1; }
    if (index >= options.length) { index = 0; }
    for (var i = 0; i < options.length; i += 1) {
      options[i].classList.toggle('active', i === index);
      options[i].setAttribute('aria-selected', i === index ? 'true' : 'false');
    }
    active = index;
    input.setAttribute('aria-activedescendant', options[index].id);
    if (options[index].scrollIntoView) {
      options[index].scrollIntoView({ block: 'nearest' });
    }
  }

  function go(index) {
    var option = list.querySelectorAll('.qs-item')[index];
    if (!option) { return; }
    window.location.href = option.dataset.href;
  }

  function render(groups, query) {
    list.innerHTML = '';
    items = [];
    if (!groups.length) {
      var empty = document.createElement('div');
      empty.className = 'qs-empty';
      empty.textContent = 'مفيش نتايج لـ «' + query + '»';
      list.appendChild(empty);
      open();
      active = -1;
      return;
    }
    var position = 0;
    groups.forEach(function (group) {
      var head = document.createElement('div');
      head.className = 'qs-group';
      head.textContent = group.label;
      list.appendChild(head);
      group.items.forEach(function (item) {
        var row = document.createElement('a');
        row.className = 'qs-item';
        row.id = 'qs-item-' + position;
        row.href = item.url;
        row.dataset.href = item.url;
        row.setAttribute('role', 'option');
        row.setAttribute('aria-selected', 'false');
        var title = document.createElement('span');
        title.className = 'qs-title';
        title.textContent = item.title;
        row.appendChild(title);
        if (item.subtitle) {
          var sub = document.createElement('span');
          sub.className = 'qs-sub';
          sub.textContent = item.subtitle;
          row.appendChild(sub);
        }
        row.addEventListener('mouseenter', function () { setActive(position); });
        list.appendChild(row);
        items.push(item);
        position += 1;
      });
    });
    open();
    active = -1;
  }

  function search(query) {
    if (controller) { controller.abort(); }
    controller = new AbortController();
    fetch('/api/search?q=' + encodeURIComponent(query), {
      signal: controller.signal,
      headers: { Accept: 'application/json' }
    })
      .then(function (response) {
        if (!response.ok) { throw new Error('search failed'); }
        return response.json();
      })
      .then(function (data) {
        if (input.value.trim() !== query) { return; }
        render(data.groups || [], query);
      })
      .catch(function () { /* an aborted or failed search just leaves the old list */ });
  }

  input.addEventListener('input', function () {
    var query = input.value.trim();
    lastQuery = query;
    clearTimeout(timer);
    if (!query) { close(); return; }
    timer = setTimeout(function () { search(query); }, 140);
  });

  input.addEventListener('keydown', function (event) {
    if (event.key === 'ArrowDown') {
      if (list.hidden && lastQuery) { search(lastQuery); return; }
      event.preventDefault();
      setActive(active + 1);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActive(active - 1);
    } else if (event.key === 'Enter') {
      if (!list.hidden && active >= 0) {
        event.preventDefault();
        go(active);
      }
    } else if (event.key === 'Escape') {
      close();
      input.blur();
    }
  });

  document.addEventListener('click', function (event) {
    if (!box.contains(event.target)) { close(); }
  });

  box.addEventListener('submit', function (event) { event.preventDefault(); });
})();
