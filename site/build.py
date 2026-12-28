"""Builds the engineering blog (a static site for GitHub Pages) from the five articles in docs/articles.

    pip install markdown-it-py        # the only dependency (MIT)
    python site/build.py              # writes _site/ ; open _site/index.html

The article text is rendered from the markdown as it stands: nothing is rewritten except the GitHub-specific layout around it (the header block,
the summary box, the callouts, the closing series cards), which the page template draws instead. Images are copied next to the pages; links to
other repository files point to the file on GitHub; links between the articles point to their pages."""
import html
import re
import shutil
import subprocess
from pathlib import Path

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "docs" / "articles"
OUT = ROOT / "_site"
REPO = "https://github.com/QiaomuLi150/QueryAlchemist"
SITE = "https://qiaomuli150.github.io/QueryAlchemist/"          # where the Pages workflow publishes it
AUTHOR = ("QiaomuLi150", "https://github.com/QiaomuLi150")
ARTICLES = ["01_inside_queryalchemist.md", "02_enterprise_scale_knowledge_discovery.md", "03_institutional_experience_and_trusted_reuse.md", "04_governed_analytical_execution.md",
            "05_evaluating_architectural_complexity.md"]
PAGE = {f: f.replace("_", "-").removesuffix(".md") + ".html" for f in ARTICLES}
# Pages of the version 1.3 series whose addresses the 2.0.0 series no longer uses. Each keeps a short notice at its old address (with a delayed redirect to
# the series index), so an old link still lands somewhere honest. The article text itself is archived under docs/articles/v1_3_edition.
LEGACY = {
    "02-scaling-the-data-plane.html": ("Scaling Governed Analytics to Ten Million Records", "02_scaling_the_data_plane.md"),
    "03-high-concurrency-llm-analytics.html": ("Scaling an LLM Analytics System: From Serving Throughput to Correct Dataset Delivery", "03_high_concurrency_llm_analytics.md"),
    "04-versioned-intent-contracts.html": ("When Verified SQL Is Still Wrong: Engineering Versioned Intent Contracts", "04_versioned_intent_contracts.md"),
}
ACCENT = ["#257de0", "#00a37f", "#d27b00", "#c8312b", "#7b5ea7"]
MD = MarkdownIt("commonmark", {"html": True, "typographer": False}).enable("table").enable("strikethrough")


def minutes(text):
    """The same reading time as the articles' bylines: words before the references, 250 a minute."""
    body = text.split("\n## References")[0]
    body = re.sub(r"<[^>]+>", "", body)
    body = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body)
    body = re.sub(r"\]\([^)]*\)", "]", body)
    return round(len(re.findall(r"[A-Za-z0-9][\w'.,%-]*", body)) / 250)


def updated(path):
    try:
        return subprocess.run(["git", "log", "-1", "--format=%cd", "--date=format:%B %-d, %Y", "--", str(path)], cwd=ROOT,
                              capture_output=True, text=True, check=True).stdout.strip()
    except Exception:
        return ""


def slug(text, seen):
    """GitHub's heading anchors, so the articles' own #links keep working."""
    s = re.sub(r"<[^>]+>", "", text)
    s = html.unescape(s).strip().lower()
    s = re.sub(r"[^\w\- ]", "", s).replace(" ", "-")
    n = seen.get(s, 0)
    seen[s] = n + 1
    return s if n == 0 else f"{s}-{n}"


def split_header(text):
    """Kicker, title, standfirst and byline are drawn by the template; the body starts after the byline."""
    lines = text.splitlines()
    i = next(k for k, ln in enumerate(lines) if ln.startswith("# "))
    title = lines[i][2:].strip()
    j = next(k for k in range(i + 1, len(lines)) if lines[k].strip())
    stand = lines[j].strip().strip("*")
    k = next(k for k in range(j + 1, len(lines)) if lines[k].startswith("<sub>") and "min read" in lines[k])   # the byline
    body = "\n".join(lines[k + 1:])
    body = body[:body.rfind("\n---\n")]                                  # the closing series cards; the template draws its own
    return title, stand, body


def localise(body_html, copied):
    def fix(m):
        attr, url = m.group(1), m.group(2)
        if url.startswith(SITE):   # an article page on this site: keep it relative
            page, _, frag = url[len(SITE):].partition("#")
            if page in PAGE.values():
                return f'{attr}="{page}{"#" + frag if frag else ""}"'
        if url.startswith(("http://", "https://", "mailto:", "#", "data:")):
            return m.group(0)
        path, _, frag = url.partition("#")
        target = (ART / path).resolve()
        if target.name in PAGE and target.parent == ART:
            new = PAGE[target.name]
        elif target.suffix.lower() in (".png", ".svg", ".jpg", ".jpeg", ".gif"):
            rel = target.relative_to(ROOT)
            copied.add(rel)
            new = "assets/" + str(rel)
        else:
            rel = target.relative_to(ROOT)
            new = f"{REPO}/{'tree' if target.is_dir() else 'blob'}/main/{rel}"
        return f'{attr}="{new}{"#" + frag if frag else ""}"'
    return re.sub(r'(href|src)="([^"]+)"', fix, body_html)


def render(body):
    body = re.sub(r"<table><tr><td>\n\n\*\*In short\*\*\n\n", '<aside class="summary">\n<p class="label">In short</p>\n\n', body)
    body = body.replace("\n</td></tr></table>\n", "\n</aside>\n", 1)
    h = MD.render(body)
    labels = {"NOTE": "Note", "IMPORTANT": "Important", "TIP": "Tip", "WARNING": "Warning", "CAUTION": "Caution"}
    h = re.sub(r"<blockquote>\s*<p>\[!(NOTE|IMPORTANT|TIP|WARNING|CAUTION)\]\s*(.*?)</blockquote>",
               lambda m: f'<aside class="callout {m.group(1).lower()}"><p class="label">{labels[m.group(1)]}</p>\n<p>{m.group(2)}</aside>', h, flags=re.S)
    seen = {}
    h = re.sub(r"<h([23])>(.*?)</h\1>", lambda m: f'<h{m.group(1)} id="{slug(m.group(2), seen)}">{m.group(2)}</h{m.group(1)}>', h)
    h = h.replace('<p align="center">', '<p class="figure">')
    h = re.sub(r'<p>(<img [^<>]+/?>)</p>', r'<p class="figure">\1</p>', h)
    h = re.sub(r"<p><strong>Figure (\d+)\.", r'<p class="caption"><strong>Figure \1.', h)
    h = h.replace("<table>", '<div class="table"><table>').replace("</table>", "</table></div>")
    return h


def page(title, description, image, body, canonical, head_extra=""):
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(description)}">
<meta property="og:title" content="{html.escape(title)}">
<meta property="og:description" content="{html.escape(description)}">
<meta property="og:type" content="article">
<meta property="og:image" content="{SITE}{image}">
<link rel="canonical" href="{SITE}{canonical}">
{head_extra}<meta name="twitter:card" content="summary_large_image">
<link rel="icon" type="image/png" href="favicon.png">
<link rel="stylesheet" href="style.css">
</head>
<body>
<header class="site"><div class="bar"><a class="brand" href="index.html">QueryAlchemist <span>Engineering</span></a>
<nav><a href="index.html">Articles</a><a href="{REPO}/releases/tag/v2.0.1">Release</a><a href="{REPO}">GitHub</a></nav></div></header>
{body}
<footer class="site"><div class="bar"><p>QueryAlchemist is a research prototype evaluated on synthetic data. Historical study results are traced through the
<a href="{REPO}/blob/main/docs/evidence/FINAL_CLAIMS.md">evidence matrix</a>; maintenance-release results are reported separately in the <a href="{REPO}/blob/main/docs/release/RELEASE_NOTES_v2.0.1.md">v2.0.1 release notes</a>. Apache-2.0. Source: <a href="{REPO}/tree/main/docs/articles">docs/articles</a>.</p></div></footer>
</body>
</html>
"""


def card(i, f, meta, cls="card"):
    t, stand, mins = meta[f]
    return (f'<a class="{cls}" href="{PAGE[f]}" style="border-color:{ACCENT[i]}">'
            f'<span class="kicker" style="color:{ACCENT[i]}">Part {i + 1} of {len(ARTICLES)} · {mins} min read</span><span class="title">{html.escape(t)}</span>'
            f'<span class="stand">{html.escape(stand)}</span></a>')


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    shutil.copy(Path(__file__).with_name("style.css"), OUT / "style.css")
    shutil.copy(Path(__file__).with_name("favicon.png"), OUT / "favicon.png")
    copied = {Path("docs/articles/figures/covers") / f"article{i}_{k}.png" for i in range(1, len(ARTICLES) + 1) for k in ("card_1200x627", "cover_1000x420")}
    meta = {}
    for f in ARTICLES:
        text = (ART / f).read_text()
        title, stand, _ = split_header(text)
        mins = minutes(text)
        byline = re.search(r"<sub>About (\d+) min read", text)
        if byline is None or int(byline.group(1)) != mins:
            raise SystemExit(f"{f}: update the Markdown byline to About {mins} min read")
        meta[f] = (title, stand, mins)
    for i, f in enumerate(ARTICLES):
        text = (ART / f).read_text()
        title, stand, body = split_header(text)
        main_html = localise(render(body), copied)
        prev_ = card(i - 1, ARTICLES[i - 1], meta, "card prev") if i > 0 else "<span></span>"
        next_ = card(i + 1, ARTICLES[i + 1], meta, "card next") if i < len(ARTICLES) - 1 else "<span></span>"
        when = updated(ART / f)
        art = f"""<main class="article">
<p class="kicker" style="color:{ACCENT[i]}">QueryAlchemist engineering series · Part {i + 1} of {len(ARTICLES)}</p>
<h1>{html.escape(title)}</h1>
<p class="standfirst">{html.escape(stand)}</p>
<div class="byline"><span class="avatar" style="background:{ACCENT[i]}">Q</span><div><a href="{AUTHOR[1]}">{AUTHOR[0]}</a><br>
<span>{meta[f][2]} min read{(" · Updated " + when) if when else ""}</span></div></div>
<article>
{main_html}
</article>
<section class="series"><h2>More in this series</h2><div class="pair">{prev_}{next_}</div></section>
</main>"""
        (OUT / PAGE[f]).write_text(page(title, stand, f"assets/docs/articles/figures/covers/article{i + 1}_card_1200x627.png", art, PAGE[f]))
    intro = ("Five articles on an experience-augmented, knowledge-grounded AI data consultant for consumer-credit modelling: the end-to-end design, "
             "knowledge discovery at catalogue scale, institutional experience and trusted reuse, governed analytical execution, and an evaluation of which layers earned their cost.")
    grid = "".join(card(i, f, meta) for i, f in enumerate(ARTICLES))
    index = f"""<main class="index">
<p class="kicker">QueryAlchemist engineering series</p>
<h1>Engineering an experience-augmented AI data consultant</h1>
<p class="standfirst">{intro}</p>
<p class="series-context">The studies describe v2.0.0 and earlier candidates. Release updates identify the v2.0.1 changes and development qualification separately.</p>
<p class="series-links"><a href="{REPO}/releases/tag/v2.0.1">v2.0.1 release</a> · <a href="{REPO}/blob/main/docs/demo/DEMONSTRATION_GUIDE.md">Try the prototype</a> · <a href="{REPO}/blob/main/docs/evaluation/EVALUATION_OVERVIEW.md">Evaluation overview</a></p>
<div class="grid">{grid}</div>
</main>"""
    (OUT / "index.html").write_text(page("QueryAlchemist Engineering", intro, "assets/docs/articles/figures/covers/article1_card_1200x627.png", index, "index.html"))
    for name, (old_title, md) in LEGACY.items():
        notice = f"""<main class="index">
<p class="kicker">This address has moved</p>
<h1>{html.escape(old_title)}</h1>
<p class="standfirst">This article belonged to the version 1.3 series. Version 2.0.0 replaced that series with the articles below, so this page no longer carries the text.</p>
<p>The original article is kept in the repository: <a href="{REPO}/blob/main/docs/articles/v1_3_edition/{md}">read the archived version 1.3 text on GitHub</a>. Its numbers describe version 1.3, not 2.0.0.
You will be taken to the <a href="index.html">series index</a> in a few seconds.</p>
<div class="grid">{grid}</div>
</main>"""
        (OUT / name).write_text(page(old_title, "This article belonged to the version 1.3 series and has been replaced by the 2.0.0 series.",
                                     "assets/docs/articles/figures/covers/article1_card_1200x627.png", notice, "index.html",
                                     head_extra='<meta http-equiv="refresh" content="12; url=index.html">\n'))
    for rel in sorted(copied):
        dst = OUT / "assets" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, dst)
    (OUT / ".nojekyll").write_text("")
    check()
    print(f"wrote {OUT.relative_to(ROOT)}: index.html, {len(ARTICLES)} articles, {len(LEGACY)} notice pages, {len(copied)} images")


def check():
    """Every local link and image of the built pages resolves, and every #anchor exists on its page."""
    pages = {p.name: p.read_text() for p in OUT.glob("*.html")}
    ids = {n: set(re.findall(r'id="([^"]+)"', t)) for n, t in pages.items()}
    bad = []
    for n, t in pages.items():
        for url in re.findall(r'(?:href|src)="([^"]+)"', t):
            if url.startswith(("http://", "https://", "mailto:")):
                continue
            path, _, frag = url.partition("#")
            if path and not (OUT / path).exists():
                bad.append(f"{n}: {url}")
            elif frag and frag not in ids.get(path or n, set()):
                bad.append(f"{n}: {url}")
    if bad:
        raise SystemExit("broken links:\n" + "\n".join(bad))


if __name__ == "__main__":
    main()
