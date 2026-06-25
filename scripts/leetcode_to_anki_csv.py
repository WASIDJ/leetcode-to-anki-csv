#!/usr/bin/env python3
import argparse
import csv
import html
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from DrissionPage import ChromiumOptions, ChromiumPage, SessionOptions, SessionPage
from markdown import markdown


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "tmp.csv"
DEFAULT_CONFIG_FILE = ROOT / "scripts" / "leetcode.local.json"
DEFAULT_COOKIE_FILE = ROOT / "scripts" / ".leetcode_cookie"
DEFAULT_CURL_FILE = ROOT / "scripts" / "leetcode.curl.local"
GRAPHQL_URL = "https://leetcode.cn/graphql/"
PROBLEMSET_URL = "https://leetcode.cn/problemset/"
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64; rv:148.0) "
        "Gecko/20100101 Firefox/148.0"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    "Content-Type": "application/json",
    "Origin": "https://leetcode.cn",
    "Referer": PROBLEMSET_URL,
}

CSV_FIELDS = [
    "ID",
    "Title",
    "TitleSlug",
    "Difficulty",
    "Description",
    "Tags",
    "TagSlugs",
    "Solution",
    "Submission",
]


class LeetCodeError(RuntimeError):
    pass


def normalize_cookie(cookie: str | None) -> str | None:
    if not cookie:
        return None
    cookie = cookie.strip()
    if not cookie:
        return None
    if cookie.lower().startswith("cookie:"):
        cookie = cookie.split(":", 1)[1].strip()
    if cookie.startswith("'") and cookie.endswith("'"):
        cookie = cookie[1:-1].strip()
    if cookie.startswith('"') and cookie.endswith('"'):
        cookie = cookie[1:-1].strip()
    return cookie


def cookie_from_curl(text: str) -> str | None:
    match = re.search(r"-H\s+(['\"])Cookie:\s*(.*?)\1", text, flags=re.S)
    if match:
        return normalize_cookie(match.group(2).replace("\\\n", " "))
    match = re.search(r"--cookie\s+(['\"])(.*?)\1", text, flags=re.S)
    if match:
        return normalize_cookie(match.group(2).replace("\\\n", " "))
    return normalize_cookie(text)


def cookie_from_config(path: Path) -> str | None:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise LeetCodeError(f"{path} 必须是 JSON object。")
    if data.get("cookie"):
        return normalize_cookie(str(data["cookie"]))
    if data.get("curl"):
        return cookie_from_curl(str(data["curl"]))
    if data.get("cookie_file"):
        cookie_file = Path(str(data["cookie_file"])).expanduser()
        if not cookie_file.is_absolute():
            cookie_file = ROOT / cookie_file
        return normalize_cookie(cookie_file.read_text(encoding="utf-8"))
    return None


def save_cookie_config(cookie: str) -> None:
    DEFAULT_CONFIG_FILE.write_text(
        json.dumps({"cookie": cookie}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.chmod(DEFAULT_CONFIG_FILE, 0o600)


def read_cookie(args: argparse.Namespace) -> str | None:
    if args.cookie:
        return normalize_cookie(args.cookie)
    if args.cookie_file:
        return normalize_cookie(args.cookie_file.read_text(encoding="utf-8"))
    if args.curl_file:
        return cookie_from_curl(args.curl_file.read_text(encoding="utf-8"))
    if DEFAULT_CONFIG_FILE.exists():
        return cookie_from_config(DEFAULT_CONFIG_FILE)
    if DEFAULT_COOKIE_FILE.exists():
        return normalize_cookie(DEFAULT_COOKIE_FILE.read_text(encoding="utf-8"))
    if DEFAULT_CURL_FILE.exists():
        return cookie_from_curl(DEFAULT_CURL_FILE.read_text(encoding="utf-8"))
    return normalize_cookie(os.environ.get("LEETCODE_COOKIE"))


def save_browser_cookie(timeout: int) -> None:
    options = ChromiumOptions().auto_port()
    page = ChromiumPage(options)
    try:
        page.get("https://leetcode.cn/problemset/")
        print("请在打开的浏览器中登录 LeetCode CN。登录完成后回到终端按 Enter。")
        input()
        page.get("https://leetcode.cn/problemset/")
        cookies = page.cookies(all_domains=False, all_info=True)
        parts = []
        for item in cookies:
            domain = item.get("domain", "")
            name = item.get("name")
            value = item.get("value", "")
            if name and "leetcode.cn" in domain:
                parts.append(f"{name}={value}")
        cookie = "; ".join(parts)
        if "LEETCODE_SESSION=" not in cookie:
            raise LeetCodeError("浏览器 Cookie 中没有 LEETCODE_SESSION，请确认已经登录 leetcode.cn。")
        save_cookie_config(cookie)
    finally:
        page.quit()

    page_session = build_page(cookie, timeout)
    status = get_user_status(page_session)
    if not status.get("isSignedIn"):
        raise LeetCodeError("保存后的 Cookie 仍未被 LeetCode 识别为登录态。")
    print(f"saved {DEFAULT_CONFIG_FILE} for user {status.get('username') or status.get('userSlug')}")


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    text = re.sub(r"</(p|div|li|h[1-6]|pre|table|tr)>", "\n", value, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"<li[^>]*>", "- ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ")
    lines = [line.rstrip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line.strip()).strip()


def math_to_plain_text(body: str) -> str:
    replacements = {
        r"\lt": "<",
        r"\gt": ">",
        r"\leq": "<=",
        r"\le": "<=",
        r"\geq": ">=",
        r"\ge": ">=",
        r"\neq": "!=",
        r"\ne": "!=",
        r"\cdot": "*",
        r"\times": "*",
        r"\ldots": "...",
        r"\cdots": "...",
        r"\dots": "...",
        r"\in": "in",
        r"\Sigma": "Sigma",
        r"\sum\limits": "sum",
        r"\sum": "sum",
        r"\min": "min",
        r"\max": "max",
        r"\left": "",
        r"\right": "",
        r"\,": " ",
        r"\ ": " ",
        "，": ",",
        "。": ".",
        "：": ":",
        "；": ";",
        "（": "(",
        "）": ")",
        "【": "[",
        "】": "]",
    }
    body = body.strip()
    for src, dst in replacements.items():
        body = body.replace(src, dst)
    for command in ("textit", "text", "mathrm", "operatorname"):
        body = re.sub(rf"\\{command}\{{([^{{}}]*)\}}", r"\1", body)
    body = re.sub(r"\\rm\s+", "", body)
    body = re.sub(r"\\begin\{aligned\}", "", body)
    body = re.sub(r"\\end\{aligned\}", "", body)
    body = body.replace(r"\\", "\n")
    body = re.sub(r"\\([_{}[\]()])", r"\1", body)
    body = re.sub(r"\\([A-Za-z]+)", r"\1", body)
    body = re.sub(r"[ \t]+", " ", body)
    body = re.sub(r"\n\s+", "\n", body)
    return body.strip()


def anki_latex_to_plain_html(value: str | None) -> str:
    if not value:
        return ""

    def inline_code(match: re.Match[str]) -> str:
        body = math_to_plain_text(match.group(1))
        return f"<code>{html.escape(body)}</code>" if body else ""

    def display_code(match: re.Match[str]) -> str:
        body = math_to_plain_text(match.group(1))
        return f"<pre><code>{html.escape(body)}</code></pre>" if body else ""

    value = re.sub(r"\[\$\$\](.*?)\[/\$\$\]", display_code, value, flags=re.S)
    value = re.sub(r"\[\$\](.*?)\[/\$\]", inline_code, value, flags=re.S)
    return value


def markdown_to_anki_html(content: str | None, use_anki_latex: bool = False) -> str:
    if not content:
        return ""

    def normalize_math(body: str) -> str:
        if not use_anki_latex:
            return math_to_plain_text(body)
        replacements = {
            r"\lt": "<",
            r"\gt": ">",
            "，": ",",
            "。": ".",
            "：": ":",
            "；": ";",
            "（": "(",
            "）": ")",
            "【": "[",
            "】": "]",
        }
        for src, dst in replacements.items():
            body = body.replace(src, dst)
        return body

    def wrap_math(match: re.Match[str], display: bool) -> str:
        body = normalize_math(match.group(1).strip())
        if not use_anki_latex:
            escaped = html.escape(body)
            if display:
                return f"<pre><code>{escaped}</code></pre>"
            return f"<code>{escaped}</code>"
        if display:
            return f"[$$]{body}[/$$]"
        return f"[$]{body}[/$]"

    math_placeholders: dict[str, str] = {}

    def stash_math(value: str) -> str:
        key = f"LCMATH{len(math_placeholders)}TOKEN"
        math_placeholders[key] = value
        return key

    def restore_math(text: str) -> str:
        for key, value in math_placeholders.items():
            text = text.replace(key, value)
        return text

    def replace_math(part: str) -> str:
        part = re.sub(
            pattern=r"(?<!\\)\$\$(.+?)(?<!\\)\$\$",
            repl=lambda m: stash_math(wrap_math(m, True)),
            string=part,
            flags=re.S,
        )
        part = re.sub(
            pattern=r"(?<!\\)\$(?!\$)(.+?)(?<!\\)\$",
            repl=lambda m: stash_math(wrap_math(m, False)),
            string=part,
            flags=re.S,
        )
        return part

    parts = re.split(r"(```.*?```)", content, flags=re.S)
    content = "".join(part if index % 2 == 1 else replace_math(part) for index, part in enumerate(parts))
    content = re.sub(pattern=r"<(!\[.*?\]\(.*?\))>", repl=r"\1", string=content)
    content = re.sub(pattern=r"(```\w*)", repl=r"\n\1", string=content)
    content = re.sub(pattern=r"(\w*```)", repl=r"\1\n", string=content)
    rendered = markdown(content, extensions=["mdx_math", "toc", "fenced_code", "tables"])
    return restore_math(rendered)


def code_to_anki_html(source: str | None, language: str | None) -> str:
    if not source:
        return ""
    return markdown(f"```{language or ''}\n{source.rstrip()}\n```", extensions=["fenced_code"])


def one_line(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def build_page(cookie: str | None, timeout: int) -> SessionPage:
    options = SessionOptions()
    options.set_timeout(timeout)
    page = SessionPage(session_or_options=options)
    page._leetcode_cookie = cookie
    return page


def extract_cookie(cookie: str, name: str) -> str | None:
    for part in cookie.split(";"):
        key, _, value = part.strip().partition("=")
        if key == name:
            return value
    return None


def response_title(text: str) -> str:
    match = re.search(r"<title[^>]*>(.*?)</title>", text, flags=re.I | re.S)
    return one_line(html.unescape(match.group(1))) if match else ""


def graphql(page: SessionPage, operation: str, query: str, variables: dict[str, Any]) -> dict[str, Any]:
    headers = dict(REQUEST_HEADERS)
    cookie = getattr(page, "_leetcode_cookie", None)
    if cookie:
        headers["Cookie"] = cookie
        csrf = extract_cookie(cookie, "csrftoken")
        if csrf:
            headers["x-csrftoken"] = csrf

    last_status = None
    last_text = ""
    for attempt in range(3):
        page.post(
            GRAPHQL_URL,
            headers=headers,
            json={"operationName": operation, "query": query, "variables": variables},
            retry=1,
            interval=1,
        )
        if page.response is None:
            if attempt < 2:
                time.sleep(1 + attempt)
                continue
            raise LeetCodeError("请求 LeetCode GraphQL 失败：网络不可用或服务器无响应。")

        last_status = getattr(page.response, "status_code", None)
        last_text = page.response.text or ""
        try:
            payload = page.response.json()
            break
        except Exception:
            if attempt < 2 and (
                last_status in (403, 429, 500, 502, 503, 504)
                or "Just a moment" in last_text
                or "Cloudflare" in last_text
                or "<html" in last_text[:200].lower()
            ):
                time.sleep(1 + attempt)
                continue
            title = response_title(last_text)
            if last_status in (401, 403):
                raise LeetCodeError(
                    f"LeetCode 返回 HTTP {last_status}"
                    + (f"（{title}）" if title else "")
                    + "，可能是风控或本地 scripts/leetcode.local.json 登录态失效。"
                )
            if last_status and last_status >= 400:
                raise LeetCodeError(f"LeetCode GraphQL 返回 HTTP {last_status}" + (f"（{title}）" if title else "") + "。")
            raise LeetCodeError("LeetCode 返回的不是 JSON" + (f"（{title}）" if title else "") + "，可能是风控或页面临时异常。")
    else:
        raise LeetCodeError("LeetCode GraphQL 连续返回非 JSON 响应。")

    status = last_status
    try:
        payload
    except UnboundLocalError as exc:
        if status in (401, 403):
            raise LeetCodeError("登录态无效或权限不足：请更新 scripts/leetcode.local.json。") from exc
        if status and status >= 400:
            raise LeetCodeError(f"LeetCode GraphQL 返回 HTTP {status}。") from exc
        raise LeetCodeError("LeetCode 返回的不是 JSON，可能被风控或页面临时异常。") from exc

    errors = payload.get("errors") or []
    if errors:
        message = "; ".join(one_line(item.get("message")) for item in errors if item.get("message"))
        raise LeetCodeError(message or "LeetCode GraphQL 返回未知错误。")
    if status in (401, 403):
        raise LeetCodeError("登录态无效或权限不足：请更新 scripts/leetcode.local.json。")
    if status and status >= 400:
        raise LeetCodeError(f"LeetCode GraphQL 返回 HTTP {status}。")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise LeetCodeError("LeetCode GraphQL 响应缺少 data 字段。")
    return data


def get_problem_by_id(page: SessionPage, frontend_id: str) -> dict[str, Any]:
    query = """
    query problemsetQuestionList($categorySlug: String, $limit: Int, $skip: Int, $filters: QuestionListFilterInput) {
      problemsetQuestionList(categorySlug: $categorySlug, limit: $limit, skip: $skip, filters: $filters) {
        questions {
          frontendQuestionId
          title
          titleCn
          titleSlug
          difficulty
          paidOnly
          topicTags {
            name
            slug
            nameTranslated
          }
        }
      }
    }
    """
    def fetch(skip: int, limit: int) -> list[dict[str, Any]]:
        data = graphql(
            page,
            "problemsetQuestionList",
            query,
            {"categorySlug": "", "skip": skip, "limit": limit, "filters": {}},
        )
        return (((data.get("problemsetQuestionList") or {}).get("questions")) or [])

    target = int(frontend_id)
    offsets = [max(0, target - 5), max(0, target - 1), max(0, target - 20), 0]
    checked: set[int] = set()
    for offset in offsets:
        if offset in checked:
            continue
        checked.add(offset)
        questions = fetch(offset, 50)
        question = next((item for item in questions if str(item.get("frontendQuestionId")) == frontend_id), None)
        if question:
            return question

    for offset in range(0, 5000, 100):
        if offset in checked:
            continue
        questions = fetch(offset, 100)
        if not questions:
            break
        question = next((item for item in questions if str(item.get("frontendQuestionId")) == frontend_id), None)
        if question:
            return question
    raise LeetCodeError(f"找不到题号 {frontend_id}。")


def get_question_detail(page: SessionPage, title_slug: str) -> dict[str, Any]:
    query = """
    query questionData($titleSlug: String!) {
      question(titleSlug: $titleSlug) {
        questionId
        questionFrontendId
        title
        translatedTitle
        titleSlug
        difficulty
        isPaidOnly
        content
        translatedContent
        topicTags {
          name
          slug
        }
        solution {
          content
        }
      }
    }
    """
    data = graphql(page, "questionData", query, {"titleSlug": title_slug})
    question = data.get("question")
    if not question:
        raise LeetCodeError(f"无法读取题目详情：{title_slug}。")
    if question.get("isPaidOnly"):
        raise LeetCodeError(f"{question.get('questionFrontendId', title_slug)} 是会员题，没有会员或权限不足无法访问。")
    return question


def get_official_solution(page: SessionPage, title_slug: str) -> str:
    meta_query = """
    query questionSolutionOfficialArticle($questionSlug: String!) {
      questionSolutionOfficialArticle(questionSlug: $questionSlug) {
        solutionSlug
        solutionTopicId
      }
    }
    """
    article_query = """
    query discussTopic($slug: String) {
      solutionArticle(slug: $slug, orderBy: DEFAULT) {
        title
        content
        canSee
        byLeetcode
        slug
      }
    }
    """
    try:
        meta = graphql(
            page,
            "questionSolutionOfficialArticle",
            meta_query,
            {"questionSlug": title_slug},
        )
        solution_slug = (meta.get("questionSolutionOfficialArticle") or {}).get("solutionSlug")
        if not solution_slug:
            return ""
        article = graphql(page, "discussTopic", article_query, {"slug": solution_slug})
    except LeetCodeError:
        return ""

    solution_article = article.get("solutionArticle") or {}
    if solution_article.get("canSee") is False:
        return "[官方题解需要会员或当前登录态无权限访问]"
    return (solution_article.get("content") or "").strip()


def get_latest_accepted_submission(page: SessionPage, title_slug: str) -> str:
    query = """
    query submissionList($offset: Int!, $limit: Int!, $lastKey: String, $questionSlug: String!) {
      submissionList(offset: $offset, limit: $limit, lastKey: $lastKey, questionSlug: $questionSlug) {
        submissions {
          id
          statusDisplay
          lang
          timestamp
        }
      }
    }
    """
    try:
        data = graphql(
            page,
            "submissionList",
            query,
            {"offset": 0, "limit": 20, "lastKey": None, "questionSlug": title_slug},
        )
    except LeetCodeError as exc:
        message = str(exc).lower()
        if "not authenticated" in message or "login" in message or "permission" in message:
            raise LeetCodeError("未登录或登录态失效，无法读取提交记录。") from exc
        raise LeetCodeError(f"无法读取提交列表：{exc}") from exc

    submissions = ((data.get("submissionList") or {}).get("submissions")) or []
    accepted = next((item for item in submissions if item.get("statusDisplay") == "Accepted"), None)
    if not accepted:
        raise LeetCodeError(f"{title_slug} 没有读取到 Accepted 提交；请确认当前账号做过此题且 Cookie 有效。")
    submission_id = str(accepted.get("id") or "")
    if not submission_id:
        raise LeetCodeError(f"{title_slug} 的 Accepted 提交缺少 submission id。")
    code = get_submission_code(page, submission_id)
    if not code:
        raise LeetCodeError(f"{title_slug} 找到 Accepted 提交 {submission_id}，但无法读取提交代码。")
    lang = accepted.get("lang") or ""
    return code_to_anki_html(code, lang)


def get_submission_code(page: SessionPage, submission_id: str) -> str:
    query = """
    query submissionDetails($submissionId: ID!) {
      submissionDetail(submissionId: $submissionId) {
        code
        statusDisplay
      }
    }
    """
    try:
        data = graphql(page, "submissionDetails", query, {"submissionId": submission_id})
    except LeetCodeError:
        return ""
    details = data.get("submissionDetail") or {}
    if details.get("statusDisplay") and details.get("statusDisplay") != "Accepted":
        return ""
    return details.get("code") or ""


def get_user_status(page: SessionPage) -> dict[str, Any]:
    query = """
    query globalData {
      userStatus {
        isSignedIn
        username
        userSlug
        isPremium
      }
    }
    """
    return graphql(page, "globalData", query, {}).get("userStatus") or {}


def make_row(
    page: SessionPage,
    frontend_id: str,
    include_submission: bool,
    use_anki_latex: bool,
) -> dict[str, str]:
    problem = get_problem_by_id(page, frontend_id)
    if problem.get("paidOnly"):
        raise LeetCodeError(f"{frontend_id} 是会员题，没有会员或权限不足无法访问。")

    question = get_question_detail(page, problem["titleSlug"])
    tags = problem.get("topicTags") or question.get("topicTags") or []
    tag_names = [item.get("nameTranslated") or item.get("name") or "" for item in tags]
    tag_slugs = [item.get("slug") or "" for item in tags]

    solution = ""
    solution_info = question.get("solution") or {}
    solution = html_to_text(solution_info.get("content"))
    if not solution:
        solution = get_official_solution(page, question.get("titleSlug") or problem["titleSlug"])
    solution = markdown_to_anki_html(solution, use_anki_latex=use_anki_latex)

    return {
        "ID": str(question.get("questionFrontendId") or frontend_id),
        "Title": (
            question.get("translatedTitle")
            or problem.get("titleCn")
            or question.get("title")
            or problem.get("title")
            or ""
        ),
        "TitleSlug": question.get("titleSlug") or problem.get("titleSlug") or "",
        "Difficulty": question.get("difficulty") or problem.get("difficulty") or "",
        "Tags": ";".join(filter(None, tag_names)),
        "TagSlugs": ";".join(filter(None, tag_slugs)),
        "Description": question.get("translatedContent") or question.get("content") or "",
        "Solution": solution,
        "Submission": (
            get_latest_accepted_submission(page, question.get("titleSlug") or problem["titleSlug"])
            if include_submission
            else ""
        ),
    }


def existing_ids(path: Path) -> set[str]:
    if not path.exists() or path.stat().st_size == 0:
        return set()
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        first_line = fh.readline()
        fh.seek(0)
        if first_line.strip().split(",") == CSV_FIELDS:
            reader = csv.DictReader(fh)
        else:
            reader = csv.DictReader(fh, fieldnames=CSV_FIELDS)
        return {row.get("ID", "").strip() for row in reader if row.get("ID")}


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        first_line = fh.readline()
        fh.seek(0)
        if first_line.strip().split(",") == CSV_FIELDS:
            return list(csv.DictReader(fh))
        return list(csv.DictReader(fh, fieldnames=CSV_FIELDS))


def write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in CSV_FIELDS})


def sanitize_rows(rows: list[dict[str, str]]) -> int:
    changed = 0
    for row in rows:
        for field in ("Description", "Solution", "Submission"):
            original = row.get(field, "")
            sanitized = anki_latex_to_plain_html(original)
            if sanitized != original:
                row[field] = sanitized
                changed += 1
    return changed


def sanitize_output_file(path: Path) -> int:
    if not path.exists() or path.stat().st_size == 0:
        return 0
    rows = read_rows(path)
    changed = sanitize_rows(rows)
    if changed:
        write_rows(path, rows)
    return changed


def append_rows(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        for row in rows:
            writer.writerow(row)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch LeetCode CN problems and append Anki CSV rows.",
    )
    parser.add_argument("ids", nargs="+", help="题号，支持多个，例如：1 2 33 44 52")
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_OUTPUT, help="CSV 输出路径，默认 tmp.csv")
    parser.add_argument("--cookie", help="LeetCode Cookie；默认读取本地固定 Cookie 文件或 LEETCODE_COOKIE 环境变量")
    parser.add_argument("--cookie-file", type=Path, help="从文件读取 LeetCode Cookie，文件内容只放 Cookie")
    parser.add_argument("--curl-file", type=Path, help="从保存的完整 curl 命令里解析 Cookie")
    parser.add_argument("--timeout", type=int, default=20, help="请求超时时间，默认 20 秒")
    parser.add_argument("--force", action="store_true", help="即使 CSV 中已存在同 ID 也继续追加")
    parser.add_argument("--update-existing", action="store_true", help="更新 CSV 中已有 ID 的空字段，不追加重复行")
    parser.add_argument("--replace-existing", action="store_true", help="替换 CSV 中已有 ID 的整行，不追加重复行")
    parser.add_argument("--no-submission", action="store_true", help="不读取最近 Accepted 提交代码")
    parser.add_argument("--anki-latex", action="store_true", help="保留 Anki 原生 LaTeX 简写；默认转成普通 HTML，避免依赖本机 LaTeX")
    parser.add_argument("--save-browser-cookie", action="store_true", help="打开浏览器登录，并保存 Cookie 到 scripts/leetcode.local.json")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.save_browser_cookie:
        try:
            save_browser_cookie(args.timeout)
        except LeetCodeError as exc:
            print(f"failed: {exc}", file=sys.stderr)
            return 1
        return 0

    cookie = read_cookie(args)
    if not cookie and not args.no_submission:
        print("warning: 未提供 LeetCode Cookie，Submission 通常会为空。", file=sys.stderr)
    if not args.anki_latex:
        sanitized = sanitize_output_file(args.output)
        if sanitized:
            print(f"sanitized {sanitized} existing field(s) in {args.output}: converted Anki LaTeX to plain HTML.")
    page = build_page(cookie, args.timeout)
    if not args.no_submission:
        try:
            status = get_user_status(page)
        except LeetCodeError as exc:
            print(f"failed: 无法确认 LeetCode 登录态：{exc}", file=sys.stderr)
            return 1
        if not status.get("isSignedIn"):
            print(
                "failed: 当前 scripts/leetcode.local.json 没有被 LeetCode 识别为登录态，"
                "无法读取 Submission。请更新 cookie，或加 --no-submission 只导出题目和官方题解。",
                file=sys.stderr,
            )
            return 1
    existing_rows = read_rows(args.output) if args.update_existing or args.replace_existing else []
    existing_by_id = {
        row.get("ID", "").strip(): index
        for index, row in enumerate(existing_rows)
        if row.get("ID", "").strip()
    }
    seen = set() if args.force or args.update_existing or args.replace_existing else existing_ids(args.output)

    rows: list[dict[str, str]] = []
    updated = 0
    failures: list[tuple[str, str]] = []
    for frontend_id in args.ids:
        frontend_id = frontend_id.strip()
        if not frontend_id:
            continue
        if not frontend_id.isdigit():
            failures.append((frontend_id, "题号必须是数字。"))
            continue
        if frontend_id in seen and not args.update_existing:
            print(f"skip {frontend_id}: CSV 中已存在，使用 --force 可重复追加。")
            continue
        try:
            row = make_row(
                page,
                frontend_id,
                include_submission=not args.no_submission,
                use_anki_latex=args.anki_latex,
            )
            if args.replace_existing and row["ID"] in existing_by_id:
                existing_rows[existing_by_id[row["ID"]]] = row
                updated += 1
                print(f"replaced {row['ID']}: {row['Title']} ({row['Difficulty']})")
            elif args.update_existing and row["ID"] in existing_by_id:
                current = existing_rows[existing_by_id[row["ID"]]]
                changed_fields: list[str] = []
                for field in CSV_FIELDS:
                    if not current.get(field) and row.get(field):
                        current[field] = row[field]
                        changed_fields.append(field)
                if changed_fields:
                    updated += 1
                    print(f"updated {row['ID']}: {', '.join(changed_fields)}")
                else:
                    print(f"unchanged {row['ID']}: 没有可填充的空字段。")
            else:
                rows.append(row)
                print(f"ok {row['ID']}: {row['Title']} ({row['Difficulty']})")
            seen.add(row["ID"])
        except LeetCodeError as exc:
            failures.append((frontend_id, str(exc)))
        except Exception as exc:
            failures.append((frontend_id, f"未知错误：{exc}"))

    if (args.update_existing or args.replace_existing) and updated:
        write_rows(args.output, existing_rows)
        action = "replaced" if args.replace_existing else "updated"
        print(f"{action} {updated} existing row(s) in {args.output}")
    if rows:
        append_rows(args.output, rows)
        print(f"wrote {len(rows)} row(s) to {args.output}")
    if failures:
        print("failed:", file=sys.stderr)
        for frontend_id, reason in failures:
            print(f"  {frontend_id}: {reason}", file=sys.stderr)
        return 1 if not rows else 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
