import unittest

from app.services.continuous_pdf_expectations import _scan,require_persisted_counts


class IndependentContinuousPdfTests(unittest.TestCase):
    def test_exact_status_markers_dont_count_suffix_twice(self):
        value=_scan("Name  Adjudicat  Code\n  No adjudicat\n  No ha participat  \n","award")
        self.assertEqual(value["rows"],3)
        self.assertEqual(value["assignments"],1)
        self.assertEqual(value["by_status"]["No ha participat"],1)

    def test_ambiguous_and_empty_outputs_are_not_zero_awards(self):
        for text in ("Name  Adjudicat  No adjudicat", "summary from an unknown layout"):
            with self.assertRaises(ValueError):_scan(text,"award")

    def test_positions_count_independent_anchors(self):
        self.assertEqual(_scan("CITY - 46001234 - School\nCITY - 03005678 - School\n","positions"),{"rows":2})
        with self.assertRaises(ValueError):_scan("46001234", "positions")

    def test_omissions_and_invented_availability_block_promotion(self):
        with self.assertRaisesRegex(ValueError,"stored_counts"):
            require_persisted_counts({"slot":"maestros","rows":3,"assignments":1,"by_status":{"Adjudicat":1}},
                                     {"rows":2,"assignments":1,"by_status":{"Adjudicat":1}})
        with self.assertRaisesRegex(ValueError,"unverified_availability"):
            require_persisted_counts({"slot":"puestos_provisionales","rows":2},
                                     {"rows":2,"unexpected_availability":1})
