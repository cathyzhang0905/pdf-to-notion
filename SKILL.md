---
name: pdf-to-notion
description: Import PDFs into Notion as slideshow-style pages, one full-width image per PDF page, with the PDF's text kept searchable. Use when the user wants to save, import, upload, add or archive a PDF (slide deck, pitch deck, paper, report, e-book, a whole folder of PDFs) into Notion, a Notion database, or their Notion reading list or knowledge base.
summary: Turn any PDF into a Notion page you scroll like a slide deck. Works with any database, keeps the text searchable, sets status and tags, handles whole folders.
version: 2.1.0
tags: [notion, pdf, productivity, knowledge-management, slides]
keywords: [notion, pdf to notion, import pdf, slide deck, pitch deck, reading list, second brain, research papers]
use_cases:
  - Save a slide deck or pitch deck to Notion so every slide is visible without opening a file
  - Build a reading list of papers and reports with status and tags, searchable by their content
  - Import a whole folder of PDFs into a Notion knowledge base in one go
---

# pdf-to-notion

Notion shows an uploaded PDF as a small embedded viewer you have to click into.
This skill imports the PDF so that **every page is a full-width image** on a Notion
page. You scroll through it like a slide deck, and it looks right in gallery views.

## What the user gets

- One Notion page per PDF, one image per PDF page, in order.
- The PDF's text in a collapsed toggle at the bottom, so Notion search finds the page by its content.
- Works with **any** database: the title property is detected, and Status, Tags and other
  simple properties are filled only if the database has them. A plain page works as a destination too.
- Landscape PDFs (decks) get their first slide as the page cover and a 📊 icon; portrait PDFs get 📄.
- Whole folders, page ranges, password-protected PDFs, and optionally the original file attached.
- Images are stored in the user's own Notion workspace. No third-party image host.

## Setup (once)

Do these with the user. Never ask the user to paste the token into the chat, and never
print, echo or log it.

1. **Install the dependencies** if they are missing:
   ```bash
   python3 -m pip install requests pypdfium2 pillow
   ```
   Use the same `python3` to install and to run the script.
2. **Create a Notion integration.** The user opens notion.so/profile/integrations →
   **New integration** → gives it a name → copies the **Internal Integration Secret**.
3. **Share the destination with it.** In Notion, the user opens the database (or page)
   that should receive PDFs → **•••** (top right) → **Connections** → adds the integration.
4. **Save the settings.** Create the settings file, then have the user open it and paste
   the secret and the destination link themselves:
   ```bash
   mkdir -p ~/.config/pdf-to-notion
   [ -f ~/.config/pdf-to-notion/config.env ] || printf 'NOTION_TOKEN=\nNOTION_DATABASE_ID=\n' > ~/.config/pdf-to-notion/config.env
   chmod 600 ~/.config/pdf-to-notion/config.env
   ```
   On Windows (PowerShell), create the same file like this:
   ```powershell
   New-Item -ItemType Directory -Force "$HOME\.config\pdf-to-notion" | Out-Null
   if (!(Test-Path "$HOME\.config\pdf-to-notion\config.env")) { Set-Content -Encoding utf8 "$HOME\.config\pdf-to-notion\config.env" "NOTION_TOKEN=`nNOTION_DATABASE_ID=" }
   ```
   | Setting | Value |
   |---|---|
   | `NOTION_TOKEN` | the integration secret (required) |
   | `NOTION_DATABASE_ID` | link or ID of the default database |
   | `NOTION_PARENT_PAGE_ID` | use instead of the line above to save under a plain page |
   | `UNSPLASH_ACCESS_KEY` | optional; photo covers instead of first-slide covers |

   A page link works where a database link is expected: if that page holds exactly one
   database, PDFs go into that database; if it holds none, each PDF becomes a sub-page.
   Set only one of the two destination lines. Environment variables with the same names win
   over this file; a `.env` file next to the script is read last. A `.env` in the current
   working folder is never read, because it may belong to another project.
5. **Check it:**
   ```bash
   python3 notion_pdf_import.py --check
   ```
   This confirms the token, shows the workspace and destination, and lists the properties
   that can be filled. It only reads; if the first import then fails with HTTP 403, the
   integration is missing the "Insert content" capability. Fix whatever it reports before importing.

## Importing

```bash
python3 notion_pdf_import.py "/path/to/file.pdf"
```

| Option | What it does |
|---|---|
| `--to "<Notion link>"` | Save into this database or page instead of the default |
| `--title "Q1 Report"` | Page title (default: the file name). Single PDF only |
| `--status "Reading"` | Fills the database's `Status` property |
| `--tags "AI,Research"` | Fills the database's `Tags` property |
| `--set "Name=Value"` | Fills any other property (select, multi-select, status, text, URL, number, checkbox, date). Repeatable |
| `--pages 1-10,15` | Import only these pages |
| `--attach-pdf` | Also attach the original PDF file at the top of the page |
| `--password "..."` | Open a password-protected PDF |
| `--no-text` | Leave out the searchable text section |
| `--cover first-page\|unsplash\|none` | Override the automatic cover |
| `--icon 🎯` | Any emoji, `avatar` (generated avatar) or `none` |
| `--dpi 100` | Lower resolution for smaller images (default 150, allowed 36–600) |
| `--dry-run` | Convert only and report; nothing is sent to Notion. Not with `--check` |

Several files or a folder work too: `python3 notion_pdf_import.py ~/Downloads/papers/`

Examples:

```bash
python3 notion_pdf_import.py "~/Downloads/pitch-deck.pdf" --title "Acme pitch deck" --status "Reading" --tags "Fundraising"
python3 notion_pdf_import.py "paper.pdf" --to "https://www.notion.so/..." --set "Source Type=Paper" --attach-pdf
```

## How to use it well

- If the user names a destination ("put it in my Research database"), ask for that
  database's link and pass it with `--to`. Otherwise use the saved default.
- Before the first import, or when unsure which properties exist, run `--check` and use
  the property names and status options it lists.
- A property the database doesn't have is skipped with a warning; the import still succeeds.
  Tell the user what was skipped.
- The script prints which workspace and destination it is saving to. If that isn't what
  the user meant, stop and fix the settings.
- When it finishes, give the user the Notion link the script prints.
- For a long PDF (100+ pages), tell the user it takes a few minutes: every page is uploaded.

## When something goes wrong

The script explains errors in plain words. The common ones:

| Message | Fix |
|---|---|
| HTTP 404 "can't see this page/database" | The destination isn't shared with the integration (Setup step 3) |
| HTTP 401 | The token is wrong or was revoked; create a new one |
| HTTP 403 | The integration lacks insert-content permission; edit its capabilities |
| "password-protected" | Run again with `--password` |
| "no text layer" | A scanned PDF: pages import fine, but there is no text to search |
| "It may still have gone through" | The connection broke while Notion was answering. Look in Notion before importing again, so you don't get the page twice |
| "The Notion page exists but is incomplete" | The message includes the page link. Delete that page in Notion, then import again |

Large pages are shrunk automatically to fit the workspace's upload limit (5 MB per file on
free Notion plans).

## Privacy

The PDF is converted on the user's machine. Page images and text go only to the user's own
Notion workspace through Notion's official API. No other service is contacted, unless the user
opts in to Unsplash covers (`UNSPLASH_ACCESS_KEY`, sends a generic photo search phrase) or
`--icon avatar` (sends a hash derived from the title). Neither receives the title or any PDF content.
