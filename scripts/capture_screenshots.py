#!/usr/bin/env python3
"""Walk the main flows in a real browser and save the screenshots used in the README.

Start the app first (python app.py), then:

    python scripts/capture_screenshots.py --base http://127.0.0.1:5005

Every step below is an actual click in headless Chrome; the script asserts the
result of each one and exits non-zero if a flow breaks.
"""

import argparse
import os
import random
import sqlite3
import sys

from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOTS = os.path.join(ROOT, "static", "screenshots")

results = []


def check(label, condition, detail=""):
    results.append((label, bool(condition)))
    print(("[PASS] " if condition else "[FAIL] ") + label + (f" — {detail}" if detail else ""))


def main():
    global SHOTS

    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:5005")
    parser.add_argument("--db", default=os.path.join(ROOT, "helpdesk.db"))
    parser.add_argument("--out", default=SHOTS, help="where to write the screenshots")
    args = parser.parse_args()
    SHOTS = os.path.abspath(args.out)
    os.makedirs(SHOTS, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=["--no-sandbox"])
        ctx = browser.new_context(
            viewport={"width": 1440, "height": 900},
            device_scale_factor=1.5,
            locale="ar-EG",
        )
        page = ctx.new_page()

        def shot(name, full=False):
            path = os.path.join(SHOTS, name)
            page.screenshot(path=path, full_page=full)
            print(f"  saved {os.path.relpath(path, ROOT) if path.startswith(ROOT) else path}")

        def pick_person(select_id, index=1):
            """Choose a person the way a user does: type the name in the picker."""
            select = page.locator(f"#{select_id}")
            label = select.locator("option").nth(index).inner_text().strip()
            name = label.split("—")[0].strip()
            wrapper = select.locator("xpath=..")
            box = wrapper.locator("input.picker-input")
            box.click()
            box.fill(name)
            wrapper.locator(".picker-option").first.click()
            check(f"picker chose a person for {select_id}", select.input_value() != "", label)
            return label

        # -------------------------------------------------- public request page
        page.goto(f"{args.base}/request")
        page.wait_for_load_state("networkidle")
        shot("request.png")
        page.fill("#full_name", "منى إبراهيم")
        page.fill("#department", "الموارد البشرية")
        page.fill("#phone", "1450")
        page.fill("#description", "الطابعة اللي جنبي مش بتطبع خالص من الصبح، وبتطلع رسالة ورق محشور.")
        page.fill("#device", "PC-022")
        page.select_option("#category", "printer")
        page.click("button[type=submit]")
        page.wait_for_load_state("networkidle")
        check("public request page creates a ticket", page.locator(".done-ref").count() == 1)
        shot("request-done.png")

        # ---------------------------------------------------------- login page
        page.goto(f"{args.base}/login")
        page.wait_for_load_state("networkidle")
        shot("login.png")

        # --------------------------------------------------------- log in (admin)
        page.fill("#username", "admin")
        page.fill("#password", "admin123")
        page.click("button[type=submit]")
        page.wait_for_url(f"{args.base}/")
        check("login as admin", "لوحة المتابعة" in page.inner_text("h1"))

        # Numbers on the dashboard before we change anything.
        before = page.evaluate(
            """() => [...document.querySelectorAll('.stat-card')].map(c => ({
                 label: c.querySelector('.stat-label').innerText,
                 value: c.querySelector('.stat-value').innerText }))"""
        )
        before = {row["label"]: row["value"] for row in before}

        # ---------------------------------------------------------- ticket list
        page.goto(f"{args.base}/tickets")
        page.wait_for_load_state("networkidle")
        check("ticket list renders rows", page.locator("tbody tr").count() >= 40,
              f"{page.locator('tbody tr').count()} rows")
        shot("tickets.png")

        # -------------------------------------------------- create a new ticket
        page.goto(f"{args.base}/tickets/new")
        page.fill("#subject", "اختبار: شاشة العرض في قاعة التدريب لا تعمل")
        pick_person("requester_id", 1)
        page.select_option("#category", "hardware")
        page.select_option("#priority", "high")
        page.fill(
            "#description",
            "شاشة العرض في قاعة التدريب مش بتشتغل خالص، والاجتماع بكرة الصبح ومحتاجينها ضروري.",
        )
        page.click("button[type=submit]")
        page.wait_for_url(f"{args.base}/tickets/*")
        ticket_url = page.url
        ref = page.inner_text("h1").split("·")[0].strip()
        check("create ticket", ref.startswith("HD-"), f"created {ref} at {ticket_url}")

        # ------------------------------------------------------------- assign it
        technician_option = page.locator("#technician_id option").nth(1).inner_text()
        page.select_option("#technician_id", index=1)
        page.click("form[action$='/update'] button[type=submit]")
        page.wait_for_load_state("networkidle")
        meta = page.inner_text(".detail-side")
        check("assign ticket to a technician", technician_option in meta, technician_option)

        # --------------------------------------------------------- add a comment
        comment = "تم فحص الشاشة، المشكلة في كابل الـ HDMI وجاري استبداله."
        page.fill("#body", comment)
        page.click("form[action$='/comment'] button[type=submit]")
        page.wait_for_load_state("networkidle")
        check("comment appears in the thread", comment in page.inner_text(".thread"))

        # ----------------------------------------------------------- close it
        page.select_option("#status", "closed")
        page.click("form[action$='/update'] button[type=submit]")
        page.wait_for_load_state("networkidle")
        flags = page.inner_text(".ticket-flags")
        check("close ticket", "مغلق" in flags and "تم الحل" in page.inner_text(".detail-side"))

        # --------------------------------------------------- screenshot a real ticket
        conn = sqlite3.connect(args.db)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            """
            SELECT t.id FROM tickets t
            JOIN comments c ON c.ticket_id = t.id
            WHERE t.status IN ('in_progress', 'waiting')
            GROUP BY t.id HAVING COUNT(c.id) >= 3
            ORDER BY t.id LIMIT 1
            """
        ).fetchone()
        conn.close()
        if row:
            page.goto(f"{args.base}/tickets/{row['id']}")
            page.wait_for_load_state("networkidle")
            shot("ticket-detail.png")

        # ------------------------------------------------------- add an asset
        serial = f"SN-TEST-{random.randint(10000, 99999)}"
        page.goto(f"{args.base}/assets/new")
        page.fill("#name", "HP EliteBook 840 G9")
        page.select_option("#type", "laptop")
        page.fill("#serial", serial)
        page.select_option("#status", "in_stock")
        page.fill("#location", "المقر الرئيسي - الدور الأول")
        page.click("button[type=submit]")
        page.wait_for_load_state("networkidle")
        check("add asset", "تم إضافة الجهاز" in page.inner_text(".flashes"))

        # ------------------------------------------- assign the asset to a person
        page.goto(f"{args.base}/assets?q={serial}")
        check("new asset is searchable", page.locator("tbody tr").count() == 1, serial)
        page.click("tbody tr a.btn-light")
        page.wait_for_load_state("networkidle")
        employee_label = pick_person("employee_id", 1)
        page.click("button[type=submit]")
        page.wait_for_load_state("networkidle")
        page.goto(f"{args.base}/assets?q={serial}")
        row_text = page.inner_text("tbody tr")
        check("asset assigned to the employee", employee_label.split("—")[0].strip() in row_text)
        page.goto(f"{args.base}/assets")
        page.wait_for_load_state("networkidle")
        shot("assets.png")

        # --------------------------------------------------- dashboard updated
        page.goto(f"{args.base}/")
        page.wait_for_load_state("networkidle")
        after = page.evaluate(
            """() => [...document.querySelectorAll('.stat-card')].map(c => ({
                 label: c.querySelector('.stat-label').innerText,
                 value: c.querySelector('.stat-value').innerText }))"""
        )
        after = {row["label"]: row["value"] for row in after}
        closed_delta = int(after["تذاكر مغلقة"]) - int(before["تذاكر مغلقة"])
        asset_delta = int(after["الأجهزة والعهد"]) - int(before["الأجهزة والعهد"])
        check("dashboard counts moved", closed_delta == 1 and asset_delta == 1,
              f"closed {before['تذاكر مغلقة']}->{after['تذاكر مغلقة']}, "
              f"assets {before['الأجهزة والعهد']}->{after['الأجهزة والعهد']}")
        check("SLA panel lists breaching tickets",
              page.locator(".panel .badge.pr-urgent").count() >= 1)
        shot("dashboard.png", full=True)

        # ------------------------------------------------- technician permissions
        page.click("button:has-text('تسجيل الخروج')")
        page.wait_for_url(f"{args.base}/login")
        page.fill("#username", "technician")
        page.fill("#password", "tech123")
        page.click("button[type=submit]")
        page.wait_for_url(f"{args.base}/")
        check("technician can log in", "لوحة المتابعة" in page.inner_text("h1"))
        page.goto(f"{args.base}/assets")
        check("technician sees no 'add asset' button", page.locator("a:has-text('+ جهاز جديد')").count() == 0)
        page.goto(f"{args.base}/assets/new")
        check("technician blocked from asset admin", page.locator("h1").inner_text().strip() == "403")

        # ------------------------------------------------------- phone viewport
        mobile = browser.new_context(
            viewport={"width": 390, "height": 844}, device_scale_factor=2, locale="ar-EG"
        )
        mpage = mobile.new_page()
        mpage.goto(f"{args.base}/login")
        mpage.fill("#username", "admin")
        mpage.fill("#password", "admin123")
        mpage.click("button[type=submit]")
        mpage.wait_for_url(f"{args.base}/")
        mpage.wait_for_load_state("networkidle")
        mobile_path = os.path.join(SHOTS, "dashboard-mobile.png")
        mpage.screenshot(path=mobile_path, full_page=True)
        print(f"  saved {os.path.relpath(mobile_path, ROOT) if mobile_path.startswith(ROOT) else mobile_path}")

        browser.close()

    failed = [label for label, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
    if failed:
        print("FAILED: " + "; ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
