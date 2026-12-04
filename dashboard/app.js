const scenes = {
  gurdaspur: {
    district: "Gurdaspur",
    input: "assets/gurdaspur_input.png",
    diagnostic: "assets/gurdaspur_diagnostic.png",
    mask: "assets/gurdaspur_mask.png",
    clusters: "assets/gurdaspur_clusters.png",
    metrics: { floodPixels: "52,677", raw: "153", operational: "17", top: [["C-1", "45,820 px"], ["C-2", "2,222 px"], ["C-3", "1,735 px"], ["C-4", "597 px"], ["C-5", "505 px"]] }
  },
  amritsar: {
    district: "Amritsar",
    input: "assets/amritsar_input.png",
    diagnostic: "assets/amritsar_diagnostic.png",
    mask: "assets/amritsar_mask.png",
    clusters: "assets/amritsar_clusters.png",
    metrics: { floodPixels: "54,512", raw: "195", operational: "12", top: [["C-1", "52,374 px"], ["C-2", "878 px"], ["C-3", "109 px"], ["C-4", "107 px"], ["C-5", "95 px"]] }
  }
};

const select = document.getElementById("sceneSelect");
const runButton = document.getElementById("runButton");
const workspace = document.getElementById("workspace");
const stage = document.getElementById("stage");

function runAnalysis() {
  const scene = scenes[select.value];
  document.getElementById("district").textContent = scene.district;
  document.getElementById("inputImage").src = scene.input;
  document.getElementById("diagnosticImage").src = scene.diagnostic;
  document.getElementById("maskImage").src = scene.mask;
  document.getElementById("clusterImage").src = scene.clusters;
  document.getElementById("inputImage").alt = `${scene.district} Sentinel-1 SAR satellite input`;
  document.getElementById("diagnosticImage").alt = `${scene.district} saved inference diagnostic panel`;
  document.getElementById("maskImage").alt = `${scene.district} predicted flood mask`;
  document.getElementById("clusterImage").alt = `${scene.district} connected flood-cluster output`;
  document.getElementById("floodPixels").textContent = scene.metrics.floodPixels;
  document.getElementById("rawComponents").textContent = scene.metrics.raw;
  document.getElementById("operationalClusters").textContent = scene.metrics.operational;
  document.getElementById("clusterTag").textContent = `${scene.metrics.operational} operational clusters`;
  document.getElementById("clusterList").innerHTML = scene.metrics.top.map(([id, pixels]) => `<div class="cluster-row"><strong>${id}</strong><span>${pixels}</span></div>`).join("");
  stage.textContent = "Results loaded";
  workspace.classList.remove("hidden");
  workspace.scrollIntoView({ behavior: "smooth", block: "start" });
}

runButton.addEventListener("click", runAnalysis);
select.addEventListener("change", () => { stage.textContent = "Ready to view"; });
