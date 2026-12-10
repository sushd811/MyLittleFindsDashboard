# The Little Finds dashboard

This dashboard displays public Instagram profile counts, recent YouTube uploads and numbered product listings from the brand’s Linktree. The verified feed starts with the public launch snapshot. Private creator analytics, Linktree click totals and affiliate earnings stay outside the public feed.

## GitHub Pages deployment

Use a repository with `main` as the default branch. Under **Settings → Pages**, select **GitHub Actions** as the publishing source. Run **Refresh and deploy The Little Finds** from the Actions tab, then open the URL reported by the deployment job. The site and `feed.json` are served from the same Pages directory.

The workflow runs daily at 08:00, 13:00 and 22:00 Asia/Kolkata. GitHub may queue scheduled runs. Each run checks the brand identity, deduplicates records by source IDs and retains the most recent verified data when a source fails. A partial refresh publishes source error indicators and fails the workflow after deployment so the error is visible in GitHub Actions.

## Local preview

Run `python refresh.py` to check sources and update `feed.json`. Run `python -m http.server 8000` and open `http://localhost:8000` for a preview.
