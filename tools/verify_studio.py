"""Optional end-to-end Studio check. Requires Playwright and a local browser."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from semanticvideo.lifecycle import undo
from semanticvideo.schema import SemanticVideoDocument
from semanticvideo.studio import export_studio


def check(channel: str | None) -> None:
    demo = (
        Path(__file__).resolve().parents[1]
        / "examples/japan-trip/GX010231.semantic.json"
    )
    original = SemanticVideoDocument.model_validate_json(demo.read_bytes())
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        path = Path(tmp) / "Studio.html"
        export_studio(original, path)
        browser = pw.chromium.launch(
            channel=channel, headless=True, args=["--disable-gpu"]
        )
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(e))
        page.goto(path.as_uri())
        page.select_option("#kind", "scene")
        page.fill("#search", "Shibuya after:41")
        page.click("#list button")
        page.click("#edit")
        page.fill("textarea[name=summary]", "Updated summary")
        page.fill("textarea[name=subjects]", "自行车\n行人")
        page.click("#apply")
        assert "Updated summary" in page.inner_text("#quote")
        with page.expect_download() as download:
            page.click("#save")
        saved = path.with_name("reviewed.semantic.json")
        download.value.save_as(saved)
        updated = SemanticVideoDocument.model_validate_json(saved.read_bytes())
        assert undo(updated).annotations == original.annotations
        page.reload()
        page.set_input_files("#manifest", saved)
        page.wait_for_function("!document.getElementById('undo').disabled")
        page.fill("#search", "主体:自行车")
        assert page.locator("#list button").count() == 1
        page.click("#undo")
        page.fill("#search", "Shibuya")
        page.select_option("#kind", "scene")
        page.click("#reject")
        assert "rejected" in page.inner_text("#status")
        page.click("#undo")
        page.evaluate("""() => {
          const clone=JSON.parse(document.getElementById('data').textContent)
          clone.annotations=Array.from({length:180},(_,i)=>({...clone.annotations[0],id:'scene.'+i}))
          openDocument(clone)
        }""")
        assert page.locator("#list button").count() == 80
        page.click("#next")
        assert page.locator("#page").inner_text().startswith("81")
        page.click("#previous")
        page.fill("#search", "ocr:zzzz")
        assert not page.locator("#pages").is_visible()
        assert not errors, errors
        browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--channel", help="Use msedge or chrome for an installed browser"
    )
    check(parser.parse_args().channel)
