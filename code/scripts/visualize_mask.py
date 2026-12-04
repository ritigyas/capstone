
import tifffile as tiff
import numpy as np
import cv2  

def convert_to_preview(mask_path, output_preview_path):
  
    mask = tiff.imread(mask_path)
    
   
    preview_img = (mask * 255).astype(np.uint8)
    
   
    cv2.imwrite(output_preview_path, preview_img)
    print(f"Highly visible preview saved to: {output_preview_path}")

if __name__ == "__main__":
    convert_to_preview("outputs/my_test_mask.tif", "outputs/visible_flood_preview.png")