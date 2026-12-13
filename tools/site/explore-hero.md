# Explore hero image

- Files: `explore-hero-1536.webp` (1536 × 864) and `explore-hero-768.webp` (768 × 432), WebP made from one image.
- Origin: generated with Figma AI (image generation in Figma) on 2026-12-13 for the UX v3.2 design, at the owner's
  request. The picture: a charging station with its cable in the foreground, a charging site with a canopy and a parked
  car behind it, the background blurred and faded to the left.
- Content: no brand, no logo, no people, no real place.
- Use: the photo of the Explore page (`tools/render_site.py`, `view_explore`). The static page embeds the 768 px file;
  the server (`tools/ev_web.py`) also serves the 1536 px file at `/site/img/`.
- The hotspot positions in `HERO_SPOTS` (percent of the image) belong to this image: a new image needs new positions.
