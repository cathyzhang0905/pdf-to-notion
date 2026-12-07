# pdf-to-notion

Import PDFs into Notion as **slideshow-style pages**: every PDF page becomes a full-width image you scroll through like a deck, and the PDF's text stays searchable.

Notion shows an uploaded PDF as a small embedded viewer you have to click into. This tool puts the pages themselves on the Notion page, so decks, papers and reports can be read right where your notes are, and look right in gallery views.

Works as a plain command-line tool, or as an **agent skill** for Claude Code, Codex, Cursor and other agents that read `SKILL.md`: just say "put this PDF in Notion".

## Features

- 🖼️ One Notion page per PDF, one full-width image per PDF page
- 🔎 The PDF's text goes into a collapsed toggle, so Notion search finds the page by its content
- 🗂️ Works with **any** Notion database (the title property is detected) or a plain page
- 🏷️ Fills Status, Tags and other simple properties (`--set "Source Type=Paper"`) when your database has them
- 📚 Whole folders, page ranges (`--pages 1-10`), password-protected PDFs
- 📎 Optionally attaches the original PDF file to the page
- 🎨 Decks get their first slide as the cover; optional Unsplash photo covers
- 🩺 `--check` verifies your setup and tells you exactly what to fix
- 🔐 Images are stored in your own Notion workspace. No third-party image host, no keys in code

## Quick start

### 1. Install

```bash
python3 -m pip install -r requirements.txt
```

### 2. Connect Notion

1. Go to notion.so/profile/integrations → **New integration** → copy the **Internal Integration Secret**.
2. Open the database (or page) that should receive PDFs → **•••** → **Connections** → add your integration.
3. Save your settings:

```bash
cp .env.example .env
```

| Setting | Required | Value |
|---|---|---|
| `NOTION_TOKEN` | ✅ | The integration secret |
| `NOTION_DATABASE_ID` | one of these two | Link or ID of your database |
| `NOTION_PARENT_PAGE_ID` | one of these two | Link or ID of a page |
| `UNSPLASH_ACCESS_KEY` | optional | For photo covers ([unsplash.com/developers](https://unsplash.com/developers)) |

Set only one of the two destination lines. Copied the link of the page your database sits on, instead of the database itself? That works too: if the page holds exactly one database, PDFs go into it; if it holds none, each PDF becomes a sub-page. Settings are read from environment variables first, then `~/.config/pdf-to-notion/config.env` (handy when you run the tool from anywhere), then the `.env` file next to the script. A `.env` in whatever folder you happen to be in is never read, so another project's settings can't send your PDF to the wrong workspace.

### 3. Check, then import

```bash
python3 notion_pdf_import.py --check
python3 notion_pdf_import.py "/path/to/file.pdf"
```

## Usage

```bash
python3 notion_pdf_import.py <pdf files or a folder> [options]
```

| Option | Description |
|---|---|
| `--to "<Notion link>"` | Save into this database or page instead of the default |
| `--title` | Page title (default: the file name). Single PDF only |
| `--status` | Fills the database's `Status` property |
| `--tags` | Comma-separated values for the `Tags` property |
| `--set "Name=Value"` | Fills another property (select, multi-select, status, text, URL, number, checkbox, date); repeatable |
| `--pages 1-10,15` | Import only these pages |
| `--attach-pdf` | Also attach the original PDF at the top of the page |
| `--password` | Open a password-protected PDF |
| `--no-text` | Leave out the searchable text section |
| `--cover` | `auto` (default), `first-page`, `unsplash`, `none` |
| `--icon` | Any emoji, `avatar` (generated avatar), or `none` |
| `--dpi` | Image resolution, default `150` (36–600) |
| `--dry-run` | Convert only and report; nothing is sent to Notion |
| `--check` | Verify the Notion setup and exit |

**Examples**

```bash
# A deck into your default database
python3 notion_pdf_import.py ~/Downloads/pitch-deck.pdf --title "Acme pitch deck" --status "Reading" --tags "Fundraising"

# A whole folder of papers into a specific database, original files attached
python3 notion_pdf_import.py ~/Downloads/papers/ --to "https://www.notion.so/..." --set "Source Type=Paper" --attach-pdf
```

Properties your database doesn't have are skipped with a warning; the import still succeeds.

## Use it as an agent skill

Install it with one command (works for Claude Code, Codex, Cursor and other agents):

```bash
npx skills add cathyzhang0905/pdf-to-notion
```

Or copy it by hand. For Claude Code:

```bash
git clone https://github.com/cathyzhang0905/pdf-to-notion.git
mkdir -p ~/.claude/skills/pdf-to-notion
cp pdf-to-notion/SKILL.md pdf-to-notion/notion_pdf_import.py pdf-to-notion/requirements.txt ~/.claude/skills/pdf-to-notion/
```

Then just say:

> "Put ~/Downloads/report.pdf in my Notion reading list, tagged Research"

## How it works

```
PDF
  └─ pypdfium2 → one JPEG per page (150 DPI, shrunk automatically to fit your workspace's upload limit)
       └─ Notion file upload API → stored in your own workspace
            └─ new page in your database: image blocks + a toggle with the PDF's text
```

## Good to know

- Free Notion workspaces accept files up to 5 MB each. Page images are far smaller than that; `--attach-pdf` skips the original file if it is over the limit.
- Scanned PDFs have no text layer, so there is nothing to make searchable. The pages still import.
- A 100-page PDF takes a few minutes: every page is uploaded separately.
- If an import is interrupted, the message tells you whether a half-made page exists and gives its link. Delete it in Notion before importing again.
- `--check` only reads. Your integration also needs the "Insert content" capability to import.

## Requirements

- Python 3.9+
- macOS / Linux / Windows
- A free Notion account

## License

MIT

---

## About the builder

Built by **Cathy** ([@cathyzhang0905](https://github.com/cathyzhang0905)) — AI-native PM. Senior PM at DiDi, pivoting to AI-native product roles. I build tools at the intersection of [agent oversight](https://github.com/cathyzhang0905/agent-cockpit) and [personal information processing](https://github.com/cathyzhang0905).

Interested in **agent collaboration / vertical agents / AI PM workflows / eval methodology**? Open an issue or reach me at [@cathyzhang0905](https://github.com/cathyzhang0905).
