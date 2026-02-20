from pathlib import Path
import re
from typing import Dict, List, Optional
from datetime import datetime
import time
import os


from playwright.sync_api import sync_playwright, TimeoutError as PWTimeoutError
from playwright.sync_api import Page

LOGIN_URL = "https://n9.manageamerica.com/Account/LogOn?ReturnUrl=%2f"

SECRETS_PATH = Path("secrets.txt")
STORAGE_STATE_PATH = Path("storage_state.json")
ARTIFACTS_DIR = Path("artifacts")

HEADLESS = False
DEFAULT_TIMEOUT_MS = 60_000
SLOWMO_MS = 50


def log(msg: str):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def read_secrets(path: Path) -> tuple[str, str]:
    lines = [l.strip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    if len(lines) < 2:
        raise ValueError("secrets.txt must have username on line 1 and password on line 2.")
    return lines[0], lines[1]


def dump_debug_artifacts(page, label: str):
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (ARTIFACTS_DIR / f"{stamp}_{label}.png").parent.mkdir(parents=True, exist_ok=True)

    png_path = ARTIFACTS_DIR / f"{stamp}_{label}.png"
    html_path = ARTIFACTS_DIR / f"{stamp}_{label}.html"

    try:
        page.screenshot(path=str(png_path), full_page=True)
        log(f"🖼️  Saved screenshot: {png_path}")
    except Exception as e:
        log(f"⚠️ Could not take screenshot: {e}")

    try:
        html_path.write_text(page.content(), encoding="utf-8")
        log(f"📄 Saved HTML: {html_path}")
    except Exception as e:
        log(f"⚠️ Could not save HTML: {e}")


def login(page, username: str, password: str):
    log(f"🌐 Navigating to {LOGIN_URL}")
    page.goto(LOGIN_URL, wait_until="domcontentloaded")
    log(f"📍 Landed on: {page.url}")

    user = page.locator("#userName")
    pw = page.locator("#password")
    btn = page.locator("#LoginButton")  # ✅ from your HTML

    try:
        log("⏳ Waiting for login fields…")
        user.wait_for(state="visible", timeout=DEFAULT_TIMEOUT_MS)
        pw.wait_for(state="visible", timeout=DEFAULT_TIMEOUT_MS)
        btn.wait_for(state="visible", timeout=DEFAULT_TIMEOUT_MS)
    except Exception as e:
        dump_debug_artifacts(page, "login_elements_not_found")
        raise RuntimeError(f"Login elements not found/visible: {e}")

    log("⌨️ Typing username…")
    user.click()
    page.keyboard.type(username, delay=20)

    log("⌨️ Typing password…")
    pw.click()
    page.keyboard.type(password, delay=20)

    log("🖱️ Clicking LOG IN (#LoginButton)…")
    try:
        # Wait for navigation that happens from a form submit
        with page.expect_navigation(wait_until="domcontentloaded", timeout=30_000):
            btn.click()
    except PWTimeoutError:
        # Not all apps trigger a full navigation; capture state for debugging
        log("⚠️ No navigation detected after clicking login (could be SPA or login error).")
        dump_debug_artifacts(page, "no_navigation_after_login")

    # Detect obvious login error panel if it becomes visible (you had ErrorPanel in HTML)
    error_panel = page.locator("#ErrorPanel")
    if error_panel.count() > 0:
        try:
            if error_panel.is_visible():
                msg = error_panel.inner_text().strip()
                if msg:
                    log(f"❌ Login error displayed: {msg}")
        except Exception:
            pass

    log("🧍 If you’re logged in / any prompts appeared, handle them, then click Resume.")
    page.pause()




def goto_notice_center(page):
    url = "https://n9.manageamerica.com/NoticeCenter/home"
    log(f"🌐 Navigating directly to Notice Center: {url}")
    page.goto(url, wait_until="domcontentloaded")
    log(f"✅ Arrived at: {page.url}")



def goto_notice_history(page):
    url = "https://n9.manageamerica.com/NoticeCenter/history"
    log(f"🌐 Navigating to Notice History: {url}")

    page.goto(url, wait_until="domcontentloaded")

    log(f"✅ Arrived at: {page.url}")

    # Optional: sanity check you didn't get bounced to login
    if "LogOn" in page.url:
        raise RuntimeError("❌ Session not authenticated — redirected to login.")


def set_custom_date_range(page, start_date="01/01/2019", end_date="02/19/2026"):
    log(f"📅 Setting date range to Custom: {start_date} -> {end_date}")

    # 1) Select "Custom" from the Date Range dropdown
    # Safer to target by the label "Date Range" area than by class.
    # We’ll find the select that contains an option named "Custom".
    date_range_select = page.locator('select', has=page.locator('option', has_text=re.compile(r"^custom$", re.I))).first

    date_range_select.wait_for(state="visible", timeout=30_000)
    date_range_select.scroll_into_view_if_needed()

    # Select by visible label
    date_range_select.select_option(value="Custom")

    # 2) Wait for custom date inputs row to appear
    custom_row = page.locator("#customDateRange")
    custom_row.wait_for(state="visible", timeout=30_000)

    # 3) Fill the From and To fields (they are plain text inputs)
    from_input = custom_row.locator('input[name="dpfrom"]').first
    to_input = custom_row.locator('input[name="dpto"]').first

    from_input.wait_for(state="visible", timeout=30_000)
    to_input.wait_for(state="visible", timeout=30_000)

    # Clear + set value directly on the element (does not depend on focus)
    from_input.fill(start_date)
    from_input.dispatch_event("input")
    from_input.dispatch_event("change")

    to_input.fill(end_date)
    to_input.dispatch_event("input")
    to_input.dispatch_event("change")

    # blur to commit
    to_input.press("Tab")

    log("✅ Custom date range set (fields filled).")


def set_status_accepted(page):
    log("🔎 Setting Status to Accepted...")

    # Find the Status dropdown by its options
    status_select = page.locator(
        'select',
        has=page.locator('option', has_text=re.compile(r"^accepted$", re.I))
    ).first

    status_select.wait_for(state="visible", timeout=30_000)
    status_select.scroll_into_view_if_needed()

    # Select by value (more reliable than label)
    status_select.select_option(value="1")

    # Trigger Angular change detection
    status_select.dispatch_event("change")

    log("✅ Status set to Accepted.")


def get_property_list(page):
    log("🏘️ Gathering property list...")

    # Locate the Property dropdown specifically
    property_select = page.locator(
        'label:has-text("Property")'
    ).locator("xpath=..").locator("select")

    property_select.wait_for(state="visible", timeout=30_000)

    # Get all options
    options = property_select.locator("option").all()

    properties = []

    for opt in options:
        text = opt.inner_text().strip()
        value = opt.get_attribute("value")

        # Skip the generic "All"
        if text.lower() == "all":
            continue

        properties.append({
            "label": text,
            "value": value
        })

    log(f"✅ Found {len(properties)} properties.")

    return properties



def _first_row_signature(tbody) -> str:
    """
    Returns a signature that changes when results change.
    """
    try:
        row_count = tbody.locator("tr").count()
        first_text = tbody.locator("tr").first.inner_text(timeout=500).strip() if row_count else ""
        return f"{row_count}|{first_text[:80]}"
    except Exception:
        return "0|"

def wait_for_results_settle(page, tbody, timeout_ms: int = 30_000, stable_ms: int = 900):
    """
    Waits until results are *stable* after clicking GO or paginator.
    Stable means:
      - either we have >=1 rows, OR we see "No records found"
      - AND the table signature stops changing for stable_ms
    """
    start = time.time()
    deadline = start + (timeout_ms / 1000.0)

    last_sig = None
    last_change = time.time()

    while time.time() < deadline:
        # Detect "no records"
        no_records = page.locator("text=No records found").count() > 0

        # Detect rows
        row_count = tbody.locator("tr").count()

        # Must have *some* terminal-ish state
        if row_count == 0 and not no_records:
            page.wait_for_timeout(150)
            continue

        sig = _first_row_signature(tbody)

        if sig != last_sig:
            last_sig = sig
            last_change = time.time()
            page.wait_for_timeout(150)
            continue

        # Signature hasn't changed — if stable long enough, we're done
        if (time.time() - last_change) * 1000 >= stable_ms:
            return

        page.wait_for_timeout(150)

    raise TimeoutError("Results did not settle in time.")

def slugify(name: str) -> str:
    # "Agave Village" -> "Agave_Village_list"
    s = re.sub(r"[^\w\s-]", "", name).strip()
    s = re.sub(r"[\s-]+", "_", s)
    return f"{s}_list"


def collect_ids_for_property(page, property_label: str, timeout_ms: int = 30_000) -> Dict[str, object]:
    """
    Select property, click GO, then collect ALL IDs from the ID column across all paginator pages.
    Returns: {"name": "<Property>_list", "property": "<Property>", "ids": [..]}
    """

    log(f"🏘️ Selecting Property: {property_label}")

    # --- 1) Select the property from the Property <select> ---
    property_select = (
        page.locator('label:has-text("Property")')
        .locator("xpath=..")
        .locator("select")
        .first
    )
    property_select.wait_for(state="visible", timeout=timeout_ms)
    property_select.scroll_into_view_if_needed()

    # Select by visible label text (works because it's a real <select>)
    property_select.select_option(label=property_label)
    property_select.dispatch_event("change")

    # --- 2) Click GO ---
    log("🖱️ Clicking GO...")
    go_btn = page.get_by_role("button", name=re.compile(r"^go$", re.I)).first
    go_btn.wait_for(state="visible", timeout=timeout_ms)
    go_btn.scroll_into_view_if_needed()

    # Table body (PrimeNG-ish)
    tbody = page.locator("tbody.ui-datatable-data").first
    tbody.wait_for(state="attached", timeout=timeout_ms)

    # --- Click GO once ---
    go_btn.click()

    page.wait_for_timeout(15_000)

    # --- 3) Wait for results to actually finish updating ---
    # Many Angular/PrimeNG tables show an overlay/spinner while loading.
    # We'll try to wait for known loading indicators to disappear,
    # then fall back to your "settle" logic.
    loading_candidates = [
        ".ui-datatable-loading",             # sometimes exists on table wrapper
        ".ui-table-loading",                 # newer PrimeNG
        ".ui-widget-overlay",                # overlay mask
        ".ui-blockui",                       # block UI
        ".p-datatable-loading-overlay",      # PrimeNG 13+
        ".p-datatable-loading-icon",         # PrimeNG icon
        ".p-component-overlay",              # PrimeNG overlay
    ]

    # Try a quick "loading appears then disappears" pattern (best-effort).
    # Not all pages expose these classes, so we swallow timeouts.
    try:
        any_loading = page.locator(", ".join(loading_candidates))
        # If it appears, wait for it to go away
        if any_loading.count() > 0:
            try:
                any_loading.first.wait_for(state="visible", timeout=2_000)
            except Exception:
                pass
            try:
                any_loading.first.wait_for(state="hidden", timeout=timeout_ms)
            except Exception:
                pass
    except Exception:
        pass

    # Always do the stable settle wait as the final gate.
    wait_for_results_settle(page, tbody, timeout_ms=timeout_ms, stable_ms=1200)

    log("📋 Results loaded. Collecting IDs across pages...")

    ids: List[str] = []

    # --- helper to scrape IDs from current page ---
    def scrape_current_page_ids() -> List[str]:
        page_ids: List[str] = []
        rows = tbody.locator("tr")
        row_count = rows.count()

        for i in range(row_count):
            row = rows.nth(i)
            cell = row.locator("td").first
            text = cell.inner_text().strip()

            m = re.search(r"\b\d+\b", text)
            if m:
                page_ids.append(m.group(0))

        return page_ids

    # --- helper to click paginator page number ---
    def paginator_pages() -> List[str]:
        pages = page.locator("a.ui-paginator-page")
        return [pages.nth(i).inner_text().strip() for i in range(pages.count())]

    def click_page_number(n: str):
        link = page.locator("a.ui-paginator-page", has_text=n).first
        link.scroll_into_view_if_needed()
        link.click()
        wait_for_results_settle(page, tbody, timeout_ms=timeout_ms, stable_ms=700)

    # --- 4) Iterate through all pages ---
    ids.extend(scrape_current_page_ids())

    paginator = page.locator("p-paginator, .ui-paginator").first
    has_paginator = paginator.count() > 0 and page.locator("a.ui-paginator-page").count() > 0

    if has_paginator:
        seen_pages = set()

        while True:
            page_links = paginator_pages()
            if not page_links:
                break

            active = page.locator("a.ui-paginator-page.ui-state-active").first
            active_num = active.inner_text().strip() if active.count() else None
            if active_num:
                seen_pages.add(active_num)

            next_num: Optional[str] = None
            for num in page_links:
                if num not in seen_pages:
                    next_num = num
                    break

            if next_num:
                click_page_number(next_num)
                ids.extend(scrape_current_page_ids())
                continue

            next_btn = page.locator("a.ui-paginator-next").first
            if next_btn.count() and "ui-state-disabled" not in (next_btn.get_attribute("class") or ""):
                next_btn.click()
                wait_for_results_settle(page, tbody, timeout_ms=timeout_ms, stable_ms=700)
                continue

            break

    deduped_ids = list(dict.fromkeys(ids))

    result = {
        "name": slugify(property_label),
        "property": property_label,
        "ids": deduped_ids,
    }

    log(f"✅ {property_label}: collected {len(deduped_ids)} IDs.")
    return result



BASE_DETAIL_URL = "https://n9.manageamerica.com/NoticeCenter/history/detail/{}"

def slugify_folder(name: str) -> str:
    s = re.sub(r"[^\w\s-]", "", name).strip()
    s = re.sub(r"[\s-]+", "_", s)
    return s

def ensure_property_folder(base_dir: str, property_label: str) -> str:
    folder = os.path.join(base_dir, slugify_folder(property_label))
    os.makedirs(folder, exist_ok=True)

    # Optional marker file (helps humans scanning folders)
    marker_path = os.path.join(folder, f"__PROPERTY__{slugify_folder(property_label)}.txt")
    if not os.path.exists(marker_path):
        with open(marker_path, "w", encoding="utf-8") as f:
            f.write(f"Property: {property_label}\nGenerated: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
    return folder

def wait_for_detail_ready(page: Page, timeout_ms: int = 120_000):
    """
    Wait until the NoticeCenter detail page is actually interactive.
    The app uses a loading indicator (#loadingIndicator) that hides when ready.
    """
    # Ensure route component is present
    page.wait_for_selector("history-detail-component", timeout=timeout_ms)

    indicator = page.locator("#loadingIndicator").first
    if indicator.count():
        # Prefer class-based hidden detection used by this app
        try:
            page.wait_for_function(
                """() => {
                    const el = document.querySelector('#loadingIndicator');
                    if (!el) return true;
                    const cls = el.getAttribute('class') || '';
                    return cls.includes('loading-hide') || cls.includes('ng-hide');
                }""",
                timeout=timeout_ms,
            )
        except Exception:
            # Fallback: just wait until hidden
            try:
                indicator.wait_for(state="hidden", timeout=10_000)
            except Exception:
                pass

    # Small settle for late-bound handlers
    page.wait_for_timeout(300)

def download_notice_pdf_for_id(
    page: Page,
    property_label: str,
    notice_id: str,
    base_download_dir: str,
    timeout_ms: int = 120_000
) -> str:
    """
    Navigates to detail page for notice_id and clicks Print.
    Saves the downloaded file as: <Property>__<ID>.pdf inside a property folder.
    Returns the saved file path.
    """
    folder = ensure_property_folder(base_download_dir, property_label)

    url = BASE_DETAIL_URL.format(notice_id)
    log(f"➡️ Opening detail page: {url}")
    page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)

    wait_for_detail_ready(page, timeout_ms=timeout_ms)

    # ✅ Print is a DIV with classes: nc-btn notice-detail-button
    print_btn = page.locator("div.nc-btn.notice-detail-button").filter(
        has_text=re.compile(r"^\s*print\s*$", re.I)
    ).first

    print_btn.wait_for(state="visible", timeout=timeout_ms)
    print_btn.scroll_into_view_if_needed()

    target_name = f"{slugify_folder(property_label)}__{notice_id}.pdf"
    target_path = os.path.join(folder, target_name)

    log(f"🖨️ Clicking Print for {property_label} / {notice_id} ...")
    with page.expect_download(timeout=timeout_ms) as dl_info:
        # force=True helps if an invisible overlay occasionally intercepts clicks
        print_btn.click(force=True)

    download = dl_info.value
    download.save_as(target_path)
    log(f"✅ Saved: {target_path}")
    return target_path

def download_all_pdfs_for_property(
    page: Page,
    property_label: str,
    ids: List[str],
    base_download_dir: str,
    timeout_ms: int = 120_000
) -> List[str]:
    """
    Downloads PDFs for all ids for a given property.
    Returns list of saved paths.
    """
    saved = []
    log(f"📦 Downloading {len(ids)} PDFs for property: {property_label}")

    for idx, notice_id in enumerate(ids, start=1):
        log(f"  ({idx}/{len(ids)}) ID={notice_id}")
        try:
            saved_path = download_notice_pdf_for_id(
                page,
                property_label,
                str(notice_id),
                base_download_dir,
                timeout_ms=timeout_ms
            )
            saved.append(saved_path)
        except Exception as e:
            log(f"⚠️ Failed {property_label} ID={notice_id}: {e}")
            continue

    return saved




def main():
    username, password = read_secrets(SECRETS_PATH)

    with sync_playwright() as p:
        log("🚀 Launching browser…")
        browser = p.chromium.launch(headless=HEADLESS, slow_mo=SLOWMO_MS)
        context = browser.new_context(accept_downloads=True)
        context.set_default_timeout(DEFAULT_TIMEOUT_MS)
        page = context.new_page()

        # Optional logs
        page.on("console", lambda msg: log(f"[console:{msg.type}] {msg.text}"))
        page.on("pageerror", lambda exc: log(f"[pageerror] {exc}"))
        page.on("requestfailed", lambda req: log(f"[requestfailed] {req.url} - {req.failure}"))

        try:
            login(page, username, password)

            #goto_notice_center(page)

            goto_notice_history(page)

            set_custom_date_range(page, "01/19/2019", "02/19/2026")
            
            set_status_accepted(page)
            
            properties = get_property_list(page)
            log(f"📦 Loaded {len(properties)} properties")

            all_property_lists = {}


            # OFFICIAL LOOP
            # for i, prop in enumerate(properties, start=2):
            #     label = prop["label"]

            #     log(f"\n==============================")
            #     log(f"🔄 ({i}/{len(properties)}) Processing: {label}")

            #     result = collect_ids_for_property(page, label, timeout_ms=60_000)

            #     # store under slug name (e.g., Agave_Village_list)
            #     all_property_lists[result["name"]] = result["ids"]

            # log(f"\n✅ Finished all properties. Built {len(all_property_lists)} lists.")


            # ============= TESTING LOOP

            for i, prop in enumerate(properties[:3], start=1):
                label = prop["label"]

                log(f"\n==============================")
                log(f"🔄 ({i}/3) Processing: {label}")

                result = collect_ids_for_property(page, label, timeout_ms=60_000)

                # 👀 DEBUG: see full result structure
                print("RESULT:", result)

                # store under slug name (e.g., Agave_Village_list)
                all_property_lists[result["name"]] = result["ids"]

            log(f"\n✅ Finished test run. Built {len(all_property_lists)} lists.")


            BASE_DOWNLOAD_DIR = "/Users/cadenkarras/Downloads/NoticeCenterExports"

            for prop in properties[:3]:  # test first 3
                label = prop["label"]
                key = f"{slugify_folder(label)}_list"  # matches your slugify() output style
                ids = all_property_lists.get(key, [])

                log(f"\n=== {label}: {len(ids)} IDs ===")
                download_all_pdfs_for_property(page, label, ids, BASE_DOWNLOAD_DIR, timeout_ms=120_000)



            log(f"💾 Saving session to {STORAGE_STATE_PATH} …")
            context.storage_state(path=str(STORAGE_STATE_PATH))
            log("✅ Session saved.")
        finally:
            log("🧹 Closing browser.")
            context.close()
            browser.close()


if __name__ == "__main__":
    main()