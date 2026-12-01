import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from diario_oficial.crawlers.cismetro import CismetroCrawler, normalize


class CismetroTests(unittest.TestCase):
    def make_crawler(self, session=None, output_dir=Path("out"), **kwargs):
        return CismetroCrawler(session or Mock(), output_dir, Mock(), Mock(), **kwargs)

    def test_normalization(self):
        self.assertEqual(normalize("BOITUVA  CONVOCAÇÃO"), "boituva convocacao")

    def test_uses_browser_navigation_headers(self):
        session = Mock()
        session.headers = {}
        self.make_crawler(session)
        self.assertIn("text/html", session.headers["Accept"])
        self.assertEqual(session.headers["Accept-Language"], "pt-BR,pt;q=0.9,en;q=0.7")

    def test_discovery(self):
        session = Mock()
        crawler = self.make_crawler(session)
        crawler.fetch_rendered_html = Mock(
            return_value='<a href="/docs/convocacao.pdf"><b>Edital</b> de convocação</a>'
        )
        self.assertEqual(crawler.discover(), [
            ("https://www.cismetro.com.br/docs/convocacao.pdf", "Edital de convocação")
        ])
        crawler.fetch_rendered_html.assert_called_once_with()

    def test_discovery_ignores_non_documents(self):
        crawler = self.make_crawler()
        crawler.fetch_rendered_html = Mock(
            return_value='<a href="javascript:alert(1)">Bad</a><a href="/sobre">Sobre</a>'
        )
        self.assertEqual(crawler.discover(), [])

    def test_empty_discovery_fails(self):
        crawler = self.make_crawler()
        crawler.fetch_rendered_html = Mock(return_value='<a href="/">Home</a>')
        with self.assertRaisesRegex(RuntimeError, "Nenhum PDF"):
            crawler.run()

    def test_classifies_boituva_from_link_metadata_without_download(self):
        session = Mock()
        crawler = self.make_crawler(session, target_terms=("BOITUVA",))
        result = crawler.classify_document(
            "abc", "https://drive.google.com/file/d/ABC123/view", "Convocação Boituva"
        )
        self.assertEqual(result.status, "match")
        self.assertEqual(result.matched_terms, ["BOITUVA"])
        self.assertIsNone(result.saved_pdf)
        session.get.assert_not_called()

    def test_unrelated_link_is_no_match_without_download(self):
        session = Mock()
        crawler = self.make_crawler(session, target_terms=("BOITUVA",))
        result = crawler.classify_document(
            "abc", "https://example.com/campinas.pdf", "Convocação Campinas"
        )
        self.assertEqual(result.status, "no_match")
        session.get.assert_not_called()

    def test_run_notifies_only_matches(self):
        with TemporaryDirectory() as tmp:
            state = Mock()
            state.load.return_value = {}
            crawler = CismetroCrawler(
                Mock(), Path(tmp), state, Mock(), target_terms=("BOITUVA",)
            )
            crawler.discover = Mock(
                return_value=[("https://example.com/boituva.pdf", "Convocação Boituva")]
            )
            summary = crawler.run()
            self.assertEqual(summary["match"], 1)
            crawler.notifier.notify.assert_called_once()
            state.save.assert_called_once()


if __name__ == "__main__":
    unittest.main()
