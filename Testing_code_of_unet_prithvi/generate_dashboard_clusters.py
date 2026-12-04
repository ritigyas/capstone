from pathlib import Path
import json

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage


ROOT = Path(__file__).resolve().parent.parent
MASKS = {
    "gurdaspur": ROOT / "f" / "EarthEngineExports4_gurdaspur_2025_flood_S1_mask.png",
    "amritsar": ROOT / "f" / "EarthEngineExports6_amritsar_2025_flood_S1_mask.png",
}
OUT = ROOT / "dashboard" / "assets"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    metadata = {}
    font = ImageFont.load_default()
    for district, source in MASKS.items():
        mask = np.asarray(Image.open(source).convert("L")) > 127
        labels, raw_count = ndimage.label(mask)
        sizes = np.bincount(labels.ravel())[1:]
        # Tiny isolated pixels are discarded from the operational cluster view.
        valid = [(component_id + 1, int(size)) for component_id, size in enumerate(sizes) if size >= 35]
        valid.sort(key=lambda pair: pair[1], reverse=True)
        top = valid[:8]

        canvas = np.zeros((*mask.shape, 3), dtype=np.uint8)
        canvas[mask] = (14, 42, 64)
        colours = [(29, 211, 218), (72, 169, 255), (78, 209, 147), (246, 173, 62), (184, 110, 255), (255, 118, 117), (91, 223, 166), (255, 194, 89)]
        for index, (component_id, _) in enumerate(top):
            canvas[labels == component_id] = colours[index]

        image = Image.fromarray(canvas)
        draw = ImageDraw.Draw(image)
        display_clusters = []
        for index, (component_id, size) in enumerate(top, start=1):
            ys, xs = np.where(labels == component_id)
            x, y = int(xs.mean()), int(ys.mean())
            text = f"C-{index}"
            box = draw.textbbox((x, y), text, font=font, anchor="mm")
            draw.rectangle(box, fill=(2, 8, 14))
            draw.text((x, y), text, fill=(255, 255, 255), font=font, anchor="mm")
            display_clusters.append({"id": f"C-{index}", "pixels": size})

        image.save(OUT / f"{district}_clusters.png")
        metadata[district] = {
            "detected_components": int(raw_count),
            "operational_clusters": len(valid),
            "flood_pixels": int(mask.sum()),
            "top_clusters": display_clusters,
        }
    (OUT / "cluster_metrics.json").write_text(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
