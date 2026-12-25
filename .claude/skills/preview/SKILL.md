---
name: preview
description: Use to preview the TechPicks site locally in a browser — e.g. "preview the site", "check it on localhost", "start the local server", "let me see the changes", "validate the design locally". Starts a static server and lists the URLs to open.
version: 0.1.0
---

# Local Preview

Serve the site locally so changes can be checked in a real browser before committing.

## Build a preview (keeps source pristine)
Affiliate links live as `{{SLUG}}` placeholders in source. To preview the fully
resolved site **without mutating source**, build into `_preview/` (gitignored):

```bash
export PROFITSHARE_API_USER=... PROFITSHARE_API_KEY=...   # for tracked links
python3 scripts/resolve-links.py     # writes products.json
python3 scripts/preview-build.py     # copies site → _preview/ and injects links
(lsof -ti:8000 | xargs kill -9 2>/dev/null; true)
cd _preview && nohup python3 -m http.server 8000 >/tmp/tp.log 2>&1 &
```

Confirm it's up: `curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8000/`

(If you only changed CSS/markup and don't care about live affiliate links, you
can skip the build and serve the repo root directly — placeholders will show as
literal `{{SLUG}}` text in buttons.)

## URLs to open
- English home: http://localhost:8000/
- Romanian home: http://localhost:8000/ro/
- An article: http://localhost:8000/articles/<slug>.html (RO: /ro/articles/<slug>.html)

## What to validate
- **Images** render (no broken icons).
- **Affiliate buttons** go somewhere real — but only after `resolve-links.py` + `inject-links.py` have run locally with `PROFITSHARE_API_USER` / `PROFITSHARE_API_KEY` set; otherwise the source still shows `{{SLUG}}`.
- **Light + dark mode**: toggle the OS appearance and refresh.
- **Responsive**: narrow the window to ~360px.
- **Language switch**: EN ↔ RO in the header.

## Notes
- To see real affiliate links locally, run the pipeline first (see `web-design` skill / `CLAUDE.md`). Remember to `git checkout -- articles/ ro/` to restore `{{...}}` placeholders before committing.
- For a deeper check (real browser automation, screenshots, Lighthouse), use the built-in `/verify` or `/run` skills.
- The server keeps running in the background across turns; if a page fails to load, restart it with the command above.
