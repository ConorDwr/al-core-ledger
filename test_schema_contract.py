"""Dependency-free checks for the AL-Core canonical snake_case schema."""
import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


def parse(path):
    return ast.parse((ROOT / path).read_text(encoding="utf-8"))


def assigned_value(tree, name):
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name
            for target in node.targets
        ):
            return node.value
    raise AssertionError(f"{name} assignment not found")


class CanonicalSchemaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_tree = parse("app.py")
        cls.seed_tree = parse("seed_sample_data.py")
        cls.required_fields = ast.literal_eval(
            assigned_value(cls.app_tree, "REQUIRED_FIELDS")
        )
        cls.protected_fields = ast.literal_eval(
            assigned_value(cls.app_tree, "PROTECTED_FIELDS")
        )

    def test_required_fields_are_snake_case(self):
        for field in self.required_fields:
            self.assertRegex(field, r"^[a-z][a-z0-9_]*$")

    def test_api_protects_all_server_managed_application_fields(self):
        server_managed = {
            "borrower_id", "broker_id", "status", "created_at", "updated_at",
            "ai_result", "ai_deliberated_at", "ai_deliberation_started_at",
            "ai_deliberation_error", "valuation", "decision", "decision_by",
            "decision_at", "token_id", "tx_hash", "settlement", "audit_bundle",
            "audit_hash", "audit_recorded_at", "payment", "sample_data",
            "demo_valuation", "demo_decision",
        }
        self.assertTrue(server_managed.issubset(self.protected_fields))

    def test_seed_profile_uses_only_canonical_profile_fields(self):
        profile_dict = None
        for node in ast.walk(self.seed_tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "set" and node.args and isinstance(node.args[0], ast.Dict):
                    # The profile write is the set() call whose receiver is profile_ref.
                    receiver = node.func.value
                    if isinstance(receiver, ast.Name) and receiver.id == "profile_ref":
                        profile_dict = node.args[0]
                        break
        self.assertIsNotNone(profile_dict)
        keys = {
            key.value for key in profile_dict.keys
            if isinstance(key, ast.Constant) and isinstance(key.value, str)
        }
        allowed_profile_fields = {
            "full_name", "email", "phone", "date_of_birth", "address",
            "consent_given", "consent_at", "created_at", "updated_at",
        }
        self.assertTrue(keys.issubset(allowed_profile_fields))

    def test_seed_has_six_well_formed_sample_rows(self):
        # Resolve the two broker constants referenced by the sample tuples.
        values = {}
        for node in self.seed_tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in {"BROKER_A", "BROKER_B"}:
                        values[target.id] = ast.literal_eval(node.value)

        class Resolve(ast.NodeTransformer):
            def visit_Name(self, node):
                if node.id in values:
                    return ast.copy_location(ast.Constant(values[node.id]), node)
                return node

        rows = ast.literal_eval(Resolve().visit(assigned_value(self.seed_tree, "SAMPLES")))
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(len(row) == 22 for row in rows))

    def test_seed_document_contains_every_required_field(self):
        doc_dict = None
        for node in ast.walk(self.seed_tree):
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "doc"
                for target in node.targets
            ) and isinstance(node.value, ast.Dict):
                doc_dict = node.value
                break
        self.assertIsNotNone(doc_dict)
        keys = {
            key.value for key in doc_dict.keys
            if isinstance(key, ast.Constant) and isinstance(key.value, str)
        }
        self.assertTrue(set(self.required_fields).issubset(keys))

    def test_canonical_loan_helper_rejects_legacy_aliases(self):
        tree = parse("blockchain_routes.py")
        helper = next(
            node for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "_loan_terms"
        )
        namespace = {}
        exec(compile(ast.Module(body=[helper], type_ignores=[]), "<loan-terms>", "exec"), namespace)
        self.assertEqual(
            namespace["_loan_terms"]({
                "requested_loan_amount": 250000,
                "interest_rate": 4.0,
                "term_years": 30,
            }),
            (25000000, 400, 360),
        )
        with self.assertRaises(ValueError):
            namespace["_loan_terms"]({
                "loanAmount": 250000,
                "interestRate": 4.0,
                "loanTerm": 30,
            })

    def test_firestore_rules_use_the_agreed_mobile_collection_fields(self):
        rules = (ROOT / "firestore.rules").read_text(encoding="utf-8")
        self.assertIn("borrower_id", rules)
        self.assertNotIn("owner_id", rules)
        self.assertIn("a.borrower_id", rules)
        self.assertIn("request.resource.data.borrower_id", rules)
        self.assertIn("request.resource.data.sender_id", rules)
        self.assertIn("request.resource.data.application_id", rules)
        self.assertIn("'application_id', 'borrower_id', 'type'", rules)
        self.assertIn("'reference_number'", rules)
        self.assertNotIn("request.resource.data.reference is string", rules)

    def test_emulator_tests_use_snake_case_document_fields(self):
        tests = (ROOT / "test-messaging-rules.mjs").read_text(encoding="utf-8")
        for legacy in (
            "applicationId", "ownerId", "senderId", "fromBorrower",
            "senderName", "sentAt", "storagePath", "uploadedAt",
            "fullName", "dateOfBirth", "consentGiven", "createdAt",
            "updatedAt", "replyEmail", "sampleData",
        ):
            self.assertNotIn(legacy, tests)


if __name__ == "__main__":
    unittest.main()
