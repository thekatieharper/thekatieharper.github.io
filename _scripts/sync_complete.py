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
    
    response = requests.post(url, headers=HEADERS, json=data)
    
    if response.status_code != 200:
        print(f"Error fetching items: {response.text}")
        return []
    
    results = response.json()
    
    items = []
    for page in results['results']:
        props = page['properties']
        
        # Extract properties with safe defaults
        title_array = props.get('Title', {}).get('title', [])
        title = title_array[0].get('plain_text', '') if title_array else ''
        
        desc_array = props.get('Description', {}).get('rich_text', [])
        description = desc_array[0].get('plain_text', '') if desc_array else ''
        
        slug_array = props.get('Slug', {}).get('rich_text', [])
        slug = slug_array[0].get('plain_text', '') if slug_array else ''
        
        category = props.get('Category', {}).get('select', {}).get('name', 'Tactical')
        item_type = props.get('Type', {}).get('select', {}).get('name', 'Post')
        url = props.get('URL', {}).get('url', '')
        
        if title:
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
    
    response = requests.get(url, headers=HEADERS)
    
    if response.status_code != 200:
        print(f"Error fetching content: {response.text}")
        return ""
    
    blocks = response.json()
    content_parts = []
    prev_was_list = False
    
    for block in blocks['results']:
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
    
    return ''.join(content_parts)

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
    <link rel="icon" type="image/png" href="favicon.png">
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
    <div class="container">
        <p><a href="/">← Home</a></p>
        
        {html_content}
    </div>
</body>
</html>
"""
    return html

def add_utm_to_url(url):
    """Add UTM tracking to external URLs"""
    separator = '&' if '?' in url else '?'
    return f"{url}{separator}ref=katieharper"

def generate_writing_section(items):
    """Generate the Writing section HTML for homepage"""
    
    # Group items by category
    tactical = [item for item in items if item['category'] == 'Tactical']
    personal = [item for item in items if item['category'] == 'Personal']
    recs = [item for item in items if item['category'] == 'Recommendations']
    
    html = '<h2>Writing</h2>\n\n'
    
    # Tactical startup advice
    if tactical:
        html += '<p>Tactical startup advice:</p>\n\n<p>'
        links = []
        for item in tactical:
            if item['type'] == 'Post':
                links.append(f'<a href="{item["slug"]}.html">{item["title"]}</a>')
            else:
                tracked_url = add_utm_to_url(item['url'])
                links.append(f'<a href="{tracked_url}">{item["title"]}</a>')
        html += ' · '.join(links)
        html += '</p>\n\n'
    
    # Other life thoughts
    if personal:
        html += '<p>Other life thoughts:</p>\n\n<p>'
        links = []
        for item in personal:
            if item['type'] == 'Post':
                links.append(f'<a href="{item["slug"]}.html">{item["title"]}</a>')
            else:
                tracked_url = add_utm_to_url(item['url'])
                links.append(f'<a href="{tracked_url}">{item["title"]}</a>')
        html += ' · '.join(links)
        html += '</p>\n\n'
    
    # Recommendations
    if recs:
        html += '<p>Recommendations:</p>\n\n<p>'
        links = []
        for item in recs:
            tracked_url = add_utm_to_url(item['url'])
            links.append(f'<a href="{tracked_url}">{item["title"]}</a>')
        html += ' · '.join(links)
        html += '</p>\n\n'
    
    return html

def update_homepage(writing_html):
    """Update index.html with new Writing section"""
    
    index_path = os.path.join(SITE_ROOT, 'index.html')
    try:
        with open(index_path, 'r', encoding='utf-8') as f:
            content = f.read()
    except FileNotFoundError:
        print(f"⚠️  index.html not found in {SITE_ROOT}")
        return False
    
    # Replace everything between <h2>Writing</h2> and the next <hr>
    # The writing_html already includes <h2>Writing</h2> so we replace it entirely
    pattern = r'<h2>Writing</h2>.*?<hr>'
    replacement = f'{writing_html}<hr>'
    
    new_content = re.sub(pattern, replacement, content, flags=re.DOTALL)
    
    if new_content == content:
        print("⚠️  Could not find Writing section in index.html")
        return False
    
    with open(index_path, 'w', encoding='utf-8') as f:
        f.write(new_content)
    
    return True

def main():
    """Main sync function"""
    print("🔄 Syncing from Notion...\n")
    
    # Fetch all published items
    print("📥 Fetching published items...")
    items = fetch_published_items()
    
    if not items:
        print("⚠️  No published items found")
        return
    
    print(f"   Found {len(items)} items\n")
    
    # Generate HTML for posts (not links)
    posts = [item for item in items if item['type'] == 'Post']
    print(f"📝 Generating {len(posts)} post pages...")
    
    changed_paths = set()
    generated_paths = []
    for item in posts:
        print(f"   Processing: {item['title']}")
        
        # Fetch page content
        content = fetch_page_content(item['id'])
        
        # Generate HTML
        html = generate_post_html(item, content)
        
        # Write to the site root, not next to this script
        filename = os.path.join(SITE_ROOT, f"{item['slug']}.html")
        page = Path(filename)
        if not page.is_file() or page.read_text(encoding="utf-8") != html:
            page.write_text(html, encoding="utf-8")
            changed_paths.add(page.name)
        generated_paths.append(page.name)

        print(f"     ✓ Generated {os.path.basename(filename)}")
    
    # Update homepage Writing section
    print(f"\n🏠 Updating homepage Writing section...")
    writing_html = generate_writing_section(items)
    
    if update_homepage(writing_html):
        changed_paths.add("index.html")
        print("   ✓ Updated index.html")
    else:
        print("   ✗ Failed to update index.html")
    
    if refresh_sitemap(generated_paths, changed_paths):
        print("   ✓ Updated sitemap.xml")
    print(f"\n✅ Sync complete!")
    print(f"\nNext steps (from the repository root):")
    print(f"  git add *.html sitemap.xml")
    print(f"  git commit -m \"Update writing from Notion\"")
    print(f"  git push")

if __name__ == '__main__':
    main()
