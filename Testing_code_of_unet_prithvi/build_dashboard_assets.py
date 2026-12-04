from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "dashboard" / "assets"


def crop_satellite_input(panel_name: str, output_name: str):
    image = Image.open(ROOT / "v" / panel_name).convert("RGB")
    width, height = image.size
    # Saved panels contain three equal diagnostic columns; crop the left SAR input column.
    crop = image.crop((0, 0, width // 3, height))
    crop.save(ASSETS / output_name, quality=92)


def main():
    ASSETS.mkdir(parents=True, exist_ok=True)
    crop_satellite_input("panel_EarthEngineExports4_gurdaspur_2025_flood_S1.png", "gurdaspur_input.png")
    crop_satellite_input("panel_EarthEngineExports6_amritsar_2025_flood_S1.png", "amritsar_input.png")


if __name__ == "__main__":
    main()
