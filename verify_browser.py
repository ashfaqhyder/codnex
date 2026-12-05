"""Optional rendered UI checks: install playwright and use the Windows Edge channel."""

from pathlib import Path
from tempfile import gettempdir

from playwright.sync_api import expect, sync_playwright


def pick_point(page, selector):
    element = page.locator(selector).first
    element.scroll_into_view_if_needed()
    box = element.bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)


def verify():
    with sync_playwright() as driver:
        browser = driver.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 1366, "height": 820})
        page.goto("http://127.0.0.1:8501")
        page.get_by_role("button", name="Open mixed-language demo").click()
        page.locator(".barlayer").first.wait_for()

        def capture(name):
            page.screenshot(path=str(Path(gettempdir()) / f"codnex-{name}.png"))

        capture("overview")
        field = page.get_by_role("textbox", name="Filter paths")
        field.fill("scores.py")
        field.press("Enter")
        page.wait_for_function(
            "document.querySelectorAll('.barlayer .point path').length===1"
        )
        pick_point(page, ".barlayer .point path")
        page.get_by_role("heading", name="Static evidence").wait_for()
        page.get_by_text("imported but unused", exact=False).last.wait_for()
        pick_point(page, ".scatterlayer path.point")
        page.get_by_text("F401", exact=False).first.wait_for()
        expect(page.locator("body")).to_contain_text("import math")
        capture("inspector")
        # Analyze a file with two findings on distinct source lines.
        page.locator('input[type="file"]').set_input_files(
            {
                "name": "map.js",
                "mimeType": "text/javascript",
                "buffer": b"function check(a,b) {\n  debugger;\n  return a == b;\n}\n",
            }
        )
        page.get_by_role("button", name="Analyze project").click()
        page.get_by_role("heading", name="map.js").wait_for()
        page.get_by_role("button", name="Inspect findings").click()
        marker = page.locator(".scatterlayer path.point").nth(1)
        marker.scroll_into_view_if_needed()
        box = marker.bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.wait_for_function(
            "Array.from(document.querySelectorAll('pre')).some(e=>/›\\s*3\\s+return/.test(e.textContent))"
        )
        page.reload()
        page.get_by_role("button", name="Open mixed-language demo").wait_for()
        page.locator('input[type="file"]').set_input_files(
            str(Path("examples/revised.zip").resolve())
        )
        page.get_by_role("button", name="Analyze project").click()
        page.get_by_role("heading", name="revised.zip").wait_for()
        page.get_by_text("Comparison", exact=True).click()
        page.get_by_role("combobox", name="Earlier report").click()
        page.get_by_role("option", name="baseline.zip", exact=False).first.click()
        page.get_by_role("button", name="Compare static findings").click()
        resolved = page.locator(".barlayer .point path").nth(1)
        resolved.scroll_into_view_if_needed()
        box = resolved.bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        expect(page.get_by_role("radio", name="Resolved", exact=True)).to_be_checked(timeout=8000)
        capture("comparison")
        page.get_by_text("Overview", exact=True).click()
        page.set_viewport_size({"width": 390, "height": 844})
        page.reload()
        page.get_by_role("button", name="Open mixed-language demo").click()
        page.locator(".barlayer").first.wait_for()
        capture("mobile")
        assert page.evaluate(
            "document.documentElement.scrollWidth <= window.innerWidth"
        )
        page.get_by_text("Evaluation", exact=True).click()
        page.locator(".heatmaplayer image").first.wait_for()
        capture("evaluation")
        print("Edge desktop and narrow dashboard checks passed.", gettempdir())
        browser.close()


if __name__ == "__main__":
    verify()
