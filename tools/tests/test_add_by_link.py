"""The Add a posting form when its link is replaced: what the first link filled in is that posting's, and what you typed is yours."""
import unittest
import unittest.mock as mock

import support

from pyrite import server
from test_detail_pane import Browsing

assert support  # imported first, for the throwaway workspace

QUILL = {"company": "Quillmesh", "title": "Staff Robotics Engineer", "location": "Boston, MA", "description": "Quillmesh builds\r\nwarehouse robots."}
TERN = {"company": "Ternbase", "title": "Principal Controls Engineer", "location": "Verona, WI", "description": "Ternbase builds test stands."}
PAGES = {"https://quillmesh.example/jobs/1": QUILL, "https://ternbase.example/jobs/2": TERN,
         "https://ternbase.example/jobs/3": {**TERN, "company": "", "location": ""}}


class AnotherLink(Browsing):
    def walk(self, steps):
        def read(url, *_):
            if url not in PAGES:
                raise server.link.Unreadable("The site has no page at that link (404). The posting may be closed.")
            return PAGES[url]

        def look(browser, base):
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            page.goto(f"{base}/#pipeline")
            page.click("#add-open")
            steps(page)
            return {name: page.input_value(f"#add-{name}") for name in QUILL}, page.text_content("#add-read")

        with mock.patch.object(server.link, "read", side_effect=read):
            return self.browse(look)

    def give(self, page, url, said="Filled in"):
        page.fill("#add-url", url)
        page.press("#add-url", "Tab")
        page.wait_for_function("said => document.getElementById('add-read').textContent.includes(said)", arg=said)

    def test_another_link_replaces_what_the_first_filled_in(self):
        # The job was saved with the new link and the other posting's company, title and text.
        def steps(page):
            self.give(page, "https://quillmesh.example/jobs/1", "Filled in the company, title, location and description")
            self.give(page, "https://ternbase.example/jobs/2", "Filled in the company, title, location and description")
        self.assertEqual(self.walk(steps)[0], TERN)

    def test_what_you_typed_stays(self):
        def steps(page):
            page.fill("#add-company", "Quillmesh Robotics")
            self.give(page, "https://quillmesh.example/jobs/1", "Filled in the title, location and description")
            page.fill("#add-location", "Madison, WI")
            self.give(page, "https://ternbase.example/jobs/2", "Filled in the title and description")
        self.assertEqual(self.walk(steps)[0], {**TERN, "company": "Quillmesh Robotics", "location": "Madison, WI"})

    def test_a_page_that_gives_less_leaves_nothing_of_the_other_posting(self):
        def steps(page):
            self.give(page, "https://quillmesh.example/jobs/1")
            self.give(page, "https://ternbase.example/jobs/3", "Filled in the title and description")
        boxes, note = self.walk(steps)
        self.assertEqual(boxes, {**TERN, "company": "", "location": ""})
        self.assertIn("The page doesn't name the company", note)

    def test_a_link_that_cant_be_read_leaves_nothing_of_it_either(self):
        def steps(page):
            self.give(page, "https://quillmesh.example/jobs/1")
            self.give(page, "https://quillmesh.example/jobs/9", "may be closed")
        self.assertEqual(self.walk(steps)[0], dict.fromkeys(QUILL, ""))

    def test_the_next_posting_after_the_form_was_left_filled(self):
        def steps(page):
            self.give(page, "https://quillmesh.example/jobs/1")
            page.fill("#add-url", "")
            page.press("#add-url", "Escape")
            page.wait_for_selector("#add-dialog", state="hidden")
            page.click("#add-open")
            self.give(page, "https://ternbase.example/jobs/2")
        self.assertEqual(self.walk(steps)[0], TERN)


if __name__ == "__main__":
    unittest.main()
