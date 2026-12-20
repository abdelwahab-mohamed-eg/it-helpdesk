/* A searchable employee picker.
 *
 * The app has four places where a person is chosen from a list of everybody on
 * staff: assigning a device, editing a device, opening a ticket on someone's
 * behalf, and the disks page filter. A dropdown of a hundred names is unusable,
 * so each of those selects is turned into a box you type in.
 *
 * The select stays in the form, hidden, and still carries the value: the server
 * and the browser's own validation see exactly what they saw before. Nothing
 * here is required for the page to work - without this file the selects are
 * ordinary dropdowns.
 */
(function () {
  'use strict';

  var MAX_VISIBLE = 60;

  /* Arabic and Latin, typed the way people type it: without the diacritics,
     with أ or ا, with ة or ه, in any case. */
  function normalize(text) {
    return (text || '')
      .replace(/[\u064B-\u0652\u0670\u0640]/g, '')
      .replace(/[أإآٱ]/g, 'ا')
      .replace(/ى/g, 'ي')
      .replace(/ة/g, 'ه')
      .replace(/\s+/g, ' ')
      .trim()
      .toLowerCase();
  }

  function Picker(select, uid) {
    this.select = select;
    this.uid = uid;
    this.options = [];
    this.filtered = [];
    this.active = -1;
    this.build();
    this.bind();
  }

  Picker.prototype.build = function () {
    var select = this.select;
    var self = this;

    this.options = Array.prototype.map.call(select.options, function (option, index) {
      var label = (option.textContent || '').replace(/\s+/g, ' ').trim();
      var department = option.getAttribute('data-department') || '';
      if (!department && label.indexOf(' — ') > -1) {
        department = label.split(' — ').slice(1).join(' — ').trim();
      }
      return {
        index: index,
        value: option.value,
        label: label,
        department: department,
        search: normalize(label + ' ' + department),
        disabled: option.disabled
      };
    });

    var wrapper = document.createElement('div');
    wrapper.className = 'picker';

    var input = document.createElement('input');
    input.type = 'text';
    input.className = 'form-control picker-input';
    input.setAttribute('role', 'combobox');
    input.setAttribute('aria-expanded', 'false');
    input.setAttribute('aria-autocomplete', 'list');
    input.setAttribute('autocomplete', 'off');
    input.setAttribute('spellcheck', 'false');
    input.placeholder = select.getAttribute('data-placeholder') || 'اكتب اسم الموظف…';

    var clear = document.createElement('button');
    clear.type = 'button';
    clear.className = 'picker-clear';
    clear.setAttribute('aria-label', 'مسح الاختيار');
    clear.textContent = '×';
    clear.hidden = true;

    var list = document.createElement('ul');
    list.className = 'picker-list';
    list.setAttribute('role', 'listbox');
    list.hidden = true;

    var hint = document.createElement('p');
    hint.className = 'picker-hint';
    hint.hidden = true;

    select.parentNode.insertBefore(wrapper, select);
    wrapper.appendChild(input);
    wrapper.appendChild(clear);
    wrapper.appendChild(list);
    wrapper.appendChild(hint);
    wrapper.appendChild(select);
    select.classList.add('picker-native');
    select.setAttribute('tabindex', '-1');

    this.wrapper = wrapper;
    this.input = input;
    this.clear = clear;
    this.list = list;
    this.hint = hint;

    this.setInputFromSelect();
    /* A hidden select that is required cannot be focused, and the browser then
       refuses to submit without saying why. The requirement moves to this box:
       without JavaScript the select keeps it and behaves as before. */
    this.required = Boolean(select.required);
    if (this.required) {
      select.required = false;
      input.setAttribute('aria-required', 'true');
    }
  };

  Picker.prototype.selectedOption = function () {
    var index = this.select.selectedIndex;
    return index >= 0 ? this.options[index] : null;
  };

  Picker.prototype.setInputFromSelect = function () {
    var option = this.selectedOption();
    var label = option && option.value ? option.label : '';
    this.input.value = label;
    this.clear.hidden = !this.select.value;
    this.input.classList.toggle('has-value', Boolean(this.select.value));
  };

  Picker.prototype.open = function () {
    if (!this.list.hidden) {
      return;
    }
    this.filter(this.input.value === (this.selectedOption() || {}).label ? '' : this.input.value);
    this.list.hidden = false;
    this.input.setAttribute('aria-expanded', 'true');
    var self = this;
    document.addEventListener('mousedown', this.outside = function (event) {
      if (!self.wrapper.contains(event.target)) {
        self.close(true);
      }
    });
  };

  Picker.prototype.close = function (restore) {
    if (this.list.hidden) {
      return;
    }
    this.list.hidden = true;
    this.input.setAttribute('aria-expanded', 'false');
    this.input.removeAttribute('aria-activedescendant');
    this.active = -1;
    if (this.outside) {
      document.removeEventListener('mousedown', this.outside);
      this.outside = null;
    }
    if (restore) {
      this.setInputFromSelect();
    }
  };

  Picker.prototype.filter = function (query) {
    var needle = normalize(query);
    var matches = [];
    for (var i = 0; i < this.options.length; i += 1) {
      var option = this.options[i];
      if (option.disabled) {
        continue;
      }
      if (!needle || option.search.indexOf(needle) > -1) {
        matches.push(option);
      }
      if (matches.length >= MAX_VISIBLE) {
        break;
      }
    }
    this.filtered = matches;
    this.render();
  };

  Picker.prototype.render = function () {
    var self = this;
    var list = this.list;
    list.innerHTML = '';

    if (!this.filtered.length) {
      var empty = document.createElement('li');
      empty.className = 'picker-empty';
      empty.textContent = 'مفيش موظف بالاسم ده';
      list.appendChild(empty);
      this.active = -1;
      return;
    }

    this.filtered.forEach(function (option, position) {
      var item = document.createElement('li');
      item.className = 'picker-option';
      item.id = 'picker-option-' + self.uid + '-' + position;
      item.setAttribute('role', 'option');
      item.setAttribute('aria-selected', String(option.value === self.select.value));

      var name = document.createElement('span');
      name.className = 'picker-name';
      name.textContent = option.label;
      item.appendChild(name);

      if (option.department && option.label.indexOf(option.department) === -1) {
        var department = document.createElement('span');
        department.className = 'picker-department';
        department.textContent = option.department;
        item.appendChild(department);
      }

      item.addEventListener('mousedown', function (event) {
        event.preventDefault();
        self.choose(option);
      });

      list.appendChild(item);
    });

    this.active = this.filtered.findIndex(function (option) {
      return option.value === self.select.value;
    });
    if (this.active < 0) {
      this.active = 0;
    }
    this.highlight(this.active);
  };

  Picker.prototype.highlight = function (position) {
    var items = this.list.querySelectorAll('.picker-option');
    if (!items.length) {
      return;
    }
    if (position < 0) {
      position = items.length - 1;
    }
    if (position >= items.length) {
      position = 0;
    }
    for (var i = 0; i < items.length; i += 1) {
      items[i].classList.toggle('active', i === position);
    }
    this.active = position;
    var current = items[position];
    this.input.setAttribute('aria-activedescendant', current.id);
    var list = this.list;
    var top = current.offsetTop;
    var bottom = top + current.offsetHeight;
    if (top < list.scrollTop) {
      list.scrollTop = top;
    } else if (bottom > list.scrollTop + list.clientHeight) {
      list.scrollTop = bottom - list.clientHeight;
    }
  };

  Picker.prototype.choose = function (option) {
    this.select.value = option.value;
    this.select.dispatchEvent(new Event('change', { bubbles: true }));
    this.input.value = option.value ? option.label : '';
    this.clear.hidden = !option.value;
    this.hint.hidden = true;
    this.input.classList.remove('is-invalid');
    this.input.classList.toggle('has-value', Boolean(option.value));
    this.close(false);
    this.input.focus();
  };

  Picker.prototype.bind = function () {
    var self = this;

    this.input.addEventListener('focus', function () {
      self.open();
      self.input.select();
    });

    this.input.addEventListener('input', function () {
      self.open();
      self.filter(self.input.value);
    });

    this.input.addEventListener('keydown', function (event) {
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        self.open();
        self.highlight(self.active + 1);
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        self.open();
        self.highlight(self.active - 1);
      } else if (event.key === 'Enter') {
        if (!self.list.hidden && self.filtered.length) {
          event.preventDefault();
          self.choose(self.filtered[self.active]);
        }
      } else if (event.key === 'Escape') {
        if (!self.list.hidden) {
          event.preventDefault();
          self.close(true);
        }
      } else if (event.key === 'Tab') {
        self.close(true);
      }
    });

    this.input.addEventListener('blur', function () {
      window.setTimeout(function () {
        if (self.list.hidden) {
          self.setInputFromSelect();
        }
      }, 120);
    });

    this.clear.addEventListener('mousedown', function (event) {
      event.preventDefault();
      var empty = self.options.filter(function (option) {
        return option.value === '';
      })[0];
      if (empty) {
        self.choose(empty);
      } else {
        self.select.value = '';
        self.setInputFromSelect();
      }
      self.input.focus();
    });

    this.select.addEventListener('change', function () {
      self.setInputFromSelect();
    });

    /* A required picker has to fail the way a select fails: the form does not
       submit, the box is focused, and a line says what is missing. */
    var form = this.select.form;
    if (form) {
      form.addEventListener('submit', function (event) {
        if (self.required && !self.select.value) {
          event.preventDefault();
          self.input.classList.add('is-invalid');
          self.hint.textContent = 'اختار الموظف الأول';
          self.hint.hidden = false;
          self.input.focus();
        }
      });
    }
  };

  var counter = 0;

  function start() {
    Array.prototype.forEach.call(
      document.querySelectorAll('select[data-picker]'),
      function (select) {
        if (select.dataset.pickerReady) {
          return;
        }
        select.dataset.pickerReady = '1';
        counter += 1;
        select.pickerInstance = new Picker(select, counter);
      }
    );
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
