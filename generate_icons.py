#!/usr/bin/env python3
"""
Generate PWA icons from SVG favicon using Pillow.
Run: pip install pillow && python generate_icons.py
"""

import os
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    print("Installing Pillow...")
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "Pillow"])
    from PIL import Image, ImageDraw, ImageFont

# Icon sizes needed for PWA
ICON_SIZES = [72, 96, 128, 144, 152, 192, 384, 512]

# Paths
ICONS_DIR = Path(__file__).parent / "app" / "static" / "icons"

# Hireco brand colors
PRIMARY_BLUE = "#2563eb"
PRIMARY_INDIGO = "#4f46e5"
WHITE = "#ffffff"
DARK_BG = "#0f172a"

def create_briefcase_icon(size, bg_color=PRIMARY_BLUE):
    """Create a briefcase icon programmatically."""
    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    
    # Scale factor
    s = size / 64.0
    
    # Background rounded rectangle
    radius = int(16 * s)
    margin = int(1 * s)
    draw.rounded_rectangle(
        [margin, margin, size - margin, size - margin],
        radius=radius,
        fill=bg_color
    )
    
    # Inner border for depth
    inner_margin = int(2 * s)
    inner_radius = int(15 * s)
    # Draw a subtle white overlay for inner border effect
    overlay = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)
    overlay_draw.rounded_rectangle(
        [inner_margin, inner_margin, size - inner_margin, size - inner_margin],
        radius=inner_radius,
        outline=(255, 255, 255, 51),  # rgba(255,255,255,0.2)
        width=int(2 * s)
    )
    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img)
    
    # Briefcase handle
    handle_top = int(20 * s)
    handle_bottom = int(22 * s)
    handle_left = int(24 * s)
    handle_right = int(40 * s)
    handle_curve = int(14 * s)
    
    # Handle arch
    draw.rounded_rectangle(
        [handle_left, handle_top, handle_right, handle_bottom],
        radius=int(4 * s),
        fill=(255, 255, 255, 242)  # white with 0.95 opacity
    )
    
    # Briefcase body
    body_top = int(21 * s)
    body_left = int(12 * s)
    body_right = int(52 * s)
    body_bottom = int(52 * s)
    body_radius = int(6 * s)
    
    draw.rounded_rectangle(
        [body_left, body_top, body_right, body_bottom],
        radius=body_radius,
        fill=(255, 255, 255, 255)
    )
    
    # Pocket line
    pocket_top = int(32 * s)
    pocket_bottom = int(30 * s)
    # Draw trapezoid for pocket
    points = [
        (body_left, pocket_top),
        (int(18 * s), int(35 * s)),
        (int(46 * s), int(35 * s)),
        (body_right, pocket_top)
    ]
    draw.polygon(points, fill=(219, 234, 254, 255))  # #DBEAFE
    
    # Center clasp
    clasp_left = int(28 * s)
    clasp_top = int(29 * s)
    clasp_right = int(36 * s)
    clasp_bottom = int(36 * s)
    draw.rounded_rectangle(
        [clasp_left, clasp_top, clasp_right, clasp_bottom],
        radius=int(2 * s),
        fill=PRIMARY_BLUE
    )
    
    # Star/accent in clasp
    center_x = int(32 * s)
    center_y = int(32.5 * s)
    star_r = int(1.5 * s)
    draw.ellipse(
        [center_x - star_r, center_y - star_r, center_x + star_r, center_y + star_r],
        fill="#FBBF24"  # amber-400
    )
    
    return img

def generate_icons():
    """Generate PNG icons at multiple sizes."""
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    
    print(f"Generating icons in: {ICONS_DIR}")
    
    for size in ICON_SIZES:
        output_path = ICONS_DIR / f"icon-{size}x{size}.png"
        print(f"Generating {size}x{size} -> {output_path.name}")
        
        img = create_briefcase_icon(size)
        img.save(output_path, 'PNG')
    
    # Generate maskable icon (192x192 with safe zone)
    maskable_path = ICONS_DIR / "icon-192x192-maskable.png"
    print(f"Generating maskable icon -> {maskable_path.name}")
    img = create_briefcase_icon(192, bg_color=PRIMARY_BLUE)
    img.save(maskable_path, 'PNG')
    
    # Generate badge for notifications (72x72)
    badge_path = ICONS_DIR / "badge-72x72.png"
    print(f"Generating badge -> {badge_path.name}")
    img = create_briefcase_icon(72, bg_color=PRIMARY_BLUE)
    img.save(badge_path, 'PNG')
    
    # Generate apple touch icon (180x180)
    apple_path = ICONS_DIR / "apple-touch-icon.png"
    print(f"Generating apple touch icon -> {apple_path.name}")
    img = create_briefcase_icon(180, bg_color=PRIMARY_BLUE)
    img.save(apple_path, 'PNG')
    
    # Also copy to static root for apple-touch-icon reference
    apple_root = Path(__file__).parent / "app" / "static" / "apple-touch-icon.png"
    img.save(apple_root, 'PNG')
    
    # Generate screenshots placeholder
    screenshots_dir = Path(__file__).parent / "app" / "static" / "screenshots"
    screenshots_dir.mkdir(parents=True, exist_ok=True)
    
    # Wide screenshot (1280x720)
    wide_img = Image.new('RGB', (1280, 720), DARK_BG)
    wide_draw = ImageDraw.Draw(wide_img)
    # Add a simple representation
    wide_draw.text((640, 360), "Hireco - Job Search", fill=WHITE, anchor="mm")
    wide_img.save(screenshots_dir / "home-wide.png", 'PNG')
    
    # Narrow screenshot (750x1334)
    narrow_img = Image.new('RGB', (750, 1334), DARK_BG)
    narrow_draw = ImageDraw.Draw(narrow_img)
    narrow_draw.text((375, 667), "Hireco - Job Search", fill=WHITE, anchor="mm")
    narrow_img.save(screenshots_dir / "home-narrow.png", 'PNG')
    
    print("\n✅ All icons generated successfully!")
    print(f"Icons saved to: {ICONS_DIR}")
    print(f"Screenshots saved to: {screenshots_dir}")

if __name__ == "__main__":
    generate_icons()