# LeetCode CN to Anki CSV

Fetch LeetCode CN problem metadata, translated descriptions, official solutions, and optionally your latest Accepted submission into CSV rows that can be imported into Anki.

The CSV field order matches the common LeetCode-Anki card model:

```text
ID,Title,TitleSlug,Difficulty,Description,Tags,TagSlugs,Solution,Submission
```

The tool writes rows without a header by default, so Anki will not import the header as a card.

## Features

- Fetch multiple LeetCode CN problem IDs in one command.
- Use translated title/content when available.
- Render Markdown official solutions into HTML for Anki.
- Convert LeetCode/Anki LaTeX snippets into plain HTML code blocks by default, avoiding local LaTeX dependencies.
- Optionally include your latest Accepted submission code.
- Skip duplicate IDs by default, or update/replace existing rows when requested.

## Requirements

- Python 3.10+
- [uv](https://docs.astral.sh/uv/) recommended
- A LeetCode CN account cookie if you want to export `Submission`

## Install

Clone the repository and install dependencies with uv:

```bash
git clone git@github.com:WASIDJ/leetcode-to-anki-csv.git
cd leetcode-to-anki-csv
uv sync
```

## Usage

Export one or more problems:

```bash
uv run scripts/leetcode_to_anki_csv.py 525 724 1124 1314 238 1352
```

By default the tool appends rows to `tmp.csv` in the repository root.

Specify another output path:

```bash
uv run scripts/leetcode_to_anki_csv.py -o leetcode.csv 1 2 3
```

Export problem data and official solutions without reading submissions:

```bash
uv run scripts/leetcode_to_anki_csv.py --no-submission 1 2 3
```

Force duplicate rows:

```bash
uv run scripts/leetcode_to_anki_csv.py --force 1
```

Fill empty fields for existing IDs:

```bash
uv run scripts/leetcode_to_anki_csv.py --update-existing 76 3 42
```

Replace existing rows for matching IDs:

```bash
uv run scripts/leetcode_to_anki_csv.py --replace-existing 76 3 42
```

Preserve Anki native LaTeX markers instead of converting formulas to plain HTML:

```bash
uv run scripts/leetcode_to_anki_csv.py --anki-latex 1 3
```

## Cookie Configuration

`Submission` export requires an authenticated LeetCode CN cookie. Without a valid cookie, use `--no-submission`.

Recommended local config:

```bash
cp scripts/leetcode.local.example.json scripts/leetcode.local.json
chmod 600 scripts/leetcode.local.json
```

Then edit `scripts/leetcode.local.json`:

```json
{
  "cookie": "uuuserid=...; csrftoken=...; LEETCODE_SESSION=..."
}
```

The real `scripts/leetcode.local.json` file is ignored by git. Do not commit your cookie.

You can also pass credentials temporarily:

```bash
LEETCODE_COOKIE='your cookie string' uv run scripts/leetcode_to_anki_csv.py 1 2 3
uv run scripts/leetcode_to_anki_csv.py --cookie-file /path/to/cookie.txt 1 2 3
uv run scripts/leetcode_to_anki_csv.py --curl-file /path/to/leetcode.curl 1 2 3
```

`--curl-file` accepts a saved curl command and extracts the `Cookie` header.

To refresh the local cookie through an opened browser:

```bash
uv run scripts/leetcode_to_anki_csv.py --save-browser-cookie 1
```

Log in to LeetCode CN in the browser, then return to the terminal and press Enter.

## Anki Import

In Anki, import the generated CSV and map fields in this order:

```text
ID
Title
TitleSlug
Difficulty
Description
Tags
TagSlugs
Solution
Submission
```

`Description`, `Solution`, and `Submission` contain HTML. Enable HTML interpretation in the Anki import settings if needed.

## Troubleshooting

- `题号必须是数字。`: one of the arguments is not a numeric problem ID.
- `找不到题号 ...`: the problem ID was not found in the LeetCode CN problem set.
- `... 是会员题，没有会员或权限不足无法访问。`: the problem is premium-only or the cookie lacks access.
- `登录态无效或权限不足`: the cookie is expired, missing, or incomplete.
- `无法确认 LeetCode 登录态`: LeetCode CN rejected the current cookie or returned an anti-bot page. Refresh the cookie or use `--no-submission`.

## Notes

This project talks to LeetCode CN's GraphQL endpoints using your local session cookie. Respect LeetCode's terms and rate limits. The tool is intended for personal study workflows and Anki import automation.
