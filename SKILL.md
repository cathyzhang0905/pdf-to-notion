---
name: notion-pdf-slideshow
description: Import a PDF into Notion as a slideshow-style page, one full-width image per PDF page. Use when the user wants to save, import, upload or add a PDF (report, paper, slide deck, e-book) to Notion, a Notion database, or their Notion reading list.
summary: Turn any PDF into a scrollable, slide-by-slide Notion page in one step. Works with any Notion database or page.
version: 2.0.0
tags: [notion, pdf, productivity, knowledge-management, slides]
keywords: [notion, pdf to notion, import pdf, slideshow, reading list, second brain]
use_cases:
  - Save a slide deck or pitch deck to Notion so every slide is visible without downloading
  - Keep research papers and reports in a Notion reading list with status and tags
  - Archive PDFs from Downloads into a Notion knowledge base in one command
---

# notion-pdf-slideshow

Imports a PDF into Notion. Every PDF page is rendered as an image and added as a
full-width image block, so the Notion page reads like a slideshow. Pages are
stored in Notion itself (Notion's file upload API), not on a third-party host.

## What it does

1. Renders each PDF page to a JPEG (150 DPI by default; large PDFs shrink a lot).
2. Uploads each image to the user's own Notion workspace.
3. Creates a new page in the user's Notion database (any database: its title
   property is detected automatically) or under a parent page.
4. Sets Status and Tags only if the database has properties with those names.
5. Adds a unique icon (DiceBear) and, if an Unsplash key is set, a cover photo.

## Setup (first run only)

1. Install dependencies if missing:
   ```bash
   pip install requests pypdfium2 pillow
   ```
   (`python-dotenv` is optional; with it, a `.env` file in the current folder is read.)

2. The user needs a Notion integration token:
   notion.so/profile/integrations → **New integration** → copy the **Internal Integration Secret**.

3. The user must share the target with the integration: open the database or page
   in Notion → **•••** → **Connections** → add the integration.

4. Set these environment variables (or put them in a `.env` file):

   | Variable | Required | Value |
   |---|---|---|
   | `NOTION_TOKEN` | yes | the integration secret |
   | `NOTION_DATABASE_ID` | one of these two | database ID or full database link |
   | `NOTION_PARENT_PAGE_ID` | one of these two | page ID or full page link |
   | `UNSPLASH_ACCESS_KEY` | no | for cover photos |

Ask the user to set the token themselves. Never print, log, or echo the token.

## Usage

```bash
python3 notion_pdf_import.py "/path/to/file.pdf"
```

Options:

| Option | What it does |
|---|---|
| `--title "Q1 Report"` | Page title (default: file name) |
| `--status "Reading"` | Sets the database's `Status` property, if it has one |
| `--tags "AI,Research"` | Sets the database's multi-select `Tags` property, if it has one |
| `--dpi 100` | Lower resolution for very long PDFs or small Notion upload limits |
| `--no-cover` / `--no-icon` | Skip the cover photo / icon |
| `--dry-run` | Only convert the PDF and report page count; nothing is sent |

Example:

```bash
python3 notion_pdf_import.py "~/Downloads/report.pdf" --title "Q1 Report" --status "Reading" --tags "Research"
```

The script prints the new Notion page link at the end; give it to the user.

## When something goes wrong

The script explains Notion errors in plain words. Most common:

- **404 / 403**: the database or page was not shared with the integration (Setup step 3).
- **401**: the token is wrong or revoked; make a new one.
- **413**: an image is over the user's Notion upload limit; retry with `--dpi 100`.

## Privacy

The PDF is processed on the user's machine. Images go only to the user's own
Notion workspace. The title is used to pick an icon (api.dicebear.com) and,
if enabled, a cover photo (api.unsplash.com). Nothing else leaves the machine.
