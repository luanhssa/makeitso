import unittest

from makeitso import i18n


class LanguageTest(unittest.TestCase):
    def test_default_is_english(self):
        self.assertEqual(i18n.language(None), "en")
        self.assertEqual(i18n.language({}), "en")
        self.assertEqual(i18n.language({"language": "xx"}), "en")

    def test_configured(self):
        self.assertEqual(i18n.language({"language": "pt-BR"}), "pt-BR")

    def test_tables_have_the_same_keys(self):
        for table in (i18n.PHASE, i18n.RISK, i18n.SEVERITY, i18n.TEXT):
            self.assertEqual(set(table["en"]), set(table["pt-BR"]))
        self.assertEqual(set(i18n.TEXT), set(i18n.LANGUAGES))


if __name__ == "__main__":
    unittest.main()
