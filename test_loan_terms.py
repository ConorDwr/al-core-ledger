import unittest

from blockchain_routes import _loan_terms


class LoanTermsTests(unittest.TestCase):

    def test_canonical_snake_case_fields(self):
        application = {
            "requested_loan_amount": 250000,
            "interest_rate": 4.0,
            "term_years": 30,
        }
        self.assertEqual(_loan_terms(application), (25000000, 400, 360))

    def test_default_interest_and_term(self):
        application = {"requested_loan_amount": 200000}
        self.assertEqual(_loan_terms(application), (20000000, 400, 360))

    def test_missing_loan_amount(self):
        with self.assertRaises(ValueError):
            _loan_terms({})

    def test_invalid_loan_amount(self):
        with self.assertRaises(ValueError):
            _loan_terms({"requested_loan_amount": 0})

    def test_legacy_camel_case_is_not_accepted(self):
        application = {
            "loanAmount": 250000,
            "interestRate": 4.0,
            "loanTerm": 30,
        }
        with self.assertRaises(ValueError):
            _loan_terms(application)


if __name__ == "__main__":
    unittest.main()
