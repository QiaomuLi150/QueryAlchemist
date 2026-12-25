# Engineering blog (static site)

`site/build.py` turns the four articles in [`docs/articles`](../docs/articles) into a small static site with a reading layout in the manner of the big engineering blogs: an index page and one page per article, with the series label, title, standfirst, byline, reading time, summary box, callouts, figures that may be wider than the text column, and previous and next links. The article text is rendered from the markdown as it stands, so every sentence and number is the one in the repository; only the GitHub-specific layout around it (the header block, the summary table, the closing title cards) is drawn by the page template instead.

```bash
pip install markdown-it-py
python site/build.py        # writes _site/; open _site/index.html
```

The build fails if any local link, image or `#anchor` on a built page does not resolve. `.github/workflows/pages.yml` runs it on every pull request that touches the articles or the site, and publishes `_site` to GitHub Pages from `main`. Publishing needs one repository setting: **Settings > Pages > Build and deployment > Source: GitHub Actions**.

No web fonts, scripts or trackers: the pages use the reader's system fonts (Charter or Georgia for text, the system sans-serif for headings).
