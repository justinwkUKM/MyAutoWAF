"use strict";
const $ = id => document.getElementById(id);
const drawer = document.querySelector("dialog");
const panel = $("panel");
const money = n => "RM " + (n / 100).toLocaleString("en-MY");
const glyph = id => '<svg aria-hidden="true"><use href="#' + id + '"/></svg>';
const read = (key, fallback) => {
  try { return JSON.parse(localStorage.getItem("forma." + key)) ?? fallback; }
  catch { return fallback; }
};
const write = (key, value) => {
  try { localStorage.setItem("forma." + key, JSON.stringify(value)); } catch {}
};
let products = [], category = "All", delivery = 0, threshold = 0;
let cart = read("bag", {}), saved = new Set(read("saved", []));
let method = "ship", screen = "", pending = false;
const product = sku => products.find(p => p.sku === sku);
const bagItems = () => products.filter(p => cart[p.sku] > 0);
const subtotal = () => bagItems().reduce((sum, p) => sum + p.price * cart[p.sku], 0);
const shipping = () => method === "collect" || subtotal() >= threshold ? 0 : delivery;

async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw Error(typeof data.detail === "string" ? data.detail : "Please check your bag and try again.");
  return data;
}
function photo(p, extra = "") {
  const axis = [0.45, 50, 99.55];
  return `<span class="photo ${extra}" role="img" aria-label="${p.name}, ${p.finish}"
    style="--x:${axis[p.tile % 3]}%; --y:${axis[Math.floor(p.tile / 3)]}%"></span>`;
}
function action(type, label, sku = "", more = "") {
  return `<button class="icon ${type}" aria-label="${label}" data-action="${type}" data-sku="${sku}" ${more}>
    ${glyph(({add:"plus",remove:"close",save:"heart"})[type] || type)}</button>`;
}
function favorite(p) {
  return action("save", "Save " + p.name, p.sku, 'aria-pressed="' + saved.has(p.sku) + '"');
}
function updateTools() {
  const count = bagItems().reduce((n, p) => n + cart[p.sku], 0);
  $("count").textContent = count;
  $("saved-dot").hidden = !saved.size;
  document.querySelectorAll('[data-action="save"]').forEach(el => {
    el.setAttribute("aria-pressed", String(saved.has(el.dataset.sku)));
  });
}
function render() {
  const items = products.filter(p => category === "All" || p.category === category);
  const sort = $("sort").value;
  if (sort === "ascending") items.sort((a,b) => a.price-b.price);
  if (sort === "descending") items.sort((a,b) => b.price-a.price);
  if (sort === "name") items.sort((a,b) => a.name.localeCompare(b.name));
  $("heading").textContent = category === "All" ? "Shop all" : category;
  $("number").textContent = items.length + (items.length === 1 ? " piece" : " pieces");
  document.querySelectorAll("nav button").forEach(el => {
    el.setAttribute("aria-current", String(el.dataset.category === category));
  });
  $("products").innerHTML = items.map(p => `
    <article class="card">
      <div class="art">
        <button class="open-product" aria-label="View ${p.name}" data-action="detail" data-sku="${p.sku}">${photo(p)}</button>
        ${favorite(p)}
        ${p.stock ? action("add", "Add " + p.name + " to bag", p.sku) : ""}
      </div>
      <div class="between caption">
        <button class="product-name" data-action="detail" data-sku="${p.sku}">${p.name}</button>
        <span class="price">${money(p.price)}</span>
      </div>
      <div class="meta">${p.stock ? p.finish : "Sold out"}</div>
    </article>`).join("");
  updateTools();
}
async function load() {
  const data = await request("/api/products");
  products = data.products;
  delivery = data.delivery;
  threshold = data.free_from;
  cart = Object.fromEntries(products.filter(p => Number.isInteger(cart[p.sku]) && cart[p.sku] > 0)
    .map(p => [p.sku,cart[p.sku]]));
  render();
}
function show(view, title, content) {
  screen = view;
  $("panel-title").textContent = title;
  panel.innerHTML = content;
  if (!drawer.open) drawer.showModal();
  drawer.scrollTop = 0;
  drawer.querySelector('[data-action="close"]').focus({preventScroll:true});
}
const primary = (a,text,sku="") => `<button class="primary" data-action="${a}" data-sku="${sku}">${text}</button>`;
const link = (a,text) => `<button class="text-link" data-action="${a}">${text}</button>`;
function viewProduct(p) {
  show("detail",p.name,`
    ${photo(p)}
    <div class="between"><h3>${money(p.price)}</h3>${favorite(p)}</div>
    <p class="muted">${p.finish} · ${p.dimensions}</p>
    <p>${p.description}</p>
    ${p.stock ? primary("add","Add to bag",p.sku) : "<p>Sold out</p>"}
    <p class="center">${link("shipping","Delivery & collection")}</p>`);
}
function results(items,empty) {
  return items.map(p => `<div class="row">
    ${photo(p,"thumb")}
    <div class="grow">
      <button class="product-name" data-action="detail" data-sku="${p.sku}">${p.name}</button>
      <p class="muted">${money(p.price)} · ${p.stock ? p.finish : "Sold out"}</p>
    </div>
    ${screen === "saved" ? favorite(p) : ""}
    ${p.stock ? action("add","Add " + p.name + " to bag",p.sku) : ""}
  </div>`).join("") || `<p>${empty}</p>`;
}
function showSaved() {
  show("saved","Saved items","");
  panel.innerHTML = results(products.filter(p => saved.has(p.sku)), "Tap the heart on a piece to save it here.");
}
function search() {
  show("search","Search",'<input id="query" type="search" placeholder="Search by name, colour or material" aria-label="Search the collection"><div id="matches" aria-live="polite"></div>');
  const input = $("query");
  function filter() {
    const query = input.value.toLowerCase().trim();
    const matches = products.filter(p => [p.category,p.name,p.description,p.finish].join(" ").toLowerCase().includes(query));
    $("matches").innerHTML = results(matches,"No pieces match your search. Try another colour or material.");
  }
  input.oninput = filter;
  input.focus();
  filter();
}
function saveBag() {
  write("bag",cart);
  updateTools();
}
function change(sku,delta) {
  const p = product(sku);
  const next = (cart[sku] || 0) + delta;
  if (delta > 0 && next > Math.min(10,p.stock)) {
    showBag("You’ve reached the available quantity for " + p.name + ".");
    return;
  }
  if (next > 0) cart[sku] = next;
  else delete cart[sku];
  saveBag();
  showBag();
}
function showBag(message = "") {
  const items = bagItems();
  const content = items.map(p => `<div class="row">
    ${photo(p,"thumb")}
    <div class="grow">
      <div class="between"><button class="product-name" data-action="detail" data-sku="${p.sku}">${p.name}</button>
        <span class="price">${money(p.price*cart[p.sku])}</span></div>
      <div class="between"><div class="quantity">
        ${action("minus","Decrease " + p.name,p.sku)}
        <span>${cart[p.sku]}</span>
        ${action("plus","Increase " + p.name,p.sku,cart[p.sku]>=Math.min(10,p.stock)?"disabled":"")}
      </div>
      <button class="text-link" data-action="remove" data-sku="${p.sku}">Remove</button></div>
    </div>
  </div>`).join("");
  show("bag","Shopping bag",`
    ${message ? '<p role="alert" class="notice">' + message + '</p>' : ""}
    ${items.length ? `
      <p class="muted">${subtotal() >= threshold ? "Your bag qualifies for complimentary delivery." : "Add " + money(threshold-subtotal()) + " for complimentary delivery."}</p>
      ${content}
      <div class="summary between total"><span>Subtotal</span><span>${money(subtotal())}</span></div>
      ${primary("checkout","Checkout")}
      <p class="center">${link("close","Continue shopping")}</p>`
      : '<p>Your bag is empty.</p>' + primary("shop","Browse the collection")}
    <p class="center">${link("orders","My orders")}</p>`);
}
function summary(amount,fee) {
  return `<div class="summary">
    <div class="between"><span>Subtotal</span><span>${money(amount)}</span></div>
    <div class="between"><span>Delivery</span><span>${fee ? money(fee) : "Free"}</span></div>
    <div class="between total"><span>Total</span><span>${money(amount+fee)}</span></div></div>`;
}
function reviewLines(lines) {
  return lines.map(item => `<div class="between"><span>${item.quantity} × ${item.name}</span><span>${money(item.quantity*item.price)}</span></div>`).join("");
}
function checkout() {
  if (!bagItems().length) return showBag();
  show("checkout","Checkout",`
    <p class="notice">Practice checkout. No payment will be taken and no goods will be sent.</p>
    <h3>Delivery method</h3>
    <label class="option"><input type="radio" name="delivery" value="ship" ${method==="ship"?"checked":""}>Standard delivery · ${subtotal() >= threshold ? "Free" : money(delivery)}</label>
    <label class="option"><input type="radio" name="delivery" value="collect" ${method==="collect"?"checked":""}>Studio collection · Free</label>
    <p class="muted" id="destination"></p>
    <h3>Order summary</h3>
    ${reviewLines(bagItems().map(p => ({...p,quantity:cart[p.sku]})))}
    <div id="totals"></div><p role="alert" class="error" id="error"></p>
    ${primary("place","Place demo order")}
    <p class="center">${link("bag","Edit bag")}</p>`);
  const update = () => {
    $("destination").textContent = method==="collect" ? "Sample pickup · Forma Studio, Kuala Lumpur" : "Sample address · 12 Jalan Contoh, 50000 Kuala Lumpur";
    $("totals").innerHTML = summary(subtotal(),shipping());
  };
  panel.querySelectorAll("input").forEach(input => input.onchange = () => {method=input.value;update();});
  update();
}
const ref = order => order.id.slice(0,8).toUpperCase();
async function place(button) {
  if (pending) return;
  pending = true;
  button.disabled = true;
  button.textContent = "Placing order…";
  try {
    const signature = JSON.stringify([cart,method]);
    const last = read("pending",null);
    const id = last?.signature === signature ? last.id : crypto.randomUUID();
    write("pending",{signature,id});
    const order = await request("/api/orders",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({order_id:id,delivery:method,quantities:cart})});
    cart = {};
    saveBag();
    write("pending",null);
    show("receipt","Order confirmed",`
      <p class="notice">Your demo order has been saved. No money was charged.</p>
      <h3>Order #${ref(order)}</h3><p class="muted">${method==="ship"?"Standard delivery":"Studio collection"}</p>
      ${reviewLines(order.items)}${summary(order.subtotal,order.shipping)}
      ${primary("shop","Continue shopping")}<p class="center">${link("orders","My orders")}</p>`);
    load().catch(() => {});
  } catch (e) {
    $("error").textContent = e.message;
    button.disabled = false;
    button.textContent = "Try again";
    load().catch(() => {});
  } finally { pending=false; }
}
async function orders() {
  show("orders","My orders","Loading your orders…");
  try {
    const list = await request("/api/orders");
    if (screen !== "orders") return;
    panel.innerHTML = '<p class="muted">Recent demo orders on this browser</p>' + (list.map(o => `
      <h3>Order #${ref(o)}</h3>
      <p class="muted">${new Date(o.created_at).toLocaleDateString("en-GB")} · ${o.delivery==="ship"?"Delivery":"Collection"}</p>
      ${reviewLines(o.items)}${summary(o.subtotal,o.shipping)}`).join("") || "<p>No orders yet.</p>") + primary("shop","Continue shopping");
  } catch { if (screen==="orders") panel.textContent="Unable to load previous orders. Please try again."; }
}
function selectCategory(name) {
  drawer.close();
  category=name;
  render();
  $("collection").scrollIntoView();
}
$("sort").onchange=render;
drawer.oncancel = event => {if(pending) event.preventDefault();};
drawer.onclick = event => {if (!pending && event.clientX < drawer.getBoundingClientRect().left) drawer.close();};
document.addEventListener("click",event => {
  const button=event.target.closest("[data-action],[data-category]");
  if (!button || pending) return;
  event.preventDefault();
  const {action:kind,category:name,sku}=button.dataset;
  if (name) return selectCategory(name);
  switch(kind) {
    case "menu":
      show("menu","Collections",Array.from(document.querySelectorAll("nav button")).map(b =>
        `<button class="menu-item" data-category="${b.dataset.category}">${b.textContent}</button>`).join("") + '<button class="menu-item" data-action="orders">My orders</button>'); break;
    case "shop": selectCategory("All");break;
    case "close": drawer.close();break;
    case "detail": viewProduct(product(sku));break;
    case "search": search();break;
    case "saved": showSaved();break;
    case "save":
      if(saved.has(sku)) saved.delete(sku); else saved.add(sku);
      write("saved",[...saved]);
      updateTools();
      if (drawer.open && screen==="saved") showSaved();
      break;
    case "bag": showBag(); break;
    case "add": case "plus": change(sku,1);break;
    case "minus": change(sku,-1);break;
    case "remove": change(sku,-cart[sku]);break;
    case "checkout": checkout();break;
    case "place": place(button);break;
    case "orders": orders();break;
    case "shipping": show("shipping","Delivery & collection",'<p>Standard delivery is RM 15, or free for orders of RM 300 or more. Studio collection in Kuala Lumpur is complimentary.</p><p>This is a practice shop. Checkout uses sample details, with no payment or real shipment.</p>'+primary("bag","View bag"));break;
    case "about": show("about","About Forma",'<p>Forma brings together simple pieces for the everyday rituals of home, from the first cup of coffee to the last light switched off at night.</p><p>Explore a fictional Kuala Lumpur homewares shop. You can place a practice order without spending money or sharing personal details.</p>'+primary("shop","Explore the collection"));break;
  }
});
load().catch(() => { $("products").innerHTML='<p>We couldn’t load the collection. <a class="text-link" href="/">Reload the shop</a></p>'; });
