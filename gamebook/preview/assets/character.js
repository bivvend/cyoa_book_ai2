// The server owns availability, slot membership, limits and actual recovery.
export function control(id, label, className) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.dataset.control = id;
  button.setAttribute("aria-label", label);
  return button;
}

function mark(name) {
  const span = document.createElement("span");
  span.className = "ink-mark ink-" + name;
  span.setAttribute("aria-hidden", "true");
  // Let the browser downsample the whole print before cropping each mark.
  // Scaling a small CSS background tile aliases the fine engraved lines.
  const print = new Image();
  print.alt = "";
  print.src = new URL("./icons/woodcuts.png", import.meta.url);
  span.append(print);
  return span;
}

function full(item, character) {
  return item.type === "food" && item.quantity && character.food_target?.full;
}

export function renderItems(list, character) {
  const offset = list.scrollTop;
  const offers = new Map(character.actions.map(a => [a.id, a.action]));
  const entries = character.items.map(item => {
    const li = document.createElement("li");
    li.className = "item";
    const action = offers.get(item.id);
    const explain = !action && full(item, character);
    const label = item.label;
    let row;
    if (action || explain) {
      const verb = { equip: "Equip", unequip: "Unequip", consume: "Consume" }[action];
      const title = explain ? label + ": " + character.food_target.label + " is full" : verb + " " + label;
      row = control(item.id, title, "item-row");
      const description = [];
      if (item.equipped) description.push("Equipped");
      if (item.counted) description.push(item.quantity + " remaining");
      if (description.length) row.setAttribute("aria-description", description.join(". "));
      row.append(mark(action ?? "consume"));
      if (explain) row.classList.add("full");
    } else {
      row = document.createElement("span");
      row.className = "item-row";
    }
    if (item.equipped) row.append(mark("equipped"));
    const name = document.createElement("span");
    name.className = "item-name";
    name.textContent = item.counted ? item.quantity + " " + label : label;
    row.append(name);
    li.append(row);
    return li;
  });
  list.replaceChildren(...entries);
  list.scrollTop = offset;
}

function confirmAction(dialog, offer, item, character) {
  const reduce = offer?.action === "reduce";
  const form = dialog.querySelector("form");
  const input = form.querySelector("input");
  const submit = form.querySelector("[type=submit]");
  const cancel = form.querySelector("[type=button]");
  const result = form.querySelector("#prompt-result");
  const heading = form.querySelector("h2");
  const stock = form.querySelector(".stock");
  input.disabled = !reduce;
  input.closest("label").hidden = !reduce;
  stock.hidden = reduce;
  submit.hidden = !offer;
  submit.textContent = reduce ? "Reduce" : "Consume";
  cancel.textContent = offer ? "Cancel" : "Close";
  if (reduce) {
    const current = character.stats[offer.label].current;
    heading.textContent = "Reduce " + offer.label;
    input.max = offer.max_amount;
    input.value = "1";
    input.required = true;
    input.oninput = () => {
      submit.disabled = !input.validity.valid;
      result.textContent = submit.disabled ? "Enter a whole number from 1 to " + input.max + "."
        : offer.label + ": " + current + " → " + (current - input.valueAsNumber);
    };
    input.oninput();
  } else {
    const target = character.food_target;
    heading.textContent = item.label;
    stock.textContent = item.quantity + " remaining";
    submit.disabled = !offer;
    result.textContent = offer
      ? "Eat one? " + target.label + ": " + target.current + " → " + (target.current + offer.recovery)
      : target.label + " is already full.";
  }
  return new Promise(resolve => {
    cancel.onclick = dialog.oncancel = event => {
      event.preventDefault();
      dialog.close();
      resolve(null);
    };
    form.onsubmit = event => {
      event.preventDefault();
      if (!dialog.open || !offer || !form.checkValidity()) return;
      const confirmed = { action: offer.action, id: offer.id };
      if (reduce) confirmed.amount = input.valueAsNumber;
      dialog.close();
      resolve(confirmed);
    };
    dialog.showModal();
    if (reduce) input.select();
    else cancel.focus();
  });
}

export function bindCharacter(spread, read, submit) {
  const sheet = spread.querySelector(".sheet");
  const book = spread.closest(".book");
  const dialog = book.querySelector(".sheet-prompt");
  const controls = () => [...sheet.querySelectorAll("[data-control]")];
  // Use one paper label for both mouse and keyboard, outside the scrollport.
  const tip = document.createElement("span");
  tip.className = "control-tip";
  tip.setAttribute("aria-hidden", "true");
  book.append(tip);
  let hoverTimer;
  function hideTip() {
    clearTimeout(hoverTimer);
    tip.textContent = "";
  }
  function showTip(button) {
    hideTip();
    if (button.disabled || !button.isConnected || button.closest("[inert]") ||
        dialog.open || book.dataset.phase !== "reading") return;
    const rect = button.getBoundingClientRect();
    const bounds = book.getBoundingClientRect();
    tip.style.bottom = (bounds.bottom - rect.top + 4) + "px";
    tip.textContent = button.getAttribute("aria-label");
    const center = button.classList.contains("score-action") ? rect.left + rect.width / 2 : rect.right;
    const left = Math.max(bounds.width * .54, center - bounds.left - tip.offsetWidth / 2);
    tip.style.left = Math.min(left, bounds.width * .91 - tip.offsetWidth) + "px";
  }
  sheet.addEventListener("focusin", ({ target }) => {
    if (target.matches("[data-control]:focus-visible")) showTip(target);
  });
  sheet.addEventListener("pointerover", event => {
    const button = event.target.closest("[data-control]");
    if (event.pointerType === "touch" || !button || button.contains(event.relatedTarget)) return;
    hideTip();
    hoverTimer = setTimeout(() => showTip(button), 350);
  });
  sheet.addEventListener("pointerout", event => {
    const button = event.target.closest("[data-control]");
    if (button && !button.contains(event.relatedTarget)) hideTip();
  });
  sheet.addEventListener("focusout", hideTip);
  sheet.addEventListener("scroll", hideTip, true);
  window.addEventListener("resize", hideTip);
  window.addEventListener("keydown", event => {
    if (event.key === "Escape") hideTip();
  });

  let busy = false;
  sheet.addEventListener("keydown", event => {
    if (event.repeat && event.key === "Enter" && event.target.matches("[data-control]")) event.preventDefault();
  });
  sheet.addEventListener("click", async event => {
    const button = event.target.closest("[data-control]");
    if (!button || button.disabled || busy || event.detail > 1 || spread.inert ||
        book.dataset.phase !== "reading" || button.closest("[inert]") || spread.querySelector(".failure")) return;
    const { character, section } = read();
    const id = button.dataset.control;
    const offer = character.actions.find(a => a.id === id);
    const item = character.items.find(i => i.id === id);
    const index = controls().indexOf(button);
    hideTip();
    busy = true;
    try {
      const command = !offer || ["consume", "reduce"].includes(offer.action)
        ? await confirmAction(dialog, offer, item, character)
        : { action: offer.action, id };
      if (command) await submit(command);
      if (spread.querySelector(".failure")) return;
      const buttons = controls();
      const focus = read().section !== section ? spread.querySelector("h1")
        : buttons.find(b => b.dataset.control === id) ?? buttons[index] ?? buttons.at(-1)
          ?? sheet.querySelector('[aria-selected="true"]');
      focus.focus({ preventScroll: true });
    } finally {
      busy = false;
    }
  });
}
