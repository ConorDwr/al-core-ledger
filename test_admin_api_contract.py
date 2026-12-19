"""Dependency-free source-contract checks for the AL-Core admin API."""
import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent


def parse(filename):
    return ast.parse((ROOT / filename).read_text(encoding="utf-8"))


def assigned(tree, name):
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name
            for target in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} assignment not found")


class AdminApiContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_tree = parse("app.py")
        cls.roles_tree = parse("assign_roles.py")
        cls.functions = {
            node.name: node for node in cls.app_tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

    def test_admin_is_a_valid_assignable_role(self):
        self.assertIn("admin", assigned(self.roles_tree, "VALID_ROLES"))

    def test_admin_user_listing_is_admin_protected(self):
        function = self.functions["list_admin_users"]
        decorators = [ast.unparse(item) for item in function.decorator_list]
        self.assertTrue(any("require_auth(roles=('admin',))" in item for item in decorators))
        self.assertTrue(any('/admin/users' in item for item in decorators))

    def test_admin_user_listing_iterates_all_firebase_user_pages(self):
        source = ast.unparse(self.functions["list_admin_users"])
        self.assertIn("auth.list_users().iterate_all()", source)

    def test_admin_status_route_is_admin_protected_and_patch_enabled(self):
        function = self.functions["update_admin_user_status"]
        decorators = [ast.unparse(item) for item in function.decorator_list]
        self.assertTrue(any("require_auth(roles=('admin',))" in item for item in decorators))
        self.assertTrue(any('/admin/users/<uid>/status' in item for item in decorators))
        source = ast.unparse(function)
        self.assertIn("uid == g.user['uid']", source)
        self.assertIn('auth.update_user(uid, disabled=disabled)', source)
        self.assertIn('auth.revoke_refresh_tokens(uid)', source)

    def test_admin_cors_includes_both_al_web_origins(self):
        origins = assigned(self.app_tree, "ADMIN_CORS_ORIGINS")
        self.assertEqual(origins, [
            "http://localhost:5173",
            "https://al-web-drab.vercel.app",
        ])


if __name__ == "__main__":
    unittest.main()
