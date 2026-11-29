(() => {
  const root = document.querySelector("[data-history]");
  if (!root) return;

  const selectedNav = document.querySelector('.nav [aria-current="page"]');
  function revealHistoryTab() {
    if (!selectedNav) return;
    const nav = selectedNav.closest(".nav");
    if (nav.scrollWidth <= nav.clientWidth) return;
    const link = selectedNav.getBoundingClientRect();
    const strip = nav.getBoundingClientRect();
    if (link.left < strip.left + 4) nav.scrollLeft += link.left - strip.left - 4;
    else if (link.right > strip.right - 4) nav.scrollLeft += link.right - strip.right + 4;
  }
  revealHistoryTab();
  document.fonts?.ready.then(revealHistoryTab);

  const advanced = root.querySelector("[data-date-filters]");
  if (advanced) {
    const trigger = root.querySelector("[data-date-filter-toggle]");
    const period = advanced.querySelector('[name="period"]');
    const custom = advanced.querySelector("[data-history-custom]");
    const exact = advanced.querySelector("[data-history-exact-date]");
    const calendarDate = advanced.querySelector("[data-calendar-date]");
    const setAdvanced = (open) => {
      advanced.hidden = !open;
      trigger.setAttribute("aria-expanded", String(open));
    };
    const setDateMode = () => {
      custom.hidden = period.value !== "custom";
      exact.hidden = period.value !== "day";
      for (const group of [custom, exact]) {
        for (const field of group.querySelectorAll("[data-history-number]")) field.disabled = group.hidden;
      }
      if (calendarDate) calendarDate.disabled = !exact.hidden;
    };
    trigger.hidden = false;
    setAdvanced(advanced.hasAttribute("data-open"));
    setDateMode();
    trigger.addEventListener("click", () => setAdvanced(advanced.hidden));
    period.addEventListener("change", setDateMode);
  }

  const arabic = document.documentElement.lang.startsWith("ar");
  const digits = "٠١٢٣٤٥٦٧٨٩";
  const easternDigits = digits + "۰۱۲۳۴۵۶۷۸۹";
  const latin = (value) => value.replace(/[٠-٩۰-۹]/g, (digit) => String(easternDigits.indexOf(digit) % 10)).replace("٫", ".");
  const localize = (value) => arabic ? latin(value).replace(/[0-9]/g, (digit) => digits[digit]).replace(".", "٫") : latin(value);
  const localizeInputs = (parent) => {
    for (const input of parent.querySelectorAll("[data-history-number]")) input.value = localize(input.value);
  };
  if (arabic) {
    for (const node of root.querySelectorAll("[data-history-digits]")) {
      // Keep markup such as the calendar marker intact.
      const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
      while (walker.nextNode()) walker.currentNode.data = walker.currentNode.data.replace(/[0-9]/g, (digit) => digits[digit]);
    }
  }
  localizeInputs(root);
  root.addEventListener("focusout", (event) => {
    if (event.target.matches("[data-history-number]")) event.target.value = localize(event.target.value);
  });

  const pickerTemplate = root.querySelector("[data-history-picker-template]");
  if (pickerTemplate) {
    for (const field of root.querySelectorAll("[data-history-picker]")) {
      const picker = document.createElement("input");
      picker.type = field.dataset.historyPicker;
      if (picker.type !== field.dataset.historyPicker || typeof picker.showPicker !== "function") continue;
      const wrapper = document.createElement("div");
      wrapper.className = "history-picker-field";
      const button = pickerTemplate.content.firstElementChild.cloneNode(true);
      button.setAttribute("aria-label", picker.type === "month" ? button.dataset.monthLabel : button.dataset.dayLabel);
      button.setAttribute("aria-controls", field.id);
      picker.className = "history-native-picker";
      picker.tabIndex = -1;
      picker.setAttribute("aria-hidden", "true");
      field.before(wrapper);
      wrapper.append(field, picker, button);
      button.addEventListener("click", () => {
        picker.value = latin(field.value);
        picker.showPicker();
      });
      picker.addEventListener("change", () => { if (picker.value) field.value = localize(picker.value); });
    }
  }

  const menus = [...root.querySelectorAll("[data-history-menu]")];
  for (const menu of menus) {
    menu.addEventListener("toggle", () => {
      if (!menu.open) return;
      for (const other of menus) if (other !== menu) other.open = false;
      const trigger = menu.querySelector("summary").getBoundingClientRect();
      const panel = menu.querySelector(".history-menu-items");
      menu.classList.toggle("opens-up", window.innerHeight - trigger.bottom < panel.offsetHeight && trigger.top > panel.offsetHeight);
    });
  }
  document.addEventListener("click", (event) => {
    for (const menu of menus) if (menu.open && !menu.contains(event.target)) menu.open = false;
  });
  root.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    for (const menu of menus.filter((item) => item.open)) {
      const restore = menu.contains(document.activeElement);
      menu.open = false;
      if (restore) menu.querySelector("summary").focus();
    }
  });

  const preview = root.querySelector("[data-history-dialog]");
  if (preview && typeof preview.showModal === "function") {
    let trigger;
    const image = preview.querySelector("img");
    const error = preview.querySelector("[data-history-preview-error]");
    image.addEventListener("error", () => {
      if (!preview.open) return;
      image.hidden = true;
      error.hidden = false;
    });
    preview.addEventListener("close", () => {
      image.removeAttribute("src");
      trigger?.focus();
    });
    preview.addEventListener("click", (event) => {
      if (event.target !== preview) return;
      const box = preview.getBoundingClientRect();
      if (event.clientX < box.left || event.clientX > box.right ||
          event.clientY < box.top || event.clientY > box.bottom) preview.close();
    });
    for (const link of root.querySelectorAll("[data-history-preview]")) {
      link.addEventListener("click", (event) => {
        if (!link.dataset.historyPreview || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        trigger = link;
        preview.querySelector("h2").textContent = link.dataset.exerciseName;
        image.hidden = false;
        error.hidden = true;
        preview.showModal();
        image.src = link.dataset.historyPreview;
      });
    }
  }

  for (const group of root.querySelectorAll("[data-history-sets]")) {
    const add = group.querySelector("[data-add-set]");
    const total = group.querySelector('input[name$="-TOTAL_FORMS"]');
    const max = group.querySelector('input[name$="-MAX_NUM_FORMS"]');
    const refresh = () => {
      add.hidden = Number(total.value) >= Number(max.value);
      for (const row of group.querySelectorAll("[data-set-row]")) {
        const removed = row.querySelector('input[name$="-DELETE"]')?.checked;
        for (const field of row.querySelectorAll(".history-set-fields input")) field.disabled = removed;
      }
    };
    group.addEventListener("change", refresh);
    add.addEventListener("click", () => {
      const target = group.querySelector("[data-existing-sets]");
      const template = group.querySelector("[data-set-template]");
      target.querySelector("[data-no-sets]")?.remove();
      target.insertAdjacentHTML("beforeend", template.innerHTML.replaceAll("__prefix__", total.value));
      total.value = Number(total.value) + 1;
      localizeInputs(target.lastElementChild);
      target.lastElementChild.querySelector(".history-set-fields input")?.focus();
      refresh();
    });
    refresh();
  }

  for (const group of root.querySelectorAll("[data-import-exercise]")) {
    const include = group.querySelector('input[name="include"]');
    const targets = group.querySelector("[data-import-targets]");
    const toggle = () => {
      targets.hidden = !include.checked;
      for (const input of targets.querySelectorAll("input:not([type=hidden])")) input.disabled = !include.checked;
    };
    include.addEventListener("change", toggle);
    toggle();
  }

  const edit = root.querySelector("[data-history-dirty]");
  let allowLeave = false;
  if (edit) {
    const formValues = () => new URLSearchParams(new FormData(edit)).toString();
    const initial = formValues();
    const invalid = Boolean(edit.querySelector(".errorlist"));
    const dirty = () => !allowLeave && (invalid || formValues() !== initial);
    window.addEventListener("beforeunload", (event) => {
      if (dirty()) {
        event.preventDefault();
        event.returnValue = true;
      }
    });
    const leave = edit.querySelector("[data-history-leave]");
    for (const link of root.querySelectorAll("[data-history-cancel], .history-back")) {
      link.addEventListener("click", (event) => {
        if (!dirty() || typeof leave.showModal !== "function") return;
        event.preventDefault();
        leave.showModal();
      });
    }
    leave.querySelector("[data-history-stay]").addEventListener("click", () => leave.close());
    leave.querySelector("[data-history-leave-link]").addEventListener("click", () => { allowLeave = true; });
  }
  for (const form of root.querySelectorAll("[data-history-submit]")) {
    form.addEventListener("submit", (event) => {
      if (form.dataset.submitting) {
        event.preventDefault();
        return;
      }
      allowLeave = true;
      form.dataset.submitting = "true";
      form.querySelector('button[type="submit"]')?.setAttribute("disabled", "");
    });
    window.addEventListener("pageshow", () => {
      if (!form.dataset.submitting) return;
      allowLeave = false;
      delete form.dataset.submitting;
      form.querySelector('button[type="submit"]')?.removeAttribute("disabled");
    });
  }
})();
