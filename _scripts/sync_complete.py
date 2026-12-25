#!/usr/bin/env python3
"""
Complete Website Sync from Notion
- Generates HTML for writing posts
- Auto-updates homepage Writing section
- Handles external links with UTM tracking

Run from the repository root (set NOTION_TOKEN in the environment first):
    python3 _scripts/sync_complete.py

This file lives in _scripts/ so the GitHub Pages Jekyll build does not
publish it. Generated HTML is still written to the site root.
"""

import os
import requests
import markdown2
import re
import json
from datetime import datetime, timezone
from html import escape, unescape
from pathlib import Path
from urllib.parse import urljoin, urlsplit
import xml.etree.ElementTree as ET

# Site files live in the repo root, one level above this script.
SITE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Configuration
NOTION_TOKEN = os.environ.get('NOTION_TOKEN', '')
DATABASE_ID = '31fe8f3225f780e6a580d7405b9c152d'
NOTION_VERSION = '2022-06-28'

HEADERS = {
    'Authorization': f'Bearer {NOTION_TOKEN}',
    'Content-Type': 'application/json',
    'Notion-Version': NOTION_VERSION
}


def fetch_notion_list(url, method="GET", options=None):
    """Fetch an entire paginated Notion list or raise before publishing."""
    results = []
    cursor = None
    seen = set()
    while True:
        payload = dict(options or {})
        payload["page_size"] = 100
        if cursor:
            payload["start_cursor"] = cursor
        if method == "POST":
            response = requests.post(url, headers=HEADERS, json=payload, timeout=30)
        else:
            response = requests.get(url, headers=HEADERS, params=payload, timeout=30)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data.get("results"), list) or not isinstance(data.get("has_more"), bool):
            raise ValueError("Notion returned an incomplete list response")
        results.extend(data["results"])
        if not data["has_more"]:
            return results
        cursor = data.get("next_cursor")
        if not cursor or cursor in seen:
            raise ValueError("Notion pagination cursor was missing or repeated")
        seen.add(cursor)

def property_text(entries):
    return "".join(entry.get("plain_text", "") for entry in entries)

def fetch_published_items():
    """Fetch all published items from Notion"""
    url = f'https://api.notion.com/v1/databases/{DATABASE_ID}/query'
    
    data = {
        "filter": {
            "property": "Status",
            "select": {
                "equals": "Published"
            }
        }
    }
    
    results = fetch_notion_list(url, method="POST", options=data)
    items = []
    for page in results:
        props = page['properties']
        
        # Extract properties with safe defaults
        title_array = props.get('Title', {}).get('title', [])
        title = property_text(title_array)
        
        desc_array = props.get('Description', {}).get('rich_text', [])
        description = property_text(desc_array)
        
        slug_array = props.get('Slug', {}).get('rich_text', [])
        slug = property_text(slug_array)
        
        category = props.get('Category', {}).get('select', {}).get('name', 'Tactical')
        item_type = props.get('Type', {}).get('select', {}).get('name', 'Post')
        url = props.get('URL', {}).get('url', '')
        
        if not title.strip():
            raise ValueError("Published Notion item is missing a title")
        items.append({
            'id': page['id'],
            'title': title,
            'description': description,
            'slug': slug,
            'category': category,
            'type': item_type,
            'url': url
        })
    
    return items

def fetch_page_content(page_id):
    """Fetch the content blocks from a Notion page"""
    url = f'https://api.notion.com/v1/blocks/{page_id}/children'
    
    blocks = fetch_notion_list(url)
    if not blocks:
        raise ValueError(f"Notion page {page_id} has no content; refusing to publish")
    supported = {"heading_1", "heading_2", "heading_3", "paragraph",
                 "bulleted_list_item", "numbered_list_item", "quote", "divider"}
    for block in blocks:
        if block.get("type") not in supported or block.get("has_children"):
            raise ValueError(
                f"Notion page {page_id} contains an unsupported or nested block "
                f"({block.get('type')}); refusing to publish incomplete content"
            )
    content_parts = []
    prev_was_list = False
    
    for block in blocks:
        block_type = block['type']
        
        if block_type == 'heading_1':
            if prev_was_list:
                content_parts.append('\n')  # Extra space after lists
            text = ''.join([t['plain_text'] for t in block['heading_1']['rich_text']])
            content_parts.append(f"\n# {text}\n\n")
            prev_was_list = False
        
        elif block_type == 'heading_2':
            if prev_was_list:
                content_parts.append('\n')
            text = ''.join([t['plain_text'] for t in block['heading_2']['rich_text']])
            content_parts.append(f"\n## {text}\n\n")
            prev_was_list = False
        
        elif block_type == 'heading_3':
            if prev_was_list:
                content_parts.append('\n')
            text = ''.join([t['plain_text'] for t in block['heading_3']['rich_text']])
            content_parts.append(f"\n### {text}\n\n")
            prev_was_list = False
        
        elif block_type == 'paragraph':
            if prev_was_list:
                content_parts.append('\n')  # Extra space after lists
            rich_text = block['paragraph']['rich_text']
            text = ''
            for t in rich_text:
                content = t['plain_text']
                annotations = t.get('annotations', {})
                
                # Apply formatting
                if annotations.get('bold'):
                    content = f"**{content}**"
                if annotations.get('italic'):
                    content = f"*{content}*"
                if annotations.get('code'):
                    content = f"`{content}`"
                if t.get('href'):
                    content = f"[{content}]({t['href']})"
                    
                text += content
            if text.strip():
                content_parts.append(f"{text}\n\n")
            prev_was_list = False
        
        elif block_type == 'bulleted_list_item':
            rich_text = block['bulleted_list_item']['rich_text']
            text = ''
            for t in rich_text:
                content = t['plain_text']
                annotations = t.get('annotations', {})
                
                if annotations.get('bold'):
                    content = f"**{content}**"
                if annotations.get('italic'):
                    content = f"*{content}*"
                if t.get('href'):
                    content = f"[{content}]({t['href']})"
                    
                text += content
            content_parts.append(f"* {text}\n")
            prev_was_list = True
        
        elif block_type == 'numbered_list_item':
            rich_text = block['numbered_list_item']['rich_text']
            text = ''
            for t in rich_text:
                content = t['plain_text']
                annotations = t.get('annotations', {})
                
                if annotations.get('bold'):
                    content = f"**{content}**"
                if annotations.get('italic'):
                    content = f"*{content}*"
                if t.get('href'):
                    content = f"[{content}]({t['href']})"
                    
                text += content
            content_parts.append(f"1. {text}\n")
            prev_was_list = True
        
        elif block_type == 'quote':
            if prev_was_list:
                content_parts.append('\n')
            text = ''.join([t['plain_text'] for t in block['quote']['rich_text']])
            content_parts.append(f"\n> {text}\n\n")
            prev_was_list = False
        
        elif block_type == 'divider':
            if prev_was_list:
                content_parts.append('\n')
            content_parts.append('\n---\n\n')
            prev_was_list = False
    
    content = ''.join(content_parts)
    if not content.strip():
        raise ValueError(f"Notion page {page_id} has no renderable content")
    return content

# Search and social metadata for existing posts, independent of visible Notion copy.
SEO_METADATA = {
    "cadence": ("Setting an Operational Cadence for Startups | Katie Harper", "How to build a startup operating rhythm that aligns goals, sprints, teams, and company milestones for better coordination and predictability."),
    "guide": ("Why You Should Write a User Guide at Work | Katie Harper", "How a personal user guide helps colleagues understand your working style, preferences, and expectations, with a practical template."),
    "eoy": ("The End-of-Year Checklist for Businesses | Katie Harper", "A checklist for founders and managers to review company goals, culture, finances, team performance, and how they spend their time."),
    "appreciation": ("Employee Appreciation Done Well | Katie Harper", "Five ways to show thoughtful employee recognition, adapted from love languages, with examples for remote startup teams."),
    "culture": ("Creating Company Culture in a Startup | Katie Harper", "How early-stage founders can define company values, build them into everyday practices, and reinforce them through hiring and team rituals."),
    "delegation": ("Avoiding Delegation Downfalls | Katie Harper", "Common delegation mistakes: waiting too long, handing off the wrong work, and dictating the process instead of the outcome."),
    "offers": ("Evaluating Startup Job Offers | Katie Harper", "A framework for evaluating startup job offers, from the market and founding team to salary, equity, title, timing, and risk."),
    "rebranding": ("Rebranding Oneself | Katie Harper", "Katie Harper revisits a list of personal traits from 2017 and reflects on what stays constant as her work and life change."),
    "dinner-parties": ("Life Needs More Dinner Parties | Katie Harper", "A practical approach to hosting dinner parties: choosing core guests, mixing personalities, keeping menus simple, and making gatherings memorable."),
    "packing-list": ("Permanent Packing List | Katie Harper", "A practical standing travel packing list, kept in a phone note since 2017, to check before leaving."),
    "tried-too-hard": ("Times I Tried Too Hard | Katie Harper", "Personal stories about ambition, trying too hard to prove yourself, and the uncomfortable lessons that come with it."),
    "adam-lawrence": ("Adam Lawrence: The Playbook Guy | Katie Harper", "An interview with Boom & Bucket founder Adam Lawrence about building playbooks, making operations repeatable, and scaling processes."),
    "uber-employee-99": ("Scott Gorlick: Uber Employee #99 | Katie Harper", "An interview with Scott Gorlick about joining Uber as employee #99 and scaling city operations."),
    "louisiana-unicorn": ("Patrick Comer: Louisiana's First Unicorn | Katie Harper", "An interview with Patrick Comer on building Lucid in New Orleans and reaching Louisiana's first unicorn exit."),
}

# Contextual links wrap the existing words without changing article text.
INTERNAL_LINKS = {
    "guide": [("my interview", "/adam-lawrence.html")],
    "eoy": [("employees personified our values", "/appreciation.html"), ("add or subtract values", "/culture.html")],
    "rebranding": [("Throws thoughtful parties", "/dinner-parties.html")],
}

def add_internal_links(html_content, slug):
    """Link exact phrases only in text outside existing anchors."""
    for phrase, url in INTERNAL_LINKS.get(slug, []):
        parts = re.split(r'(<[^>]+>)', html_content)
        anchor_depth = 0
        candidates = []
        for i, part in enumerate(parts):
            if re.match(r'<a\b', part, re.I):
                anchor_depth += 1
            elif re.match(r'</a\s*>', part, re.I):
                anchor_depth -= 1
            elif not part.startswith('<') and anchor_depth == 0 and phrase in part:
                candidates.extend([i] * part.count(phrase))
        if len(candidates) == 1:
            i = candidates[0]
            parts[i] = parts[i].replace(phrase, f'<a href="{url}">{phrase}</a>', 1)
            html_content = ''.join(parts)
    return html_content


def article_json_ld(item, html_content, description, canonical_url):
    """Describe the visible article and its author, without inventing dates."""
    homepage = "https://thekatieharper.com/"
    heading = re.search(r'<h1\b[^>]*>(.*?)</h1>', html_content, re.I | re.S)
    headline = unescape(re.sub(r'<[^>]+>', '', heading.group(1))).strip() if heading else item['title']
    data = {
        "@context": "https://schema.org",
        "@type": "BlogPosting",
        "@id": canonical_url + "#article",
        "url": canonical_url,
        "headline": headline,
        "description": description,
        "author": {
            "@type": "Person",
            "@id": homepage + "#katie-harper",
            "name": "Katie Harper",
            "url": homepage,
        },
        "mainEntityOfPage": {"@type": "WebPage", "@id": canonical_url},
        "isPartOf": {"@id": homepage + "#website"},
        "inLanguage": "en",
    }
    sections = {"Tactical": "Tactical startup advice", "Personal": "Other life thoughts"}
    if item.get('category') in sections:
        data["articleSection"] = sections[item['category']]
    # Escape '<' so arbitrary article headings cannot close the script element.
    return json.dumps(data, ensure_ascii=False, indent=2).replace("<", "\\u003c")


def refresh_sitemap(generated_paths, changed_paths):
    """Keep existing URLs and add only successfully generated canonical posts."""
    namespace = "http://www.sitemaps.org/schemas/sitemap/0.9"
    tag = lambda name: f"{{{namespace}}}{name}"
    ET.register_namespace("", namespace)
    sitemap_path = Path(SITE_ROOT) / "sitemap.xml"
    # If a sitemap already exists, do not overwrite it when parsing fails.
    if sitemap_path.exists():
        tree = ET.parse(sitemap_path)
        root = tree.getroot()
        if root.tag != tag("urlset"):
            raise ValueError("Expected an XML sitemap urlset")
    else:
        root = ET.Element(tag("urlset"))
        tree = ET.ElementTree(root)

    existing = {element.findtext(tag("loc")): element for element in root.findall(tag("url"))}
    today = datetime.now(timezone.utc).date().isoformat()
    updated = False
    for filename in ["index.html", *generated_paths]:
        if filename != "index.html" and not re.fullmatch(r'[A-Za-z0-9_-]+\.html', filename):
            continue
        page = Path(SITE_ROOT) / filename
        url = "https://thekatieharper.com/" + ("" if filename == "index.html" else filename)
        if not page.is_file():
            continue
        source = page.read_text(encoding="utf-8")
        canonical = re.search(r'<link\s+rel="canonical"\s+href="([^"]+)"', source)
        if not canonical or unescape(canonical.group(1)) != url:
            continue
        # Redirect and noindex pages must not be introduced into the sitemap.
        if re.search(r'<meta\s+name="robots"\s+content="[^"]*\bnoindex\b', source, re.I):
            continue
        entry = existing.get(url)
        if entry is None:
            entry = ET.SubElement(root, tag("url"))
            ET.SubElement(entry, tag("loc")).text = url
            existing[url] = entry
            updated = True
            is_new = True
        else:
            is_new = False
        if is_new or filename in changed_paths:
            lastmod = entry.find(tag("lastmod"))
            if lastmod is None:
                lastmod = ET.SubElement(entry, tag("lastmod"))
            if lastmod.text != today:
                lastmod.text = today
                updated = True
    if updated:
        ET.indent(tree, space="  ")
        tree.write(sitemap_path, encoding="UTF-8", xml_declaration=True)
    return updated


def generate_post_html(item, markdown_content):
    """Generate HTML file for a blog post"""
    
    # Convert markdown to HTML
    html_content = markdown2.markdown(markdown_content, extras=['fenced-code-blocks', 'tables'])
    
    html_content = add_internal_links(html_content, item['slug'])
    seo_title, seo_description = SEO_METADATA.get(
        item['slug'], (f"{item['title']} | Katie Harper", item['description'])
    )
    article_url = f"https://thekatieharper.com/{item['slug']}.html"
    structured_data = article_json_ld(item, html_content, seo_description, article_url)
    seo_title = escape(seo_title, quote=True)
    seo_description = escape(seo_description, quote=True)
    canonical_url = escape(article_url, quote=True)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{seo_title}</title>
    <meta name="description" content="{seo_description}">
    <meta name="author" content="Katie Harper">
    
    <!-- Open Graph / Social Media -->
    <meta property="og:type" content="article">
    <meta property="og:url" content="{canonical_url}">
    <meta property="og:title" content="{seo_title}">
    <meta property="og:description" content="{seo_description}">
    <meta property="og:image" content="https://thekatieharper.com/social-share.jpg">
    
    <!-- Twitter -->
    <meta name="twitter:card" content="summary_large_image">
    <meta name="twitter:site" content="@thekatieharper">
    <meta name="twitter:creator" content="@thekatieharper">
    <meta name="twitter:title" content="{seo_title}">
    <meta name="twitter:description" content="{seo_description}">
    <meta name="twitter:image" content="https://thekatieharper.com/social-share.jpg">
    
    <link rel="canonical" href="{canonical_url}">
    <link rel="icon" type="image/png" sizes="48x48" href="favicon.png">
    <link rel="apple-touch-icon" href="apple-touch-icon.png">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Lora:ital,wght@0,400;0,600;1,400&amp;family=JetBrains+Mono:wght@500;700&amp;display=swap">
    <link rel="stylesheet" href="style.css">
<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-W72WT4MGZW"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());

  gtag('config', 'G-W72WT4MGZW');
</script>
    <script type="application/ld+json">
    {structured_data}
    </script>
</head>
<body>
    <main class="container">
        <p><a href="/">← Home</a></p>
        
        {html_content}
    </main>
</body>
</html>
"""
    return html

def add_utm_to_url(url):
    """Add UTM tracking to external URLs"""
    separator = '&' if '?' in url else '?'
    return f"{url}{separator}ref=katieharper"


def validate_published_items(items):
    """Block duplicate, reserved or noncanonical post destinations."""
    seen = set()
    for item in items:
        category = item.get("category")
        if category not in {"Tactical", "Personal", "Recommendations"}:
            raise ValueError(f"Unknown writing category: {category}")
        if not item.get("title", "").strip():
            raise ValueError("Published writing item is missing a title")
        if item.get("type") == "Post":
            slug = item.get("slug", "")
            if (not re.fullmatch(r'[A-Za-z0-9_-]+', slug) or
                    slug.casefold() in {"index", "404"} or slug.casefold() in seen):
                raise ValueError(f"Invalid, reserved or duplicate article slug: {slug}")
            if category == "Recommendations":
                raise ValueError(f"Article {slug} must use a writing category")
            seen.add(slug.casefold())
            target = Path(SITE_ROOT) / f"{slug}.html"
            if target.is_file():
                canonical = re.search(
                    r'<link\s+rel="canonical"\s+href="([^"]+)"',
                    target.read_text(encoding="utf-8")
                )
                if not canonical or unescape(canonical.group(1)) != f"https://thekatieharper.com/{slug}.html":
                    raise ValueError(f"Refusing to overwrite noncanonical page: {target.name}")
        else:
            url = urlsplit(item.get("url") or "")
            if url.scheme not in {"https", "http"} or not url.netloc:
                raise ValueError(f"Missing or invalid external URL for {item['title']}")


def generate_writing_section(items):
    """Retain the current homepage's headings and responsive link lists."""
    sections = (("Tactical", "Tactical startup advice"),
                ("Personal", "Other life thoughts"),
                ("Recommendations", "Recommendations"))
    output = ['        <h2>Writing</h2>', '']
    for category, heading in sections:
        group = [item for item in items if item["category"] == category]
        if not group:
            continue
        output.extend([f'        <h3>{heading}</h3>', '        <ul class="cols">'])
        for item in group:
            url = (f'{item["slug"]}.html' if item["type"] == "Post"
                   else add_utm_to_url(item["url"]))
            output.append(f'            <li><a href="{escape(url, quote=True)}">{escape(item["title"])}</a></li>')
        output.extend(['        </ul>', ''])
    return '\n'.join(output) + '\n'


def local_essay_links(section):
    """Return root-level local writing targets, ignoring external recommendations."""
    homepage = "https://thekatieharper.com/"
    links = set()
    for href in re.findall(r'<a\b[^>]*\bhref="([^"]+)"', section, re.I):
        url = urlsplit(urljoin(homepage, unescape(href)))
        if url.scheme == "https" and url.netloc == "thekatieharper.com" and re.fullmatch(r'/[A-Za-z0-9_-]+\.html', url.path):
            links.add(url.path)
    return links


def prepare_homepage(writing_html):
    """Replace only the marked Writing section; preserve all existing essay links."""
    content = (Path(SITE_ROOT) / "index.html").read_text(encoding="utf-8")
    start_marker, stop_marker = "<!-- writing:start -->", "<!-- writing:end -->"
    if content.count(start_marker) != 1 or content.count(stop_marker) != 1:
        raise ValueError("Missing or ambiguous writing section markers; refusing to overwrite homepage")
    before, remainder = content.split(start_marker, 1)
    if stop_marker not in remainder:
        raise ValueError("Writing section markers are out of order")
    previous, after = remainder.split(stop_marker, 1)
    missing = local_essay_links(previous) - local_essay_links(writing_html)
    if missing:
        raise ValueError(f"Notion sync would remove existing essay links: {', '.join(sorted(missing))}")
    return before + start_marker + '\n' + writing_html + '        <hr>\n' + stop_marker + after


def prepare_post(item):
    """Render and validate content before any site file is written."""
    content = fetch_page_content(item["id"])
    html = generate_post_html(item, content)
    body = html.split('<body>', 1)[1].split('</body>', 1)[0]
    # A title or Home link alone is not a publishable article.
    body = re.sub(r'<p><a href="/">← Home</a></p>', '', body, count=1)
    body = re.sub(r'<h1\b[^>]*>.*?</h1>', '', body, flags=re.I | re.S)
    if not unescape(re.sub(r'<[^>]+>', '', body)).strip():
        raise ValueError(f"Article {item['slug']} has no substantial body; refusing to publish")
    return html



def main():
    """Validate all fetched content and destinations before writing site files."""
    print("🔄 Syncing from Notion...\n")
    items = fetch_published_items()
    if not items:
        raise ValueError("Notion returned no published items; refusing to modify the site")

    validate_published_items(items)
    posts = [item for item in items if item["type"] == "Post"]
    staged = {}
    for item in posts:
        print(f"   Preparing: {item['title']}")
        staged[f"{item['slug']}.html"] = prepare_post(item)

    generated_paths = list(staged)
    staged["index.html"] = prepare_homepage(generate_writing_section(items))

    # Preflight the existing sitemap before any publication files are changed.
    sitemap = Path(SITE_ROOT) / "sitemap.xml"
    if sitemap.exists():
        root = ET.parse(sitemap).getroot()
        if root.tag != "{http://www.sitemaps.org/schemas/sitemap/0.9}urlset":
            raise ValueError("Expected an XML sitemap urlset")

    changed_paths = set()
    for filename, html in staged.items():
        page = Path(SITE_ROOT) / filename
        if not page.is_file() or page.read_text(encoding="utf-8") != html:
            page.write_text(html, encoding="utf-8")
            changed_paths.add(filename)
            print(f"   ✓ Updated {filename}")
    if refresh_sitemap(generated_paths, changed_paths):
        print("   ✓ Updated sitemap.xml")
    print("\n✅ Sync complete!")
    print("\nNext steps (from the repository root):")
    print("  git diff --stat")
    print("  git diff")
    print("  git add *.html sitemap.xml")
    print('  git commit -m "Update writing from Notion"')
    print("  git push")

if __name__ == '__main__':
    main()
