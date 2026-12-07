#!/usr/bin/env python3
"""
notion_pdf_import.py
Import a PDF into Notion as a slideshow-style page: every PDF page becomes a
full-width image block you scroll through like a presentation.

Works with ANY Notion database (title property is detected automatically) or
with a plain parent page.

Usage:
    python3 notion_pdf_import.py "/path/to/file.pdf"
    python3 notion_pdf_import.py "/path/to/file.pdf" --title "Q1 Report" --status "Reading" --tags "AI,Research"
    python3 notion_pdf_import.py "/path/to/file.pdf" --dry-run

Requirements:
    pip install requests pypdfium2 pillow
    (python-dotenv is optional: if installed, a .env file in the current folder is loaded)

Environment variables:
    NOTION_TOKEN           Notion integration token (required)
    NOTION_DATABASE_ID     Target database ID or URL   } set one of these two
    NOTION_PARENT_PAGE_ID  Target parent page ID or URL }
    UNSPLASH_ACCESS_KEY    Unsplash key for a cover photo (optional)
"""

import argparse
import hashlib
import io
import os
import re
import sys
import time

try:
    from dotenv import load_dotenv  # optional
    load_dotenv()
except ImportError:
    pass

try:
    import requests
    import pypdfium2 as pdfium
except ImportError:
    print("❌ Missing dependencies. Run: pip install requests pypdfium2 pillow")
    sys.exit(1)

NOTION_API = "https://api.notion.com/v1"
NOTION_VERSION = "2022-06-28"

IMAGE_DPI = 150
JPEG_QUALITY = 85
BLOCKS_PER_REQUEST = 50  # Notion limit is 100; keep requests small

ICON_STYLES = [
    "adventurer", "fun-emoji", "lorelei", "bottts", "micah",
    "thumbs", "adventurer-neutral", "croodles", "pixel-art", "notionists",
]
VISUAL_QUERIES = [
    "misty mountain minimal", "abstract architecture light", "ocean waves aerial view",
    "forest sunlight minimal", "desert landscape aerial", "geometric minimal abstract",
    "city skyline dusk", "white marble texture", "neon light abstract",
    "autumn leaves minimal", "concrete texture urban", "lake reflection minimal",
    "dark abstract gradient", "cherry blossom minimal", "sand dunes aerial",
    "night sky stars", "green moss texture", "vintage paper texture",
    "rainy window blur", "wooden texture minimal", "fog mountain landscape",
    "black white architecture", "coral reef underwater", "snow landscape minimal",
    "industrial loft interior", "tropical leaf minimal", "sunrise horizon minimal",
    "glass reflection abstract", "stone wall texture", "wildflower field aerial",
]


class NotionError(Exception):
    pass


# ─── Helpers ──────────────────────────────────────────────────────────────────

def parse_notion_id(value):
    """Accept a raw ID (with or without dashes) or a full Notion URL."""
    if not value:
        return None
    path = value.split("?")[0]
    match = re.findall(r"[0-9a-fA-F]{32}", path.replace("-", ""))
    if not match:
        return None
    raw = match[-1].lower()
    return f"{raw[:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"


def explain_error(resp, action):
    """Turn a Notion HTTP error into a message a non-engineer can act on."""
    try:
        detail = resp.json().get("message", "")
    except ValueError:
        detail = resp.text[:200]
    hints = {
        401: "The NOTION_TOKEN is wrong or was revoked. Create a new one at "
             "notion.so/profile/integrations and update your settings.",
        403: "The integration can't edit this page/database. Open it in Notion → "
             "••• → Connections → add your integration.",
        404: "Notion can't see this page/database. Check the ID, then open it in "
             "Notion → ••• → Connections → add your integration.",
        413: "A page image is too large for your Notion plan. Try --dpi 100.",
        429: "Notion is rate-limiting requests. Wait a minute and try again.",
    }
    hint = hints.get(resp.status_code, "")
    return f"{action} failed (HTTP {resp.status_code}): {detail}\n   {hint}".rstrip()


def notion_request(token, method, path, action, retries=3, **kwargs):
    headers = {"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION}
    if "json" in kwargs:
        headers["Content-Type"] = "application/json"
    url = path if path.startswith("http") else f"{NOTION_API}{path}"
    for attempt in range(retries):
        resp = requests.request(method, url, headers=headers, timeout=60, **kwargs)
        if resp.status_code == 429 or resp.status_code >= 500:
            wait = int(resp.headers.get("Retry-After", 2 ** attempt))
            time.sleep(wait)
            continue
        if not resp.ok:
            raise NotionError(explain_error(resp, action))
        return resp.json()
    raise NotionError(explain_error(resp, action))


# ─── PDF → images ─────────────────────────────────────────────────────────────

def pdf_to_images(pdf_path, dpi=IMAGE_DPI):
    """Render each PDF page to JPEG bytes."""
    try:
        pdf = pdfium.PdfDocument(pdf_path)
    except pdfium.PdfiumError as e:
        raise NotionError(f"Can't open the PDF ({e}). Is it password-protected or damaged?")
    images = []
    try:
        for i in range(len(pdf)):
            page = pdf[i]
            bitmap = page.render(scale=dpi / 72)
            img = bitmap.to_pil().convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            images.append(buf.getvalue())
            page.close()
    finally:
        pdf.close()
    return images


# ─── Notion ───────────────────────────────────────────────────────────────────

def upload_image(token, image_bytes, filename):
    """Upload image bytes with Notion's file upload API; return the upload id."""
    session = notion_request(
        token, "POST", "/file_uploads", f"Starting upload of {filename}",
        json={"filename": filename, "content_type": "image/jpeg"},
    )
    notion_request(
        token, "POST", session["upload_url"], f"Uploading {filename}",
        files={"file": (filename, io.BytesIO(image_bytes), "image/jpeg")},
    )
    return session["id"]


def build_properties(token, database_id, title, status, tags):
    """Fill the database's own title property, plus Status/Tags if they exist."""
    db = notion_request(token, "GET", f"/databases/{database_id}", "Reading the database")
    props = db.get("properties", {})
    title_name = next(n for n, p in props.items() if p["type"] == "title")
    result = {title_name: {"title": [{"text": {"content": title}}]}}
    notes = []

    if status:
        prop = next((n for n, p in props.items()
                     if n.lower() == "status" and p["type"] in ("select", "status")), None)
        if prop:
            kind = props[prop]["type"]
            options = [o["name"] for o in props[prop][kind].get("options", [])]
            if kind == "status" and status not in options:
                notes.append(f"'{status}' isn't one of this database's statuses "
                             f"({', '.join(options)}); status left empty.")
            else:
                result[prop] = {kind: {"name": status}}
        else:
            notes.append("This database has no 'Status' property; --status ignored.")

    if tags:
        prop = next((n for n, p in props.items()
                     if n.lower() in ("tags", "tag") and p["type"] == "multi_select"), None)
        if prop:
            result[prop] = {"multi_select": [{"name": t} for t in tags]}
        else:
            notes.append("This database has no multi-select 'Tags' property; --tags ignored.")

    return result, notes


def get_cover_url(title):
    """Pick a cover photo from Unsplash, stable per title. Optional."""
    key = os.environ.get("UNSPLASH_ACCESS_KEY")
    if not key:
        return None
    h = int(hashlib.md5(title.encode()).hexdigest(), 16)
    query = VISUAL_QUERIES[h % len(VISUAL_QUERIES)]
    try:
        resp = requests.get(
            "https://api.unsplash.com/search/photos",
            params={"query": query, "orientation": "landscape", "per_page": 15},
            headers={"Authorization": f"Client-ID {key}"},
            timeout=15,
        )
        resp.raise_for_status()
        results = resp.json().get("results", [])
        if results:
            return results[((h >> 32) % 10) % len(results)]["urls"]["regular"]
    except requests.RequestException:
        pass
    return None


def get_icon_url(title):
    """A unique DiceBear avatar per title."""
    h = int(hashlib.md5(title.encode()).hexdigest(), 16)
    style = ICON_STYLES[h % len(ICON_STYLES)]
    seed = hashlib.md5((title + "icon").encode()).hexdigest()
    return f"https://api.dicebear.com/9.x/{style}/svg?seed={seed}"


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Import a PDF into Notion as a slideshow")
    parser.add_argument("pdf_path", help="Path to the PDF file")
    parser.add_argument("--title", help="Page title (default: file name)")
    parser.add_argument("--status", help="Value for the database's 'Status' property, if it has one")
    parser.add_argument("--tags", default="", help="Comma-separated tags, e.g. AI,Research")
    parser.add_argument("--dpi", type=int, default=IMAGE_DPI, help="Image resolution (default 150)")
    parser.add_argument("--no-cover", action="store_true", help="Skip the cover photo")
    parser.add_argument("--no-icon", action="store_true", help="Skip the page icon")
    parser.add_argument("--dry-run", action="store_true",
                        help="Only convert the PDF and report; nothing is sent to Notion")
    args = parser.parse_args()

    pdf_path = os.path.expanduser(args.pdf_path)
    if not os.path.isfile(pdf_path):
        print(f"❌ File not found: {pdf_path}")
        sys.exit(1)

    title = args.title or os.path.splitext(os.path.basename(pdf_path))[0]
    tags = [t.strip() for t in args.tags.split(",") if t.strip()]

    token = os.environ.get("NOTION_TOKEN")
    database_id = parse_notion_id(os.environ.get("NOTION_DATABASE_ID"))
    parent_page_id = parse_notion_id(os.environ.get("NOTION_PARENT_PAGE_ID"))

    if not args.dry_run:
        problems = []
        if not token:
            problems.append("NOTION_TOKEN is not set.")
        if not database_id and not parent_page_id:
            problems.append("Set NOTION_DATABASE_ID or NOTION_PARENT_PAGE_ID "
                            "(an ID or the full Notion link).")
        if problems:
            print("❌ " + "\n❌ ".join(problems))
            print("   See SKILL.md → Setup.")
            sys.exit(1)

    print(f"📄 File:  {os.path.basename(pdf_path)}")
    print(f"📝 Title: {title}")

    try:
        print("🔄 [1/4] Converting PDF pages to images...")
        images = pdf_to_images(pdf_path, args.dpi)
        total_mb = sum(len(b) for b in images) / 1_000_000
        print(f"   {len(images)} pages, {total_mb:.1f} MB of images")
        if not images:
            raise NotionError("The PDF has no pages.")

        if args.dry_run:
            print("\n✅ Dry run finished. Nothing was sent to Notion.")
            return

        if database_id:
            properties, notes = build_properties(token, database_id, title, args.status, tags)
            parent = {"database_id": database_id}
        else:
            properties = {"title": {"title": [{"text": {"content": title}}]}}
            notes = ["Saving under a parent page, so --status and --tags are ignored."] \
                if (args.status or tags) else []
            parent = {"page_id": parent_page_id}
        for n in notes:
            print(f"   ⚠️  {n}")

        print("☁️  [2/4] Uploading images to Notion...")
        upload_ids = []
        for i, img in enumerate(images):
            upload_ids.append(upload_image(token, img, f"page_{i + 1}.jpg"))
            print(f"   Page {i + 1}/{len(images)} ✅")

        print("🎨 [3/4] Picking cover and icon...")
        page_body = {"parent": parent, "properties": properties}
        if not args.no_icon:
            page_body["icon"] = {"type": "external", "external": {"url": get_icon_url(title)}}
        cover = None if args.no_cover else get_cover_url(title)
        if cover:
            page_body["cover"] = {"type": "external", "external": {"url": cover}}

        print("📋 [4/4] Creating the Notion page...")
        page = notion_request(token, "POST", "/pages", "Creating the page", json=page_body)
        blocks = [{"object": "block", "type": "image",
                   "image": {"type": "file_upload", "file_upload": {"id": uid}}}
                  for uid in upload_ids]
        for i in range(0, len(blocks), BLOCKS_PER_REQUEST):
            notion_request(token, "PATCH", f"/blocks/{page['id']}/children",
                           "Adding page images", json={"children": blocks[i:i + BLOCKS_PER_REQUEST]})

    except NotionError as e:
        print(f"\n❌ {e}")
        sys.exit(1)
    except requests.RequestException as e:
        print(f"\n❌ Network problem talking to Notion: {e}")
        sys.exit(1)

    print(f"\n🎉 Done! {len(images)} pages imported.")
    print(f"   → {page['url']}")


if __name__ == "__main__":
    main()
