import functools
import http.server
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

from playwright.sync_api import sync_playwright
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from generate_qr import generate


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


class SiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = functools.partial(QuietHandler, directory=str(ROOT))
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"
        cls.playwright = sync_playwright().start()
        browser_name = os.environ.get("TEST_BROWSER", "chrome")
        cls.browser = (
            cls.playwright.webkit.launch()
            if browser_name == "webkit"
            else cls.playwright.chromium.launch(channel=browser_name)
        )
        vendor = ROOT / "test-results" / "vendor"
        vendor.mkdir(parents=True, exist_ok=True)
        cls.axe = vendor / "axe.min.js"
        cls.jsqr = vendor / "jsQR.js"
        for path, url in [
            (cls.axe, "https://cdnjs.cloudflare.com/ajax/libs/axe-core/4.10.3/axe.min.js"),
            (cls.jsqr, "https://cdn.jsdelivr.net/npm/jsqr@1.4.0/dist/jsQR.js"),
        ]:
            if not path.exists():
                subprocess.run(
                    ["curl", "--fail", "--silent", "--show-error", "--location", url, "--output", str(path)],
                    check=True,
                )

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 390, "height": 844})
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))

    def tearDown(self):
        self.page.close()
        self.assertEqual(self.errors, [])

    def assert_accessibility(self):
        self.page.add_script_tag(path=str(self.axe))
        violations = self.page.evaluate(
            """async () => (await axe.run(document, {
                runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']}
            })).violations.map(v => ({
                id: v.id, nodes: v.nodes.map(n => n.target), help: v.help
            }))"""
        )
        self.assertEqual(violations, [])

    def open_letter(self):
        self.page.locator("[data-read-letter]").click()
        self.page.locator("#letter").wait_for(state="visible")
        self.page.locator("#letter").evaluate(
            "(el) => Promise.all(el.getAnimations().map(animation => animation.finished))"
        )

    def test_letter_language_and_mobile_accessibility(self):
        self.page.goto(self.url)
        self.assertEqual(self.page.title(), "우리 앞에 영원히, no more grey")
        self.assertIn("우리 앞에 영원히,", self.page.locator("h1").inner_text())
        self.assertFalse(self.page.locator("#letter").is_visible())
        self.assertTrue(self.page.locator("[data-open-letter]").is_visible())
        self.assert_accessibility()
        self.open_letter()
        self.assertIn("My letter will be here soon.", self.page.locator("#letter-body").inner_text())
        self.assert_accessibility()
        self.page.get_by_role("link", name="한국어", exact=True).click()
        self.assertEqual(self.page.url, self.url + "korean.html#letter")
        self.assertTrue(self.page.locator("#letter").is_visible())
        self.assertEqual(self.page.locator("#letter-body").get_attribute("lang"), "ko")
        self.assertIn("우리 앞에 영원히,", self.page.locator("h1").inner_text())
        self.assertEqual(self.page.get_by_role("link", name="한국어", exact=True).get_attribute("aria-current"), "page")
        self.assertIn("곧 이곳에", self.page.locator("#letter-body").inner_text())
        self.assert_accessibility()
        self.page.get_by_role("link", name="English", exact=True).click()
        self.assertEqual(self.page.url, self.url + "#letter")
        self.assertEqual(self.page.locator("#letter-body").get_attribute("lang"), "en")
        self.assertEqual(self.page.locator("#draft-note, .letter-bottom").count(), 0)

    def test_reflow_in_both_languages_and_bookmark(self):
        for width in [320, 375, 390, 430, 768, 1280]:
            self.page.set_viewport_size({"width": width, "height": 844})
            for path in ["", "korean.html", "#letter", "korean.html#letter", "bookmark.html"]:
                self.page.goto(self.url + path)
                self.assertTrue(self.page.evaluate(
                    "() => document.documentElement.scrollWidth <= innerWidth"
                ), f"Horizontal overflow at {width}px on {path}")
                if width == 320:
                    self.page.evaluate("() => document.fonts.ready")
                    self.page.evaluate("() => document.documentElement.style.fontSize = '200%'")
                    self.assertTrue(self.page.evaluate(
                        "() => document.documentElement.scrollWidth <= innerWidth"
                    ), f"Horizontal overflow with enlarged text on {path}")
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.goto(self.url + "bookmark.html")
        self.assert_accessibility()
        self.page.get_by_role("link", name="Back to the letter", exact=False).click()
        self.assertEqual(self.page.url, self.url)

    def test_envelope_keyboard_open_close_and_reopen(self):
        self.page.goto(self.url)
        opener = self.page.locator("[data-open-letter]")
        opener.focus()
        self.page.keyboard.press("Enter")
        self.page.locator("#letter").wait_for(state="visible")
        self.assertEqual(self.page.locator(":focus").get_attribute("id"), "letter-title")
        self.assertEqual(opener.get_attribute("aria-expanded"), "true")
        self.assertFalse(opener.is_visible())
        self.page.locator("[data-close-letter]").click()
        self.assertFalse(self.page.locator("#letter").is_visible())
        self.assertEqual(self.page.locator(":focus").get_attribute("data-read-letter"), "")
        self.assertEqual(opener.get_attribute("aria-expanded"), "false")
        self.assertEqual(self.page.url, self.url)
        self.page.keyboard.press("Space")
        self.page.locator("#letter").wait_for(state="visible")
        self.assertEqual(self.page.locator(":focus").get_attribute("id"), "letter-title")

    def test_reduced_motion_opens_without_flip(self):
        self.page.emulate_media(reduced_motion="reduce")
        self.page.goto(self.url)
        self.open_letter()
        self.assertEqual(self.page.locator("#letter").evaluate("(el) => el.getAnimations().length"), 0)
        self.assertEqual(self.page.locator(".envelope-flipper").evaluate("(el) => el.getAnimations().length"), 0)
        self.assert_accessibility()

    def test_local_share_keyboard_and_focus(self):
        self.page.goto(self.url)
        # Safari uses Option-Tab to include links in its default keyboard navigation.
        self.page.keyboard.press("Alt+Tab" if self.browser.browser_type.name == "webkit" else "Tab")
        self.assertEqual(self.page.locator(":focus").inner_text(), "Skip to letter")
        self.open_letter()
        self.page.get_by_role("button", name="Share this site").click()
        self.assertTrue(self.page.locator("#share-dialog").is_visible())
        self.assertIn("local preview", self.page.locator("#share-description").inner_text())
        self.assertFalse(self.page.locator("#published-sharing").is_visible())
        self.assert_accessibility()
        self.page.keyboard.press("Escape")
        self.assertFalse(self.page.locator("#share-dialog").is_visible())
        self.assertEqual(self.page.locator(":focus").get_attribute("data-open-share"), "")

    def test_text_spacing_and_forced_colors(self):
        self.page.goto(self.url)
        self.page.set_viewport_size({"width": 320, "height": 844})
        self.page.add_style_tag(content="""
            * { line-height: 1.5 !important; letter-spacing: .12em !important;
                word-spacing: .16em !important; }
            p { margin-bottom: 2em !important; }
        """)
        self.assertTrue(self.page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"))
        self.page.emulate_media(forced_colors="active", reduced_motion="reduce")
        self.open_letter()
        self.assertTrue(self.page.get_by_role("link", name="한국어", exact=True).is_visible())
        self.page.get_by_role("link", name="한국어", exact=True).click()
        self.assertEqual(self.page.locator("#letter-body").get_attribute("lang"), "ko")
        self.assertTrue(self.page.locator("#letter").is_visible())
        self.assertTrue(self.page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"))

    def test_letter_pages_work_without_javascript(self):
        context = self.browser.new_context(java_script_enabled=False)
        try:
            page = context.new_page()
            page.goto(self.url)
            self.assertIn("My letter will be here soon.", page.locator("#letter-body").inner_text())
            page.locator("[data-playlist-note]").click()
            self.assertTrue(page.locator(".playlist-card").is_visible())
            page.locator("[data-playlist-note]").click()
            self.assertFalse(page.locator(".playlist-card").is_visible())
            page.get_by_role("link", name="한국어", exact=True).click()
            self.assertIn("곧 이곳에", page.locator("#letter-body").inner_text())
            page.get_by_role("link", name="English", exact=True).click()
            self.assertEqual(page.url, self.url)
            page.goto(self.url + "bookmark.html")
            page.locator(".bookmark-fold summary").click()
            self.assertTrue(page.locator(".bookmark-note").is_visible())
        finally:
            context.close()

    def test_korean_share_dialog_accessibility(self):
        self.page.goto(self.url + "korean.html#letter")
        self.page.get_by_role("button", name="사이트 공유").click()
        self.assertIn("로컬 미리보기", self.page.locator("#share-description").inner_text())
        self.assert_accessibility()
        self.page.keyboard.press("Escape")
        self.assertEqual(self.page.locator(":focus").get_attribute("aria-label"), "사이트 공유")

    def test_qr_generation_and_public_share(self):
        public_url = "https://ardhra7ms.github.io/no-more-grey/"
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "qr.svg"
            self.assertEqual(generate(public_url, output), public_url)
            ET.parse(output)
            svg = output.read_text()

        def route_public(route):
            parsed = urlparse(route.request.url)
            relative = parsed.path.removeprefix("/no-more-grey/")
            if relative == "assets/site-qr.svg":
                route.fulfill(status=200, content_type="image/svg+xml", body=svg)
            else:
                path = ROOT / (relative or "index.html")
                if path.is_file() and path.resolve().is_relative_to(ROOT):
                    route.fulfill(path=str(path))
                else:
                    route.fulfill(status=404, body="Not found")

        self.page.route("https://ardhra7ms.github.io/**", route_public)
        self.page.goto(public_url + "#letter")
        self.page.get_by_role("button", name="Share this site").click()
        self.assertTrue(self.page.locator("#published-sharing").is_visible())
        self.assertEqual(self.page.locator("#download-qr").get_attribute("href"), public_url + "assets/site-qr.svg")
        self.page.add_script_tag(path=str(self.jsqr))
        decoded = self.page.evaluate("""async () => {
            const image = document.querySelector('#site-qr');
            await image.decode();
            const canvas = document.createElement('canvas');
            canvas.width = canvas.height = 600;
            const context = canvas.getContext('2d');
            context.fillStyle = '#fff';
            context.fillRect(0, 0, 600, 600);
            context.drawImage(image, 0, 0, 600, 600);
            const pixels = context.getImageData(0, 0, 600, 600);
            return jsQR(pixels.data, 600, 600)?.data;
        }""")
        self.assertEqual(decoded, public_url)
        self.assert_accessibility()

    def test_qr_rejects_other_accounts_and_localhost(self):
        with tempfile.TemporaryDirectory() as temporary:
            for url in [
                "http://127.0.0.1:4173/",
                "https://someone-else.github.io/site/",
                "https://ardhra7ms.github.io.evil.example/site/",
                "https://ardhra7ms.github.io/site/?x=1",
            ]:
                with self.assertRaises(ValueError):
                    generate(url, Path(temporary) / "qr.svg")

    def test_publish_workflow_uses_real_url_and_owner_guard(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/pages.yml").read_text())
        job = workflow["jobs"]["deploy"]
        self.assertEqual(job["if"], "github.repository_owner == 'ardhra7ms'")
        qr_step = next(step for step in job["steps"] if step.get("name") == "Generate QR code for the published address")
        self.assertEqual(qr_step["env"]["SITE_URL"], "${{ steps.pages.outputs.base_url }}")
        collect = next(step for step in job["steps"] if step.get("name") == "Collect public files only")
        with tempfile.TemporaryDirectory() as temporary:
            staging = Path(temporary)
            for pattern in ["*.html", "*.css", "*.js"]:
                for source in ROOT.glob(pattern):
                    shutil.copyfile(source, staging / source.name)
            (staging / "assets").mkdir()
            subprocess.run(["bash", "-eu", "-c", collect["run"]], cwd=staging, check=True)
            self.assertTrue((staging / "_site/details.js").is_file())
            self.assertFalse((staging / "_site/tests").exists())

    def test_save_mobile_preview(self):
        self.page.goto(self.url)
        output = ROOT / "test-results"
        output.mkdir(exist_ok=True)
        self.page.evaluate("() => document.fonts.ready")
        for moment, name in [(0, "aurora-start.png"), (5000, "aurora-shift.png")]:
            self.page.evaluate("""time => {
                document.getAnimations().filter(a => a.animationName?.startsWith('aurora-'))
                    .forEach(a => { a.pause(); a.currentTime = time; });
            }""", moment)
            self.page.screenshot(path=str(output / name), clip={"x": 0, "y": 0, "width": 390, "height": 200})
        self.page.evaluate("""() => {
            document.getAnimations().filter(a => a.animationName?.startsWith('aurora-'))
                .forEach(a => { a.currentTime = 0; a.play(); });
        }""")
        self.page.screenshot(path=str(output / "mobile-envelope.png"), full_page=True, animations="disabled")
        self.open_letter()
        self.page.screenshot(path=str(output / "mobile-english.png"), full_page=True, animations="disabled")
        self.page.evaluate("window.scrollTo(0, 0)")
        self.page.screenshot(path=str(output / "phone-opening.png"), animations="disabled")
        self.page.locator("#letter-body").evaluate("""el => {
            const center = el.getBoundingClientRect().top + scrollY + el.offsetHeight * .5;
            window.scrollTo(0, Math.max(0, center - innerHeight * .5));
        }""")
        self.page.screenshot(path=str(output / "phone-middle.png"), animations="disabled")
        self.page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
        self.page.screenshot(path=str(output / "phone-ending.png"), animations="disabled")
        self.page.get_by_role("link", name="한국어", exact=True).click()
        self.page.evaluate("window.scrollTo(0, 0)")
        self.page.screenshot(path=str(output / "mobile-korean.png"), full_page=True, animations="disabled")
        self.page.set_viewport_size({"width": 1280, "height": 900})
        self.page.goto(self.url)
        self.page.screenshot(path=str(output / "desktop-envelope.png"), full_page=True, animations="disabled")
        self.page.set_viewport_size({"width": 1440, "height": 900})
        self.page.goto(self.url + "#letter")
        self.page.evaluate("""async () => {
            await document.fonts.ready;
            document.getAnimations().filter(a => a.animationName?.startsWith('aurora-'))
                .forEach(a => a.finish());
            window.scrollTo(0, 0);
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }""")
        self.page.screenshot(path=str(output / "desktop-letter.png"), full_page=True, animations="disabled")
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.goto(self.url)
        self.page.locator("[data-playlist-note]").click()
        self.page.screenshot(path=str(output / "mobile-playlist.png"), full_page=True, animations="disabled")
        self.page.goto(self.url + "bookmark.html")
        self.page.screenshot(path=str(output / "mobile-bookmark.png"), full_page=True, animations="disabled")
        self.page.locator(".bookmark-fold summary").click()
        self.page.screenshot(path=str(output / "mobile-bookmark-open.png"), full_page=True, animations="disabled")
        self.page.set_viewport_size({"width": 320, "height": 568})
        self.page.goto(self.url)
        self.page.screenshot(path=str(output / "mobile-320-envelope.png"), full_page=True, animations="disabled")
        self.open_letter()
        self.page.screenshot(path=str(output / "mobile-320-letter.png"), full_page=True, animations="disabled")

    def test_original_letter_and_approved_details_fit_first_screen(self):
        for width, height in [(320, 568), (390, 844), (430, 932), (1280, 900), (1440, 900)]:
            self.page.set_viewport_size({"width": width, "height": height})
            for path in ["", "korean.html"]:
                self.page.goto(self.url + path)
                self.assertTrue(self.page.locator("h1").is_visible())
                self.assertTrue(self.page.locator(".envelope-cover").is_visible())
                self.assertTrue(self.page.locator("[data-read-letter]").is_visible())
                self.assertTrue(self.page.locator(".site-header").is_visible())
                self.assertTrue(self.page.locator("[data-playlist-note]").is_visible())
                self.assertFalse(self.page.locator(".language-switch").is_visible())
                self.assertEqual(self.page.locator(".letter-art, .sky, .garden, .dedication, .eyebrow, .postmark").count(), 0)
                self.assertEqual(self.page.locator(".landscape, .botanicals").count(), 0)
                self.assertLessEqual(
                    self.page.locator("[data-read-letter]").bounding_box()["y"] +
                    self.page.locator("[data-read-letter]").bounding_box()["height"],
                    height,
                )
                self.page.emulate_media(reduced_motion="reduce")
                self.open_letter()
                reading_style = self.page.locator(".letter-body").evaluate("""el => {
                    const style = getComputedStyle(el);
                    return {size: parseFloat(style.fontSize), line: parseFloat(style.lineHeight), font: style.fontFamily};
                }""")
                self.assertEqual(reading_style["size"], 16)
                self.assertGreaterEqual(reading_style["line"] / reading_style["size"], 1.65)
                self.assertLessEqual(reading_style["line"] / reading_style["size"], 1.8)
                self.assertIn("Courier Prime", reading_style["font"])
                self.assertLess(self.page.locator("#letter-title").bounding_box()["y"], height)
                if width <= 430:
                    self.assertEqual(self.page.locator(".letter").evaluate("(el) => getComputedStyle(el).paddingLeft"), "24px")
                for selector in [".language-switch a", "[data-close-letter]", "[data-open-share]"]:
                    self.assertGreaterEqual(self.page.locator(selector).first.bounding_box()["height"], 44)
                self.assertEqual(self.page.locator(".page-number, .mag-controls").count(), 0)

    def test_tulip_leaf_and_playlist_keyboard_behavior(self):
        for path in ["", "korean.html", "bookmark.html"]:
            self.page.goto(self.url + path)
            self.page.mouse.move(0, 800)
            mark = self.page.locator(".wordmark")
            self.assertEqual(mark.inner_text(), "no more grey")
            self.assertLess(
                mark.locator(".mark-art").bounding_box()["x"],
                mark.locator(":scope > span:not(.mark-art)").bounding_box()["x"],
            )
            self.assertTrue(mark.locator(".mark-tulip").is_visible())
            mark.hover()
            self.assertTrue(mark.locator(".mark-leaf").is_visible())
            self.assertFalse(mark.locator(".mark-tulip").is_visible())
            mark.focus()
            self.assertNotEqual(mark.evaluate("(el) => getComputedStyle(el).outlineStyle"), "none")

            note = self.page.locator("[data-playlist-note]")
            note.focus()
            note.press("Enter")
            self.assertTrue(self.page.locator(".playlist-card").is_visible())
            link = self.page.locator(".playlist-play")
            self.assertEqual(link.get_attribute("href"), "https://open.spotify.com/playlist/4wamOHtFccUWeYrqoDkStj")
            self.assertEqual(link.get_attribute("target"), "_blank")
            self.assert_accessibility()
            link.focus()
            link.press("Escape")
            self.assertFalse(self.page.locator(".playlist-card").is_visible())
            self.assertTrue(note.evaluate("(el) => el === document.activeElement"))
            note.press("Space")
            self.assertTrue(self.page.locator(".playlist-card").is_visible())
            self.page.locator(".introduction").click(position={"x": 4, "y": 4})
            self.assertFalse(self.page.locator(".playlist-card").is_visible())

    def test_phone_playlist_taps_and_bookmark_fold(self):
        context = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        try:
            page = context.new_page()
            page.set_viewport_size({"width": 320, "height": 568})
            page.goto(self.url)
            note = page.locator("[data-playlist-note]")
            note.tap()
            self.assertTrue(page.locator(".playlist-card").is_visible())
            card = page.locator(".playlist-card").bounding_box()
            self.assertGreaterEqual(card["x"], 0)
            self.assertLessEqual(card["x"] + card["width"], 320)
            note.tap()
            self.assertFalse(page.locator(".playlist-card").is_visible())
            page.get_by_role("link", name="Bookmark", exact=True).tap()
            page.wait_for_url(self.url + "bookmark.html")
            fold = page.locator(".bookmark-fold summary")
            fold.tap()
            self.assertTrue(page.locator(".bookmark-note").is_visible())
            page.locator(".fold-cover").wait_for(state="hidden")
            self.assertTrue(page.evaluate("() => document.documentElement.scrollWidth <= innerWidth"))
            fold.tap()
            self.assertFalse(page.locator(".bookmark-note").is_visible())
        finally:
            context.close()

    def test_bookmark_keyboard_and_reduced_motion_details(self):
        self.page.emulate_media(reduced_motion="reduce")
        self.page.goto(self.url + "bookmark.html")
        fold = self.page.locator(".bookmark-fold summary")
        fold.focus()
        fold.press("Enter")
        self.assertTrue(self.page.locator(".bookmark-note").is_visible())
        self.assertFalse(self.page.locator(".fold-cover").is_visible())
        self.assertEqual(self.page.locator(".fold-cover").evaluate("(el) => el.getAnimations().length"), 0)
        self.assert_accessibility()
        fold.press("Space")
        self.assertFalse(self.page.locator(".bookmark-note").is_visible())
        self.page.locator("[data-playlist-note]").click()
        self.assertEqual(self.page.locator(".playlist-note > svg").evaluate("(el) => el.getAnimations().length"), 0)
        self.assert_accessibility()

    def test_photographs_and_corrected_credits(self):
        for path in ["", "korean.html", "bookmark.html"]:
            self.page.goto(self.url + path)
            footer = self.page.locator(".site-footer")
            text = footer.inner_text()
            self.assertIn("Cottonnee", text)
            for removed in ["Bunny characters", "unofficial fan site", "비공식 팬 사이트", "토끼 캐릭터"]:
                self.assertNotIn(removed, text)
            self.assertEqual(footer.get_by_role("link", name="Gnu-Bricoleur", exact=True).count(), 0)
            if path == "bookmark.html":
                self.assertEqual(footer.locator(".photo-credits").count(), 0)
                continue
            summary = footer.locator(".photo-credits summary")
            summary.focus()
            summary.press("Enter")
            self.assertIn("Grey Suit", footer.locator(".photo-credits p").inner_text())
            self.assert_accessibility()
            summary.press("Space")
            self.assertFalse(footer.locator(".photo-credits p").is_visible())

    def test_aurora_settles_without_a_pause_control_and_respects_reduced_motion(self):
        state = """() => ['::before', '::after'].map(pseudo => {
            const style = getComputedStyle(document.body, pseudo);
            return {name: style.animationName, duration: parseFloat(style.animationDuration),
                iterations: style.animationIterationCount, position: style.backgroundPosition,
                opacity: style.opacity};
        })"""
        for path in ["", "korean.html", "bookmark.html"]:
            self.page.emulate_media(reduced_motion="no-preference")
            self.page.goto(self.url + path)
            initial = self.page.evaluate(state)
            for layer in initial:
                self.assertTrue(layer["name"].startswith("aurora-"))
                self.assertGreater(layer["duration"], 0)
                self.assertLessEqual(layer["duration"], 5)
                self.assertEqual(layer["iterations"], "1")
            self.page.evaluate("""() => {
                document.getAnimations().filter(a => a.animationName?.startsWith('aurora-'))
                    .forEach(a => { a.pause(); a.currentTime = 0; });
            }""")
            initial = self.page.evaluate(state)
            self.page.evaluate("""() => {
                document.getAnimations().filter(a => a.animationName?.startsWith('aurora-'))
                    .forEach(a => { a.currentTime = 5000; });
            }""")
            shifted = self.page.evaluate(state)
            self.assertNotEqual(
                [layer["position"] for layer in initial],
                [layer["position"] for layer in shifted],
            )
            finished = self.page.evaluate("""async () => {
                const animations = document.getAnimations().filter(a => a.animationName?.startsWith('aurora-'));
                animations.forEach(a => a.play());
                await Promise.all(animations.map(a => a.finished));
                return animations.every(a => a.playState === 'finished');
            }""")
            self.assertTrue(finished)
            self.assertEqual(self.page.locator("[data-pause-aurora], .aurora-toggle").count(), 0)
            self.assert_accessibility()
            self.page.emulate_media(reduced_motion="reduce")
            reduced = self.page.evaluate(state)
            self.assertTrue(all(layer["name"] == "none" for layer in reduced))
            for static, settled in zip(reduced, shifted):
                self.assertEqual(static["opacity"], settled["opacity"])
                self.assertEqual(static["position"], settled["position"])

    def test_postcard_details_fit_without_covering_the_photo(self):
        for width, height in [(320, 568), (390, 844), (1440, 900)]:
            self.page.set_viewport_size({"width": width, "height": height})
            for path in ["", "korean.html"]:
                self.page.goto(self.url + path)
                self.page.evaluate("() => document.fonts.ready")
                front = self.page.locator(".envelope-front").bounding_box()
                photo = self.page.locator(".envelope-cover").bounding_box()
                stamp = self.page.locator(".postcard-stamp").bounding_box()
                address = self.page.locator(".postcard-address").bounding_box()
                sender = self.page.locator(".postcard-sender").bounding_box()
                location = self.page.locator(".postcard-location").bounding_box()
                recipient = self.page.locator(".postcard-addressee").bounding_box()
                blank = self.page.locator(".postcard-address-line").bounding_box()
                action = self.page.locator(".postcard-open-label").bounding_box()
                for detail in [photo, stamp, address, sender, location]:
                    self.assertGreaterEqual(detail["x"], front["x"])
                    self.assertGreaterEqual(detail["y"], front["y"])
                    self.assertLessEqual(detail["x"] + detail["width"], front["x"] + front["width"])
                    self.assertLessEqual(detail["y"] + detail["height"], front["y"] + front["height"])
                self.assertLess(photo["x"] + photo["width"], address["x"])
                self.assertGreater(photo["y"], front["y"] + 16)
                self.assertLess(photo["y"] + photo["height"], front["y"] + front["height"] - 16)
                self.assertLess(stamp["y"] + stamp["height"], address["y"])
                self.assertLess(location["y"] + location["height"], photo["y"])
                self.assertEqual(self.page.locator(".postcard-location").inner_text(), "CDMX, 26")
                self.assertEqual(self.page.locator(".postcard-location").evaluate(
                    "el => getComputedStyle(el).fontStyle"
                ), "italic")
                self.assertEqual(
                    self.page.locator(".postcard-location").evaluate("el => getComputedStyle(el).fontFamily"),
                    self.page.locator(".postcard-address").evaluate("el => getComputedStyle(el).fontFamily"),
                )
                self.assertTrue(self.page.evaluate(
                    """() => document.fonts.check('italic 400 13px "Courier Prime"')"""
                ))
                self.assertEqual(self.page.locator("h1").evaluate(
                    "el => getComputedStyle(el).fontWeight"
                ), "400")
                for line in [recipient, blank, sender]:
                    self.assertAlmostEqual(line["x"], address["x"], delta=1)
                    self.assertAlmostEqual(line["width"], address["width"], delta=1)
                self.assertGreaterEqual(blank["height"], recipient["height"] - 1)
                self.assertGreaterEqual(sender["y"], blank["y"] + blank["height"] - 1)
                self.assertGreaterEqual(
                    action["y"] - (sender["y"] + sender["height"]), 19
                )
                self.assertGreaterEqual(action["height"], 44)
                self.assertLess(action["width"], address["width"])
                self.assertEqual(self.page.locator("[data-open-letter]").evaluate(
                    "el => el.tagName"
                ), "BUTTON")
                self.assertEqual(self.page.locator(".envelope-front").evaluate(
                    "el => getComputedStyle(el, '::before').content"
                ), "none")
                self.assertTrue(self.page.locator(".postcard-stamp img").evaluate(
                    "el => el.complete && el.naturalWidth > 0"
                ))
                self.assertIsNone(self.page.locator("[data-open-letter]").get_attribute("aria-hidden"))
                if width >= 1000:
                    self.assertGreater(front["width"], 800)
                if width >= 390:
                    self.assertAlmostEqual(front["width"] / front["height"], 1.5, delta=.01)
                self.assert_accessibility()
                if width == 320:
                    self.page.evaluate("document.documentElement.style.fontSize = '200%'")
                    text_fits = self.page.locator(".postcard-addressee, .postcard-sender, .postcard-open-label, .postcard-location").evaluate_all("""elements => {
                        return elements.every(el => {
                            const range = document.createRange();
                            range.selectNodeContents(el);
                            const card = el.closest('.envelope-front').getBoundingClientRect();
                            return [...range.getClientRects()].every(rect =>
                                rect.left >= card.left && rect.right <= card.right && rect.bottom <= card.bottom);
                        });
                    }""")
                    self.assertTrue(text_fits, f"Postcard text clipped at 200% on {path}")

    def test_tulips_fill_letter_edges_without_distortion_or_heavy_upscaling(self):
        for width, height in [(320, 568), (390, 844), (1440, 900)]:
            self.page.set_viewport_size({"width": width, "height": height})
            for path in ["", "korean.html"]:
                self.page.goto(self.url + path)
                self.assertFalse(self.page.locator(".letter-tulips").is_visible())
                self.assertEqual(self.page.locator(".tulip-bed, #draft-note, .letter-bottom, .read-letter-button").count(), 0)
                self.assertEqual(self.page.locator("[data-open-letter]").count(), 1)
                self.assertEqual(self.page.locator(".envelope-stage button").count(), 1)
                self.assertTrue(self.page.locator(".postcard-address > :last-child").evaluate(
                    "el => el.classList.contains('postcard-open-label')"
                ))
                if path == "":
                    self.assertEqual(self.page.locator(".postcard-addressee").inner_text(), "To, Suho")
                    self.assertEqual(self.page.locator(".postcard-sender").inner_text(), "From Ardhra")
                self.page.locator(".postcard-open-label").click()
                self.page.locator("#letter").wait_for(state="visible")
                image = self.page.locator("#letter .letter-tulips img")
                image.evaluate("el => el.decode()")
                dimensions = image.evaluate("""el => {
                    const rect = el.getBoundingClientRect();
                    const letter = el.closest('#letter').getBoundingClientRect();
                    const style = getComputedStyle(el.closest('#letter'));
                    const signature = document.querySelector('.signature').getBoundingClientRect();
                    return {width: rect.width, height: rect.height, naturalWidth: el.naturalWidth,
                        naturalHeight: el.naturalHeight, inside: rect.left >= letter.left &&
                        rect.right <= letter.right && rect.bottom <= letter.bottom,
                        left: rect.left, right: rect.right, bottom: rect.bottom,
                        leftEdge: letter.left + parseFloat(style.borderLeftWidth),
                        rightEdge: letter.right - parseFloat(style.borderRightWidth),
                        bottomEdge: letter.bottom - parseFloat(style.borderBottomWidth),
                        fit: getComputedStyle(el).objectFit,
                        afterSignature: rect.top >= signature.bottom};
                }""")
                self.assertEqual(dimensions["fit"], "cover")
                self.assertLessEqual(max(
                    dimensions["width"] / dimensions["naturalWidth"],
                    dimensions["height"] / dimensions["naturalHeight"],
                ), 1.05)
                self.assertAlmostEqual(dimensions["left"], dimensions["leftEdge"], delta=1)
                self.assertAlmostEqual(dimensions["right"], dimensions["rightEdge"], delta=1)
                self.assertAlmostEqual(dimensions["bottom"], dimensions["bottomEdge"], delta=1)
                self.assertTrue(dimensions["inside"])
                self.assertTrue(dimensions["afterSignature"])
                close = self.page.locator("[data-close-letter]")
                self.assertEqual(close.inner_text(), "×")
                self.assertTrue(close.get_attribute("aria-label"))
                close.click()
                self.assertTrue(self.page.locator("[data-read-letter]").evaluate(
                    "el => el === document.activeElement"
                ))
        self.page.goto(self.url + "bookmark.html")
        self.assertEqual(self.page.locator(".letter-tulips, .tulip-bed").count(), 0)

    def test_expanded_aurora_and_clear_page_footer(self):
        for width, height in [(320, 568), (390, 844), (1440, 900)]:
            self.page.set_viewport_size({"width": width, "height": height})
            for path in ["", "#letter", "korean.html#letter", "bookmark.html"]:
                self.page.goto(self.url + path)
                self.page.evaluate("() => document.fonts.ready")
                geometry = self.page.evaluate("""() => {
                    const body = getComputedStyle(document.body);
                    return {
                        height: document.body.getBoundingClientRect().height,
                        background: body.backgroundColor,
                        backgroundImage: body.backgroundImage,
                        auroraPosition: getComputedStyle(document.body, '::before').position,
                        auroraHeight: parseFloat(getComputedStyle(document.body, '::before').height),
                        headerBackground: getComputedStyle(document.querySelector('.site-header')).backgroundColor,
                        headerBorder: getComputedStyle(document.querySelector('.site-header')).borderBottomWidth
                    };
                }""")
                channels = [int(value) for value in geometry["background"][4:-1].split(", ")]
                self.assertLess(max(channels), 40)
                self.assertEqual(geometry["backgroundImage"], "none")
                self.assertEqual(geometry["auroraPosition"], "absolute")
                self.assertAlmostEqual(geometry["auroraHeight"], geometry["height"], delta=1)
                self.assertEqual(geometry["headerBackground"], "rgba(0, 0, 0, 0)")
                self.assertEqual(geometry["headerBorder"], "0px")
                self.assertEqual(self.page.locator(".landscape, .botanicals, .tulip-bed, [data-pause-aurora]").count(), 0)

    def test_mobile_touch_read_button(self):
        context = self.browser.new_context(**self.playwright.devices["iPhone 13"])
        try:
            page = context.new_page()
            page.goto(self.url)
            page.get_by_role("button", name="Read letter", exact=True).tap()
            page.locator("#letter").wait_for(state="visible")
            page.get_by_role("link", name="한국어", exact=True).tap()
            page.wait_for_url(self.url + "korean.html#letter")
            self.assertTrue(page.locator("#letter").is_visible())
            page.locator("[data-close-letter]").tap()
            page.locator("[data-read-letter]").wait_for(state="visible")
            self.assertFalse(page.locator(".language-switch").is_visible())
        finally:
            context.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
