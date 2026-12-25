---
name: web-design
description: Use when designing, building, or restyling pages/components for the TechPicks site — e.g. "redesign the homepage", "style this section", "make it look premium", "add a new layout/component", "improve the visual design", "fix the styling". Enforces the premium design system and the preview-before-commit workflow.
version: 0.1.0
---

# TechPicks Web Design

Maintain a **premium, modern, editorial** look (think The Verge / Wirecutter / Linear). Visual quality is a first-class requirement. When in doubt, choose restraint, whitespace, and consistency over decoration.

## Golden rules
- All visual values come from the design tokens in `style.css` (`:root`). **Never** hardcode colors, spacing, radii, or shadows inline or as magic numbers.
- **No inline `style=""` for layout.** Add a class and style it in `style.css`.
- One accent color only (indigo). No rainbow palettes, no clip-art, no emoji-as-icons.
- Every interactive element needs a visible `:focus-visible` state and WCAG AA contrast (≥4.5:1).
- Mobile-first; verify at 360px, 768px, 1280px.
- Support light AND dark mode — add any new color as a token in both the `:root` and the `@media (prefers-color-scheme: dark)` block.

## Design tokens (defined in `style.css`)
- Color: `--color-bg`, `--color-surface`, `--color-border`, `--color-text`, `--color-muted`, `--color-accent` (indigo), `--color-accent-hover`.
- Spacing (4px scale): `--space-1` … `--space-24`. Use only these.
- Radius: `--radius-sm/md/lg/full`. Elevation: `--shadow-sm/md/lg`.
- Type: Inter via Google Fonts; headings tight tracking (`-0.02em`/`-0.03em`), weight 700–800; body 17px / line-height 1.7.

## Component patterns (reuse, don't reinvent)
- **Header**: sticky, translucent `backdrop-filter: blur`, logo wordmark left, nav + `.lang-switch` right.
- **Cards** (`.article-card`): 16:9 image, `--shadow-sm` → `--shadow-md` + `translateY(-2px)` on hover.
- **Buttons / affiliate CTAs** (`.btn-affiliate`): solid accent, `--radius-sm`, hover darken + lift, focus ring.
- **Article body**: `.article-full` (max-width ~720px), `.specs-table`, `.pros-cons`, `.cta-box`.

## Bilingual + structure
- Every page exists in English (root) and Romanian (`ro/` mirror). Set correct `<html lang>` and `hreflang` alternates. See `CLAUDE.md` → "Language".
- New `<head>` must include: Inter preconnect+link, both `theme-color` metas, canonical, OG tags, JSON-LD.

## Required workflow (do this every time)
1. Make the change in HTML/`style.css`.
2. Run the pipeline so generated content + links stay correct:
   `python scripts/generate-meta.py && python scripts/check-internal.py`
   (and `generate-placeholders.py` + `optimize-images.py` if images changed).
3. **Preview locally** — use the `preview` skill (starts a server at http://localhost:8000) and check the page in light mode, dark mode, and a narrow mobile width.
4. Only after it looks right, restore `{{...}}` affiliate placeholders if you ran inject, then commit.

## Don't
- Don't commit injected affiliate links — source HTML must keep `{{SLUG}}` placeholders (CI re-injects).
- Don't introduce a second font family or accent color.
- Don't skip the dark-mode token or the local preview.
