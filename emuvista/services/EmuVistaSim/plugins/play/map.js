// Keep the camera on the container: /live replaces the entire SVG as players move.
function setupMap(container) {
  const maxZoom = 32;
  const pointers = new Map();
  const clamp = (n, low, high) => Math.min(high, Math.max(low, n));
  let svg, bounds, markers, player;
  let zoom = 1, x = 0, y = 0;

  // Local commands POST and redirect back to this page. Restore this tab's view once.
  if (!online) {
    const key = "play-map:" + document.title;
    try {
      const saved = JSON.parse(sessionStorage.getItem(key));
      sessionStorage.removeItem(key);
      if (Array.isArray(saved) && saved.length === 3 && saved.every(Number.isFinite)) {
        [zoom, x, y] = saved;
        zoom = clamp(zoom, 1, maxZoom);
      }
      document.querySelector("form").addEventListener("submit", () => {
        sessionStorage.setItem(key, JSON.stringify([zoom, x, y]));
      });
    } catch { /* Storage may be disabled. */ }
  }

  function draw() {
    // Limit the view to the map and preserve the initial aspect ratio and padding.
    const w = bounds.width / zoom, h = bounds.height / zoom;
    x = clamp(x, bounds.x + w / 2, bounds.x + bounds.width - w / 2);
    y = clamp(y, bounds.y + h / 2, bounds.y + bounds.height - h / 2);
    svg.setAttribute("viewBox", [x - w / 2, y - h / 2, w, h].join(" "));
    for (const [marker, radius] of markers) marker.setAttribute("r", radius / zoom);
    container.classList.toggle("zoomed", zoom > 1);
    byId("zoom-level").textContent = +zoom.toFixed(1) + "×";
    byId("zoom-in").disabled = zoom >= maxZoom;
    byId("zoom-out").disabled = byId("map-reset").disabled = zoom <= 1;
    byId("map-locate").disabled = !player;
  }

  function showMap(next) {
    svg = next;
    const box = svg.viewBox.baseVal;
    bounds = {x: box.x, y: box.y, width: box.width, height: box.height};
    markers = Array.from(svg.querySelectorAll(".player-marker"), m => [m, m.r.baseVal.value]);
    player = svg.querySelector(online ? "[data-self]" : ".player-marker");
    draw();
    if (svg !== container.firstElementChild) container.replaceChildren(svg);
  }

  // Convert screen pixels to SVG units, including any letterboxing around the map.
  function move(scale, from, to = from) {
    if (!svg) return;
    const next = clamp(scale, 1, maxZoom);
    if (from) {
      const rect = svg.getBoundingClientRect();
      const cx = rect.left + rect.width / 2, cy = rect.top + rect.height / 2;
      const fit = Math.min(svg.clientWidth / bounds.width, svg.clientHeight / bounds.height);
      x += ((from.x - cx) / zoom - (to.x - cx) / next) / fit;
      y += ((from.y - cy) / zoom - (to.y - cy) / next) / fit;
    }
    zoom = next;
    draw();
  }

  byId("zoom-in").onclick = () => move(zoom * 2);
  byId("zoom-out").onclick = () => move(zoom / 2);
  byId("map-reset").onclick = () => move(1);
  byId("map-locate").onclick = () => {
    // The world layer has scale(1 -1), while viewBox coordinates increase downwards.
    x = player.cx.baseVal.value;
    y = -player.cy.baseVal.value;
    move(Math.max(zoom, 4));
  };
  container.addEventListener("wheel", event => {
    if (!svg || !event.deltaY || (zoom === 1 && event.deltaY > 0 && !event.ctrlKey)) return;
    event.preventDefault();
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? svg.clientHeight : 1;
    move(zoom * 2 ** clamp(-event.deltaY * unit / 300, -1, 1), event);
  }, {passive: false});
  container.ondblclick = event => move(zoom * 2, event);

  function gesture() {
    const [a, b] = pointers.values();
    if (!b) return a;
    return {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, distance: Math.hypot(a.x - b.x, a.y - b.y)};
  }
  container.onpointerdown = event => {
    if (!svg || event.button !== 0 || pointers.size >= 2) return;
    container.setPointerCapture(event.pointerId);
    pointers.set(event.pointerId, event);
    container.classList.add("dragging");
  };
  container.onpointermove = event => {
    if (!pointers.has(event.pointerId)) return;
    const before = gesture();
    pointers.set(event.pointerId, event);
    const after = gesture();
    move(before.distance ? zoom * after.distance / before.distance : zoom, before, after);
  };
  container.onlostpointercapture = event => {
    pointers.delete(event.pointerId);
    if (!pointers.size) container.classList.remove("dragging");
  };
  container.onkeydown = event => {
    if (!svg || event.ctrlKey || event.metaKey || event.altKey) return;
    const arrows = {ArrowLeft: [60, 0], ArrowRight: [-60, 0], ArrowUp: [0, 60], ArrowDown: [0, -60]};
    if (Object.hasOwn(arrows, event.key)) {
      const [dx, dy] = arrows[event.key];
      move(zoom, {x: 0, y: 0}, {x: dx, y: dy});
    } else if (event.key === "+" || event.key === "=") move(zoom * 2);
    else if (event.key === "-") move(zoom / 2);
    else if (event.key === "0") move(1);
    else return;
    event.preventDefault();
  };

  if (container.firstElementChild) showMap(container.firstElementChild);
  return showMap;
}
