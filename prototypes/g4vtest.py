from PIL import Image, ImageFilter, ImageOps, ImageEnhance
import numpy as np
from rich.console import Console
from rich.text import Text

console = Console()

def convert_image_to_ultra_ascii(image_path, target_width=100):
    try:
        image = Image.open(image_path).convert("RGB")
    except IOError as e:
        print(f"Unable to open image: {e}")
        return

    # 1. Resize maintaining aspect ratio. 
    # Because we use half-blocks (2 pixels vertically per character), 
    # we multiply by 1.0 (instead of 0.5) so the final print isn't squished.
    width, height = image.size
    aspect_ratio = height / width
    target_height = int(target_width * aspect_ratio)
    
    # We resize to the target height, but later process in steps of 2
    image = image.resize((target_width, target_height), Image.Resampling.LANCZOS)
    
    # 2. Convert to Grayscale and mask the dark background
    grayscale = image.convert("L")
    
    # 3. Edge Detection (Sobel)
    # This finds the structural lines of her face and hair network
    edges = grayscale.filter(ImageFilter.FIND_EDGES)
    
    # 4. Convert to numpy to blend Luminance and Edges
    gray_arr = np.array(grayscale)
    edge_arr = np.array(edges)
    
    # We want the final "brightness" to be a combination of:
    # - The overall glowing brightness of the pixel (gray_arr)
    # - The sharp edges (edge_arr)
    # This ensures we get both the solid bright spots AND the thin lines.
    combined = np.maximum(gray_arr, edge_arr * 1.5)
    
    # Apply a hard threshold to ignore background noise
    combined[combined < 40] = 0
    
    # 5. Map to ASCII using half-blocks for 2x vertical resolution
    ascii_rows = []
    
    for y in range(0, target_height - 1, 2):
        row_str = ""
        for x in range(target_width):
            top_val = combined[y, x]
            bot_val = combined[y+1, x]
            
            # Determine the character based on top and bottom pixel intensity
            if top_val > 120 and bot_val > 120:
                char = "█"  # Solid block
            elif top_val > 120:
                char = "▀"  # Upper half block
            elif bot_val > 120:
                char = "▄"  # Lower half block
            elif top_val > 60 or bot_val > 60:
                char = "▒"  # Medium shade (for glowing aura)
            elif top_val > 20 or bot_val > 20:
                char = "░"  # Light shade (for faint network lines)
            else:
                char = " "  # Background
                
            row_str += char
        ascii_rows.append(row_str)

    # 6. Apply the Freeda Cyan-Purple Gradient
    text = Text()
    total_lines = len(ascii_rows)

    for i, line in enumerate(ascii_rows):
        # Gradient interpolation: #00f3ff (Cyan top) -> #a855f7 (Purple bottom)
        ratio = i / max(1, total_lines)
        r = int(0 + (168 - 0) * ratio)
        g = int(243 + (85 - 243) * ratio)
        b = int(255 + (247 - 255) * ratio)
        color_hex = f"#{r:02x}{g:02x}{b:02x}"
        
        text.append(line + "\n", style=color_hex)

    # Print to terminal
    console.print(text)
    
    # Save to file
    with open("freeda_ascii.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(ascii_rows))
    print("Saved to freeda_ascii.txt")

if __name__ == "__main__":
    # Try target_width=100 or 120 for even more detail
    convert_image_to_ultra_ascii("/Users/fredomollo/Desktop/freeda-face.png", target_width=100)