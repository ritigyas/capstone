(() => {
  const district = document.getElementById("global-district");
  district?.addEventListener("change", () => district.form.requestSubmit());
  for (const form of document.querySelectorAll(".route-form, .planning-layout form")) {
    const button = form.querySelector('button[type="submit"]');
    const label = button.textContent;
    form.addEventListener("submit", () => {
      button.textContent = "Calculating…";
      button.disabled = true;
    });
    window.addEventListener("pageshow", () => {
      button.textContent = label;
      button.disabled = false;
    });
  }

  const zoneList = document.getElementById("zone-list");
  if (zoneList) {
    const items = [...zoneList.querySelectorAll("[data-zone]")];
    const search = document.getElementById("zone-search");
    const priority = document.getElementById("zone-priority");
    const count = document.getElementById("zone-count");
    const button = document.getElementById("show-zones");
    let expanded = false;
    function updateZones() {
      const term = search.value.toLowerCase().trim();
      const matching = items.filter(item => item.dataset.zone.includes(term) &&
        (!priority.value || item.dataset.priority === priority.value));
      const visible = new Set(expanded ? matching : matching.slice(0, 4));
      items.forEach(item => { item.hidden = !visible.has(item); });
      count.textContent = matching.length ? `Showing ${visible.size} of ${matching.length} zones` : "No matching relief zones";
      if (button) {
        button.hidden = matching.length <= 4;
        button.textContent = expanded ? "Show top zones" : "View all zones";
      }
    }
    search.addEventListener("input", updateZones);
    priority.addEventListener("change", updateZones);
    button?.addEventListener("click", () => { expanded = !expanded; updateZones(); });
    updateZones();
  }

  const container = document.getElementById("map");
  if (!container) return;
  const status = container.parentElement.querySelector(".map-status");
  const colors = { critical: "#b73046", high: "#ba591c", moderate: "#b78017", low: "#3f765c" };
  const geoStyle = (color, weight, fillOpacity = 0) => ({ color, weight, opacity: .86, fillOpacity });
  const number = new Intl.NumberFormat();
  const read = id => JSON.parse(document.getElementById(id)?.textContent || "null");
  const coords = point => [point[1], point[0]];

  function point(mapLayer, coordinates, label, color) {
    const tooltip = document.createElement("span");
    tooltip.textContent = label;
    return L.circleMarker(coords(coordinates), {
      radius: 6, color: "#fff", weight: 2, fillColor: color, fillOpacity: 1,
    }).bindTooltip(tooltip).addTo(mapLayer);
  }

  async function loadMap() {
    if (!window.L) throw new Error("Map dependency unavailable");
    const response = await fetch(container.dataset.source, { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error("Assessment request failed");
    const data = await response.json();
    if (data.assessment_version !== container.dataset.version) throw new Error("Assessment changed during load");
    const map = L.map(container, { scrollWheelZoom: false, preferCanvas: true });
    const attribution = '<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>';
    const basemap = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution, maxZoom: 19,
    });
    map.attributionControl.addAttribution(attribution);
    const majorRoads = L.geoJSON(data.major_roads, { style: geoStyle("#a3b7c7", 1) }).addTo(map);
    const boundary = L.geoJSON(data.boundary, { style: geoStyle("#375b74", 2) }).addTo(map);
    const flood = L.geoJSON(data.flood, { style: geoStyle("#2278bd", 1, .33) }).addTo(map);
    const disrupted = L.geoJSON(data.blocked, { style: geoStyle("#c84453", 2) });
    const depotLayer = L.layerGroup().addTo(map);
    data.depots.forEach(depot => point(depotLayer, depot.coordinate, depot.name, "#1d526c"));
    const overlays = {
      "Reconstructed inundation": flood,
      "Potential road disruptions": disrupted,
      "Relief distribution origin": depotLayer,
    };
    const route = read("route-data");
    const fleet = read("fleet-data");
    const focus = L.featureGroup();
    if (container.dataset.routePage) {
      disrupted.addTo(map);
      if (route) {
        const baseline = L.geoJSON(route.baseline.geometry, {
          style: { ...geoStyle("#666f8a", 6), dashArray: "8 7" },
        }).addTo(map);
        const recommended = L.geoJSON(route.recommended.geometry, { style: geoStyle("#087f76", 4) }).addTo(map);
        const endpoints = L.layerGroup().addTo(map);
        point(endpoints, route.destination, "Relief destination", "#a9501b");
        point(endpoints, route.staging, "Modeled staging point", "#9137a5");
        overlays["Baseline route"] = baseline;
        overlays["Recommended relief route"] = recommended;
        overlays["Destination and staging"] = endpoints;
        focus.addLayer(baseline).addLayer(recommended);
      }
      if (fleet?.length) {
        const palette = ["#086e81", "#803fb1", "#aa551d", "#0d7f64", "#b22d58", "#24488c"];
        const fleetLayer = L.featureGroup().addTo(map);
        fleet.forEach((geometry, index) => {
          const layer = L.geoJSON(geometry, { style: geoStyle(palette[index % palette.length], 4) });
          layer.bindTooltip(`Vehicle route ${index + 1}`).addTo(fleetLayer);
        });
        overlays["Fleet dispatch routes"] = fleetLayer;
        focus.addLayer(fleetLayer);
      }
    } else {
      const approaches = L.geoJSON(data.approaches, { style: geoStyle("#087f76", 2) });
      const priorities = L.featureGroup().addTo(map);
      const population = L.featureGroup();
      data.zones.forEach(zone => {
        const label = document.createElement("span");
        label.textContent = `${zone.name} · ${zone.residents == null ? "unknown" : number.format(zone.residents)} estimated residents`;
        L.geoJSON(zone.geometry, { style: geoStyle(colors[zone.priority] || "#596d7e", 2, .08) })
          .bindTooltip(label).addTo(priorities);
        const intensity = Math.min(.8, .1 + Math.log10(1 + (zone.residents || 0)) / 6);
        L.geoJSON(zone.geometry, { style: geoStyle("#6556a6", 1, intensity) })
          .bindTooltip(label.cloneNode(true)).addTo(population);
      });
      overlays["Population exposure by zone"] = population;
      overlays["Relief priority zones"] = priorities;
      overlays["Recommended road approaches"] = approaches;
      if (data.severity) {
        map.createPane("severity");
        map.getPane("severity").style.zIndex = "350";
        const imagery = L.imageOverlay(data.severity.url, data.severity.bounds, { pane: "severity", opacity: .8 });
        imagery.on("error", () => {
          status.hidden = false;
          status.textContent = "The severity layer could not load. Other layers remain available.";
        });
        overlays["Flood severity"] = imagery;
        const legend = document.getElementById("severity-legend");
        for (const entry of data.severity.legend) {
          const item = document.createElement("span");
          const swatch = document.createElement("i");
          swatch.style.backgroundColor = entry.color;
          item.append(swatch, entry.label);
          legend.append(item);
        }
      }
    }
    L.control.layers({ "District roads": majorRoads, "Online street map": basemap }, overlays).addTo(map);
    L.control.scale({ imperial: false }).addTo(map);
    const view = focus.getBounds().isValid() ? focus.getBounds() : boundary.getBounds();
    if (view.isValid()) map.fitBounds(view, { padding: [22, 22], maxZoom: 14 });
    else map.setView([31.8, 75.0], 9);
    status.hidden = true;
  }

  loadMap().catch(() => {
    status.classList.add("error");
    status.textContent = "The map could not load. Reload this page to try again.";
  });
})();

