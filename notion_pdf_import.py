#!/usr/bin/env python3
"""
pdf-to-notion: import PDFs into Notion as slideshow-style pages.

Every PDF page becomes a full-width image you scroll through like a deck, and
the PDF's text is added in a collapsed toggle so the page shows up in Notion
search. Works with any Notion database (or a plain page).

    python3 notion_pdf_import.py --check
    python3 notion_pdf_import.py report.pdf
    python3 notion_pdf_import.py deck.pdf --title "Q1 deck" --status Reading --tags "AI,Research"
    python3 notion_pdf_import.py ~/Downloads/papers/ --to "https://www.notion.so/..."

Requires: python3 -m pip install requests pypdfium2 pillow
Settings (environment variables, ~/.config/pdf-to-notion/config.env, or a .env next to this script):
    NOTION_TOKEN            integration secret (required)
    NOTION_DATABASE_ID      database ID or link   } default destination,
    NOTION_PARENT_PAGE_ID   page ID or link       } or pass --to each time
    UNSPLASH_ACCESS_KEY     optional, for photo covers
"""

import argparse
import hashlib
import io
import json
import math
import os
import re
import sys
import time
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):   # emoji must not crash Windows consoles and pipes
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:
    import requests
    import pypdfium2 as pdfium
    import PIL  # noqa: F401  (used by pypdfium2 to build images)
except ImportError:
    print("❌ Missing dependencies. Run: python3 -m pip install requests pypdfium2 pillow")
    sys.exit(1)

API = "https://api.notion.com/v1"
NOTION_VERSION = "2025-09-03"
SETTING_KEYS = ("NOTION_TOKEN", "NOTION_DATABASE_ID", "NOTION_PARENT_PAGE_ID", "UNSPLASH_ACCESS_KEY")
DESTINATION_KEYS = ("NOTION_DATABASE_ID", "NOTION_PARENT_PAGE_ID")
CONFIG_FILES = [Path.home() / ".config" / "pdf-to-notion" / "config.env",
                Path(__file__).resolve().parent / ".env"]
MIB = 1024 * 1024
IMAGES_PER_REQUEST = 20
FLUSH_AFTER_SECONDS = 600    # uploads expire after an hour if they are not attached
TEXT_UNITS = 1800            # Notion allows 2000 per text object; counted in UTF-16 units
CHUNKS_PER_PARAGRAPH = 40    # ≤ 100 text objects and well under the request size limit
TEXT_BYTES_PER_REQUEST = 300_000   # Notion rejects request bodies over 500 KB
MAX_PIXELS = 8000            # longest image side; JPEG and Notion both dislike giant images
UNSPLASH_QUERIES = [
    "misty mountain minimal", "abstract architecture light", "ocean waves aerial",
    "forest sunlight minimal", "geometric minimal abstract", "city skyline dusk",
    "white marble texture", "dark abstract gradient", "sand dunes aerial",
    "night sky stars", "fog mountain landscape", "sunrise horizon minimal",
]
AVATAR_STYLES = ["adventurer", "fun-emoji", "lorelei", "bottts", "micah", "thumbs",
                 "croodles", "pixel-art", "notionists"]


class NotionError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


# ─── Settings ─────────────────────────────────────────────────────────────────

def read_config(path):
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (UnicodeDecodeError, OSError):
        print(f"⚠️  Couldn't read {path}. Save it as plain UTF-8 text.")
        return {}
    found = {}
    for line in lines:
        line = re.sub(r"^export\s+", "", line.strip())
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if value[:1] in ("'", '"'):
            end = value.find(value[0], 1)
            value = value[1:end] if end > 0 else value[1:]
        else:
            value = re.split(r"\s#", value)[0].strip()
        if key in SETTING_KEYS and value:
            found[key] = value
    return found


def load_settings():
    """Environment variables win, then the home config file, then a .env next to this script.
    A .env in the current folder is never read: it may belong to another project. The
    destination is taken from one source only, so two sources can't be mixed up."""
    sources = [{k: os.environ[k] for k in SETTING_KEYS if os.environ.get(k)}]
    sources += [read_config(path) for path in CONFIG_FILES if path.is_file()]
    for key in ("NOTION_TOKEN", "UNSPLASH_ACCESS_KEY"):
        value = next((src[key] for src in sources if key in src), None)
        if value:
            os.environ[key] = value
    destination = next((src for src in sources if any(k in src for k in DESTINATION_KEYS)), {})
    for key in DESTINATION_KEYS:
        os.environ.pop(key, None)
        if key in destination:
            os.environ[key] = destination[key]


HEX = "[0-9a-fA-F]"
ID_PATTERN = re.compile(rf"{HEX}{{8}}-?{HEX}{{4}}-?{HEX}{{4}}-?{HEX}{{4}}-?{HEX}{{12}}(?!{HEX})")


def parse_notion_id(value):
    """Accept a raw ID (with or without dashes) or a full Notion link."""
    found = ID_PATTERN.findall((value or "").split("?")[0].split("#")[0])
    if not found:
        return None
    raw = found[-1].replace("-", "").lower()
    return f"{raw[:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"


# ─── Notion API ───────────────────────────────────────────────────────────────

HINTS = {
    401: "The NOTION_TOKEN is wrong or was revoked. Create a new one at "
         "notion.so/profile/integrations.",
    403: "The integration isn't allowed to do this. Open the page/database in Notion → "
         "••• → Connections → add your integration, and give it insert-content access.",
    404: "Notion can't see this page/database. Check the link, then open it in Notion → "
         "••• → Connections → add your integration.",
    413: "Notion says this upload is too large for the workspace. Try --dpi 100.",
    429: "Notion is rate-limiting requests. Wait a minute and try again.",
}


UNKNOWN_OUTCOME = ("It may still have gone through: look in Notion first, and delete any "
                   "half-made page before importing again.")


def explain(resp, action):
    try:
        body = resp.json()
        detail = body.get("message", "") if isinstance(body, dict) else ""
    except ValueError:
        detail = ""
    hint = HINTS.get(resp.status_code, "")
    return f"{action} failed (HTTP {resp.status_code}): {detail or 'no details from Notion'}\n   {hint}".rstrip()


class Notion:
    def __init__(self, token):
        self.token = token

    def call(self, method, path, action, repeatable=False, body=None, files=None):
        """repeatable: safe to send twice (reads and uploads). Page creation and block
        appends are only retried when Notion says it did not process them (429)."""
        headers = {"Authorization": f"Bearer {self.token}", "Notion-Version": NOTION_VERSION}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        repeatable = repeatable or method == "GET"
        resp = None
        for attempt in range(5):
            try:
                resp = requests.request(method, API + path, headers=headers, timeout=120,
                                        data=data, files=files)
            except requests.RequestException as e:
                never_sent = isinstance(e, requests.ConnectTimeout)
                if repeatable or never_sent:
                    if attempt == 4:
                        raise NotionError(f"{action} failed: network problem ({type(e).__name__}). "
                                          "Check your connection and run again.")
                    time.sleep(2 ** attempt)
                    continue
                raise NotionError(f"{action}: the connection dropped ({type(e).__name__}) before Notion "
                                  "answered. " + UNKNOWN_OUTCOME)
            if resp.status_code == 429 or (resp.status_code >= 500 and repeatable):
                try:
                    wait = float(resp.headers.get("Retry-After", ""))
                except ValueError:
                    wait = 2 ** attempt
                if not 0 <= wait <= 120:   # nan, negative or a long ban: stop instead of hammering
                    raise NotionError(f"{action} failed: Notion asked us to slow down for a while. "
                                      "Wait a few minutes and try again.", resp.status_code)
                time.sleep(max(1.0, wait))
                continue
            if resp.status_code >= 500:
                raise NotionError(f"{action}: Notion had a server problem (HTTP {resp.status_code}). "
                                  + UNKNOWN_OUTCOME, resp.status_code)
            if not resp.ok:
                raise NotionError(explain(resp, action), resp.status_code)
            try:
                reply = resp.json()
            except ValueError:
                reply = None
            if not isinstance(reply, dict):
                raise NotionError(f"{action}: the reply didn't look like Notion's. Check your network, "
                                  "VPN or proxy." + ("" if repeatable else " " + UNKNOWN_OUTCOME))
            return reply
        raise NotionError(explain(resp, action), resp.status_code)

    def upload(self, data, filename, content_type):
        session = self.call("POST", "/file_uploads", f"Starting upload of {filename}", repeatable=True,
                            body={"filename": filename, "content_type": content_type})
        self.call("POST", f"/file_uploads/{session['id']}/send", f"Uploading {filename}",
                  repeatable=True, files={"file": (filename, data, content_type)})
        return session["id"]

    def append(self, block_id, blocks, action):
        out = self.call("PATCH", f"/blocks/{block_id}/children", action, body={"children": blocks})
        return out.get("results", [])


def plain(rich_text):
    return "".join(part.get("plain_text", "") for part in rich_text or [])


def text_obj(content, bold=False):
    obj = {"type": "text", "text": {"content": content}}
    if bold:
        obj["annotations"] = {"bold": True}
    return obj


def account_info(api):
    me = api.call("GET", "/users/me", "Checking the Notion token")
    bot = me.get("bot") or {}
    limit = (bot.get("workspace_limits") or {}).get("max_file_upload_size_in_bytes") or 5 * MIB
    return {"name": me.get("name") or "integration",
            "workspace": bot.get("workspace_name") or "your workspace",
            "limit": min(int(limit), 20 * MIB)}   # 20 MiB = single-request upload cap


def database_target(api, db_id, db=None):
    db = db or api.call("GET", f"/databases/{db_id}", "Opening the database")
    target = {"kind": "database", "name": plain(db.get("title")) or "Untitled database", "notes": []}
    sources = db.get("data_sources")
    if sources:   # current API: the schema lives on the database's data source
        ds = api.call("GET", f"/data_sources/{sources[0]['id']}", "Reading the database")
        target.update(parent={"type": "data_source_id", "data_source_id": sources[0]["id"]},
                      props=ds.get("properties") or {})
        if len(sources) > 1:
            target["notes"].append(f"This database has {len(sources)} data sources; "
                                   f"using the first one ('{sources[0].get('name', '')}').")
    else:
        target.update(parent={"database_id": db_id}, props=db.get("properties") or {})
    if not any(p.get("type") == "title" for p in target["props"].values()):
        raise NotionError("Couldn't read this database's properties. Is it a linked view? "
                          "Open the original database and use its link.")
    return target


def page_target(api, page_id):
    page = api.call("GET", f"/pages/{page_id}", "Opening the parent page")
    title = next((plain(p.get("title")) for p in page.get("properties", {}).values()
                  if p.get("type") == "title"), "")
    return {"kind": "page", "name": title or "Untitled page", "notes": [],
            "parent": {"page_id": page_id}, "props": None}


def databases_on_page(api, page_id):
    """Databases that sit inside a page (people often copy the page's link, not the database's)."""
    try:
        kids = api.call("GET", f"/blocks/{page_id}/children?page_size=100", "Looking at the page")
    except NotionError:
        return []
    return [b for b in kids.get("results", []) if b.get("type") == "child_database"]


def open_link(api, target_id):
    """A link may point to a database, to a page that holds one database, or to a plain page."""
    try:
        db = api.call("GET", f"/databases/{target_id}", "Opening the destination")
    except NotionError as e:
        if e.status not in (400, 404):
            raise
        try:
            page = page_target(api, target_id)
        except NotionError as e2:
            if e2.status not in (400, 404):
                raise
            raise NotionError("Notion can't open this link as a database or as a page (HTTP 404).\n   "
                              + HINTS[404], 404)
        inside = databases_on_page(api, target_id)
        if len(inside) == 1:
            try:
                target = database_target(api, inside[0]["id"])
                target["notes"].append(f"The link is the page \"{page['name']}\"; saving into the "
                                       "database on that page.")
                return target
            except NotionError:
                pass   # a linked view can't be written to: fall back to the page itself
        if len(inside) > 1:
            names = ", ".join(f"\"{b['child_database'].get('title', '')}\"" for b in inside)
            raise NotionError(f"The page \"{page['name']}\" holds several databases ({names}). Open the "
                              "one you want as a full page and use its link.")
        page["notes"].append("The link is a page, not a database: each PDF becomes a sub-page of it, "
                             "and Status, Tags and other properties don't apply.")
        return page
    return database_target(api, target_id, db)


def find_target(api, to):
    """--to wins; otherwise the saved default."""
    if to:
        target_id = parse_notion_id(to)
        if not target_id:
            raise NotionError(f"Can't find a Notion ID in --to '{to}'. Paste the page or database link.")
        return open_link(api, target_id)
    if os.environ.get("NOTION_DATABASE_ID"):
        db_id = parse_notion_id(os.environ["NOTION_DATABASE_ID"])
        if not db_id:
            raise NotionError("NOTION_DATABASE_ID isn't a Notion link or ID. Paste the database link.")
        return open_link(api, db_id)
    if os.environ.get("NOTION_PARENT_PAGE_ID"):   # explicit: always the page itself
        page_id = parse_notion_id(os.environ["NOTION_PARENT_PAGE_ID"])
        if not page_id:
            raise NotionError("NOTION_PARENT_PAGE_ID isn't a Notion link or ID. Paste the page link.")
        return page_target(api, page_id)
    raise NotionError("No destination. Pass --to \"<Notion link>\" or set NOTION_DATABASE_ID / "
                      "NOTION_PARENT_PAGE_ID (see SKILL.md → Setup).")


def property_value(kind, value):
    if kind in ("select", "status"):
        return {kind: {"name": value}}
    if kind == "multi_select":
        return {kind: [{"name": v.strip()} for v in value.split(",") if v.strip()]}
    if kind == "rich_text":
        return {kind: [text_obj(c) for c in chunk_text(value)[:100]]}
    if kind == "url":
        return {"url": value}
    if kind == "number":
        number = float(value)
        if not math.isfinite(number):
            raise ValueError(value)
        return {"number": number}
    if kind == "checkbox":
        answer = value.strip().lower()
        if answer not in ("1", "true", "yes", "y", "on", "0", "false", "no", "n", "off"):
            raise ValueError(value)
        return {"checkbox": answer in ("1", "true", "yes", "y", "on")}
    if kind == "date":
        return {"date": {"start": value}}
    return None


def build_properties(target, title, wanted):
    """Fill the title, plus each requested property that this database actually has."""
    props, notes = target["props"], []
    title_value = {"title": [text_obj(c) for c in chunk_text(title)[:1]]}
    if props is None:
        if wanted:
            notes.append("Saving under a page (not a database), so Status, Tags and --set were skipped.")
        return {"title": title_value}, notes
    by_lower = {name.lower(): name for name in props}
    out = {next(n for n, p in props.items() if p.get("type") == "title"): title_value}
    for name, value in wanted:
        real = by_lower.get(name.lower())
        if not real:
            notes.append(f"This database has no '{name}' property; skipped.")
            continue
        kind = props[real]["type"]
        if kind == "status":   # status options can't be created through the API
            options = [o["name"] for o in props[real]["status"].get("options", [])]
            match = next((o for o in options if o.lower() == value.lower()), None)
            if not match:
                notes.append(f"'{value}' isn't one of the {real} options ({', '.join(options)}); skipped.")
                continue
            value = match
        try:
            filled = property_value(kind, value)
        except ValueError:
            filled = None
        if filled is None:
            notes.append(f"Couldn't set '{real}' ({kind} property) to '{value}'; skipped.")
            continue
        out[real] = filled
    return out, notes


# ─── PDF ──────────────────────────────────────────────────────────────────────

def open_pdf(path, password):
    try:
        pdf = pdfium.PdfDocument(str(path), password=password)
    except pdfium.PdfiumError as e:
        if "password" in str(e).lower():
            raise NotionError("The password is wrong." if password else
                              "This PDF is password-protected. Run again with --password \"...\".")
        raise NotionError(f"Can't open the PDF ({e}). Is it damaged, or not readable by you?")
    except OSError as e:
        raise NotionError(f"Can't read the file ({e.strerror or e}).")
    if len(pdf) == 0:
        pdf.close()
        raise NotionError("This PDF has no pages.")
    return pdf


def page_numbers(spec, total):
    """'1-3,7,10-' → zero-based page indexes."""
    if not spec:
        return list(range(total))
    picked = set()
    for part in spec.split(","):
        m = re.fullmatch(r"\s*(\d*)\s*(-?)\s*(\d*)\s*", part)
        if not m or not (m[1] or m[3]) or (m[1] and m[3] and not m[2]):
            raise NotionError(f"Can't read --pages '{spec}'. Example: --pages 1-10,15")
        start = int(m[1] or 1)
        end = int(m[3]) if m[3] else (total if m[2] else start)
        picked.update(range(start, min(end, total) + 1))
    numbers = sorted(n - 1 for n in picked if 1 <= n <= total)
    if not numbers:
        raise NotionError(f"--pages {spec} matches no pages (this PDF has {total}).")
    return numbers


def render_page(page, dpi, max_bytes):
    """Render to JPEG; shrink automatically if it would exceed the workspace upload limit."""
    width, height = page.get_size()
    scale = min(dpi / 72, MAX_PIXELS / max(width, height, 1))
    for _ in range(5):
        image = page.render(scale=scale).to_pil().convert("RGB")
        for quality in (85, 70, 55):
            buf = io.BytesIO()
            try:
                image.save(buf, format="JPEG", quality=quality, optimize=True)
            except OSError:
                break   # image too big to encode: shrink and try again
            if buf.tell() <= max_bytes:
                return buf.getvalue(), image.size
        scale *= 0.7
    raise NotionError("A page is too large to upload even after shrinking. Try --dpi 72.")


def page_text(page):
    try:
        textpage = page.get_textpage()
        text = textpage.get_text_bounded()
        textpage.close()
    except Exception:   # text is a bonus; never fail the import over it
        return ""
    text = re.sub(r"[ \t\r\f\v]+", " ", text.replace("\x00", ""))
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def chunk_text(text, units=TEXT_UNITS):
    """Split into pieces Notion accepts. Its limit counts UTF-16 units (an emoji is 2)."""
    chunks, start, used = [], 0, 0
    for i, ch in enumerate(text):
        size = 2 if ord(ch) > 0xFFFF else 1
        if used + size > units:
            chunks.append(text[start:i])
            start, used = i, 0
        used += size
    if text[start:]:
        chunks.append(text[start:])
    return chunks


def text_batches(texts):
    """Paragraphs holding each PDF page's text (bold 'Page N' first), grouped into requests
    that stay under Notion's size limits. Nothing is cut: long pages span several paragraphs."""
    batch, size = [], 0
    for number, text in texts:
        chunks = chunk_text(text)
        for i in range(0, len(chunks), CHUNKS_PER_PARAGRAPH):
            rich = [text_obj(f"Page {number}\n", bold=True)] if i == 0 else []
            rich += [text_obj(c) for c in chunks[i:i + CHUNKS_PER_PARAGRAPH]]
            block = {"object": "block", "type": "paragraph", "paragraph": {"rich_text": rich}}
            block_size = len(json.dumps(block, ensure_ascii=False).encode("utf-8"))
            if batch and (size + block_size > TEXT_BYTES_PER_REQUEST or len(batch) >= 50):
                yield batch
                batch, size = [], 0
            batch.append(block)
            size += block_size
    if batch:
        yield batch


# ─── Cover and icon ───────────────────────────────────────────────────────────

def title_hash(title):
    return int(hashlib.md5(title.encode()).hexdigest(), 16)


def unsplash_cover(title):
    h = title_hash(title)
    try:
        resp = requests.get(
            "https://api.unsplash.com/search/photos",
            params={"query": UNSPLASH_QUERIES[h % len(UNSPLASH_QUERIES)],
                    "orientation": "landscape", "per_page": 15},
            headers={"Authorization": f"Client-ID {os.environ['UNSPLASH_ACCESS_KEY']}"},
            timeout=15)
        resp.raise_for_status()
        results = resp.json().get("results", [])
        return results[(h >> 32) % len(results)]["urls"]["regular"] if results else None
    except Exception:   # a cover is decoration; never fail the import over it
        return None


def pick_cover(choice, title, first_upload_id, landscape):
    if choice == "auto":
        choice = ("unsplash" if os.environ.get("UNSPLASH_ACCESS_KEY")
                  else "first-page" if landscape else "none")
    if choice == "unsplash" and os.environ.get("UNSPLASH_ACCESS_KEY"):
        url = unsplash_cover(title)
        return {"type": "external", "external": {"url": url}} if url else None
    if choice == "first-page":
        return {"type": "file_upload", "file_upload": {"id": first_upload_id}}
    return None


def pick_icon(choice, title, landscape):
    if choice == "none":
        return None
    if choice == "avatar":
        style = AVATAR_STYLES[title_hash(title) % len(AVATAR_STYLES)]
        seed = hashlib.md5((title + "icon").encode()).hexdigest()
        return {"type": "external",
                "external": {"url": f"https://api.dicebear.com/9.x/{style}/svg?seed={seed}"}}
    return {"type": "emoji", "emoji": choice or ("📊" if landscape else "📄")}


# ─── Import one PDF ───────────────────────────────────────────────────────────

def image_block(upload_id):
    return {"object": "block", "type": "image",
            "image": {"type": "file_upload", "file_upload": {"id": upload_id}}}


def create_page(api, target, properties, icon, cover, children, notes):
    body = {"parent": target["parent"], "properties": properties, "children": children}
    if icon:
        body["icon"] = icon
    if cover:
        body["cover"] = cover
    try:
        return api.call("POST", "/pages", "Creating the page", body=body)
    except NotionError as e:
        if e.status != 400 or not (icon or cover):
            raise
        body.pop("icon", None)    # a rejected cover/icon must not block the import
        body.pop("cover", None)
        notes.append("Notion rejected the cover/icon, so the page was created without them.")
        return api.call("POST", "/pages", "Creating the page", body=body)


def import_pdf(api, target, limit, pdf_path, args, wanted):
    title = args.title or pdf_path.stem
    print(f"\n📄 {pdf_path.name}  →  \"{title}\"")
    pdf = open_pdf(pdf_path, args.password)
    page, done, texts, total_bytes, pending, notes, oldest = None, 0, [], 0, [], [], 0.0
    try:
        numbers = page_numbers(args.pages, len(pdf))
        if not args.dry_run:
            properties, notes = build_properties(target, title, wanted)
        for count, index in enumerate(numbers, 1):
            pdf_page = pdf[index]
            jpeg, (width, height) = render_page(pdf_page, args.dpi, limit - 64 * 1024)
            text = "" if args.no_text else page_text(pdf_page)
            pdf_page.close()
            total_bytes += len(jpeg)
            if text:
                texts.append((index + 1, text))
            if not args.dry_run:
                upload_id = api.upload(jpeg, f"page_{index + 1:03d}.jpg", "image/jpeg")
                if page is None:   # create the page right away, with the first image already on it
                    landscape = width > height
                    first = attach_original(api, pdf_path, limit, notes) if args.attach_pdf else []
                    page = create_page(api, target, properties, pick_icon(args.icon, title, landscape),
                                       pick_cover(args.cover, title, upload_id, landscape),
                                       first + [image_block(upload_id)], notes)
                    done = 1
                else:
                    oldest = oldest if pending else time.time()
                    pending.append(image_block(upload_id))
                    if (len(pending) >= IMAGES_PER_REQUEST or count == len(numbers)
                            or time.time() - oldest > FLUSH_AFTER_SECONDS):
                        api.append(page["id"], pending, "Adding the page images")
                        pending, done = [], count
            if count % 10 == 0 or count == len(numbers):
                print(f"   {count}/{len(numbers)} pages {'converted' if args.dry_run else 'uploaded'}")
    except (Exception, KeyboardInterrupt) as e:
        if page is None:
            raise
        where = (f"The Notion page exists but is incomplete (at least {done} of {len(numbers)} pages): "
                 f"{page.get('url', '')}\n   Delete it in Notion before importing again.")
        if isinstance(e, KeyboardInterrupt):
            print(f"   ⏹  Stopped. {where}")
            raise
        raise NotionError(f"{e}\n   {where}")
    finally:
        pdf.close()

    plural = "page" if len(numbers) == 1 else "pages"
    searchable = ("text section skipped" if args.no_text
                  else f"searchable text from {len(texts)} of {len(numbers)} {plural}" if texts
                  else "no text layer found, so not searchable (scanned PDF?)")
    if args.dry_run:
        print(f"   ✅ Dry run: {len(numbers)} {plural}, {total_bytes / MIB:.1f} MB of images, {searchable}. "
              "Nothing was sent to Notion.")
        return

    if texts:
        try:
            toggle = api.append(page["id"], [{
                "object": "block", "type": "toggle",
                "toggle": {"rich_text": [text_obj("Text of this PDF (keeps it searchable in Notion)")]},
            }], "Adding the text section")
            for batch in text_batches(texts):
                api.append(toggle[0]["id"], batch, "Adding the PDF text")
        except (NotionError, LookupError) as e:   # the pages are in; text is a bonus
            searchable = "text section incomplete"
            notes.append(f"The searchable text couldn't be fully added: {str(e).splitlines()[0]}")

    for note in notes:
        print(f"   ⚠️  {note}")
    print(f"   ✅ {len(numbers)} {plural} imported ({searchable})")
    print(f"   → {page.get('url', '')}")


def attach_original(api, pdf_path, limit, notes):
    """A file block with the original PDF, or a note saying why it was left out."""
    size = pdf_path.stat().st_size
    if size > limit:
        notes.append(f"The original PDF ({size / MIB:.1f} MB) is over this workspace's "
                     f"{limit / MIB:.0f} MB upload limit, so it wasn't attached.")
        return []
    name = pdf_path.name if pdf_path.suffix.lower() == ".pdf" else pdf_path.name + ".pdf"
    try:
        file_id = api.upload(pdf_path.read_bytes(), name, "application/pdf")
    except NotionError as e:
        notes.append(f"The original PDF couldn't be attached: {str(e).splitlines()[0]}")
        return []
    return [{"object": "block", "type": "file",
             "file": {"type": "file_upload", "file_upload": {"id": file_id}}}]


# ─── Commands ─────────────────────────────────────────────────────────────────

def run_check(api, args):
    info = account_info(api)
    print(f"✅ Token works: integration \"{info['name']}\" in workspace \"{info['workspace']}\"")
    print(f"✅ Upload limit per file: {info['limit'] / MIB:.0f} MB (large pages are shrunk automatically)")
    target = find_target(api, args.to)
    print(f"✅ Destination: {target['kind']} \"{target['name']}\"")
    for name, prop in (target["props"] or {}).items():
        kind = prop["type"]
        if kind == "title":
            print(f"   • {name}: title (set from --title or the file name)")
        elif kind == "status":
            options = ", ".join(o["name"] for o in prop["status"].get("options", []))
            print(f"   • {name}: status ({options})")
        elif kind in ("select", "multi_select", "rich_text", "url", "number", "checkbox", "date"):
            print(f"   • {name}: {kind}")
    for note in target["notes"]:
        print(f"   ⚠️  {note}")
    print("\n🎉 Ready. Import with: python3 notion_pdf_import.py \"/path/to/file.pdf\"")


def collect_pdfs(paths):
    found = []
    for raw in paths:
        try:
            path = Path(raw).expanduser()
            if path.is_dir():
                found += sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"
                                and not p.name.startswith("._"))
            elif path.is_file():
                found.append(path)
            else:
                print(f"❌ File not found: {path}")
                sys.exit(1)
        except (OSError, RuntimeError) as e:
            print(f"❌ Can't read {raw}: {e}")
            sys.exit(1)
    unique = {}
    for path in found:   # the same file given twice must not become two Notion pages
        unique.setdefault(path.resolve(), path)
    return list(unique.values())


def dpi_value(text):
    value = int(text)
    if not 36 <= value <= 600:
        raise argparse.ArgumentTypeError("use a value between 36 and 600")
    return value


def main():
    parser = argparse.ArgumentParser(description="Import PDFs into Notion as slideshow-style pages")
    parser.add_argument("pdfs", nargs="*", help="PDF files, or a folder of PDFs")
    parser.add_argument("--to", help="Notion link or ID of the database/page to save into")
    parser.add_argument("--title", help="Page title (default: file name; single PDF only)")
    parser.add_argument("--status", help="Value for the database's Status property")
    parser.add_argument("--tags", help="Comma-separated values for the Tags property")
    parser.add_argument("--set", action="append", default=[], metavar="NAME=VALUE",
                        help="Set any other database property (repeatable)")
    parser.add_argument("--pages", help="Only these pages, e.g. 1-10,15")
    parser.add_argument("--dpi", type=dpi_value, default=150, help="Image resolution (default 150)")
    parser.add_argument("--password", help="Password for a protected PDF")
    parser.add_argument("--attach-pdf", action="store_true",
                        help="Also attach the original PDF file at the top of the page")
    parser.add_argument("--no-text", action="store_true", help="Don't add the searchable text section")
    parser.add_argument("--cover", default="auto", choices=["auto", "first-page", "unsplash", "none"],
                        help="auto: first slide for landscape PDFs, Unsplash photo if a key is set")
    parser.add_argument("--icon", help="An emoji, 'avatar' (generated avatar) or 'none'")
    parser.add_argument("--check", action="store_true", help="Verify the Notion setup and exit")
    parser.add_argument("--dry-run", action="store_true",
                        help="Convert only and report; nothing is sent to Notion")
    args = parser.parse_args()
    load_settings()

    pdfs = collect_pdfs(args.pdfs)
    if not args.check and not pdfs:
        parser.error("give at least one PDF file, or a folder that contains PDFs (or use --check)")
    if args.check and args.dry_run:
        parser.error("--check talks to Notion and --dry-run doesn't; use one or the other")
    if args.title and len(pdfs) > 1:
        parser.error("--title only works with a single PDF")
    wanted = [("Status", args.status)] if args.status else []
    wanted += [("Tags", args.tags)] if args.tags else []
    for item in args.set:
        if "=" not in item:
            parser.error(f"--set needs Name=Value, got '{item}'")
        name, value = item.split("=", 1)
        wanted.append((name.strip(), value.strip()))

    api, target, limit = None, None, 20 * MIB
    try:
        if args.check or not args.dry_run:
            if not os.environ.get("NOTION_TOKEN"):
                raise NotionError("NOTION_TOKEN is not set. See SKILL.md → Setup "
                                  "(or try --dry-run to test the PDF conversion only).")
            api = Notion(os.environ["NOTION_TOKEN"])
            if args.check:
                return run_check(api, args)
            info = account_info(api)
            limit = info["limit"]
            target = find_target(api, args.to)
            print(f"📚 Saving to {target['kind']} \"{target['name']}\" in workspace \"{info['workspace']}\"")
            for note in target["notes"]:
                print(f"   ⚠️  {note}")
    except NotionError as e:
        print(f"❌ {e}")
        sys.exit(1)
    except Exception as e:   # an unexpected reply must still end in one plain line
        print(f"❌ Unexpected problem while checking Notion: {type(e).__name__}: {e}")
        sys.exit(1)

    failed = 0
    for pdf_path in pdfs:
        try:
            import_pdf(api, target, limit, pdf_path, args, wanted)
        except NotionError as e:
            failed += 1
            print(f"   ❌ {e}")
        except Exception as e:   # one bad file must not stop the rest, or end in a traceback
            failed += 1
            print(f"   ❌ Unexpected problem with this file: {type(e).__name__}: {e}")
    if len(pdfs) > 1:
        print(f"\nFinished: {len(pdfs) - failed} {'converted' if args.dry_run else 'imported'}, {failed} failed.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n⏹  Stopped by you.")
        sys.exit(130)
