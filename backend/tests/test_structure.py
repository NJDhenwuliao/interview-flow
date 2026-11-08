"""Package moves must preserve imports, resource reads and public launchers."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import MagicMock, Mock

from backend.core.config import Settings
from backend.core.paths import BACKEND_ROOT, PROJECT_ROOT
from backend.infrastructure.models.chat_gateway import KeyVault, ModelGateway
from backend.workers.answers import process_one


@contextmanager
def another_working_directory():
    previous = Path.cwd()
    with tempfile.TemporaryDirectory() as directory:
        try:
            os.chdir(directory)
            yield Path(directory)
        finally:
            os.chdir(previous)


class StructureTests(unittest.TestCase):
    def test_all_implementation_modules_import_without_external_io(self):
        modules = ["backend.main", "backend.application"]
        for folder in ("core", "infrastructure", "modules", "workers", "cli"):
            for path in (BACKEND_ROOT / folder).rglob("*.py"):
                if path.name != "__init__.py":
                    modules.append("backend." + ".".join(path.relative_to(BACKEND_ROOT).with_suffix("").parts))
        code = textwrap.dedent("""
            import importlib, json, sys
            from unittest.mock import patch
            sys.path.insert(0, sys.argv[1])
            def forbidden(*args, **kwargs):
                raise AssertionError("Import attempted external IO")
            with patch("sqlalchemy.create_engine", side_effect=forbidden), \\
                 patch("psycopg.connect", side_effect=forbidden), \\
                 patch("socket.socket.connect", side_effect=forbidden), \\
                 patch("httpx.Client.request", side_effect=forbidden):
                for module in json.loads(sys.argv[2]):
                    importlib.import_module(module)
        """)
        with another_working_directory() as directory:
            result = subprocess.run(
                [sys.executable, "-c", code, str(PROJECT_ROOT), json.dumps(sorted(modules))],
                cwd=directory, capture_output=True, text=True, timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_gateway_prompts_and_default_upload_root_ignore_working_directory(self):
        gateway = ModelGateway(KeyVault(None))
        gateway.call = Mock(side_effect=[
            ('{"is_interview":false}', {}),
            ('{"text":"自编面经：解释事务隔离","warnings":[]}', {}),
        ])
        with another_working_directory():
            self.assertEqual(Path(Settings().upload_root), PROJECT_ROOT / "uploads")
            result, _ = gateway.extract({}, "自编内容")
            self.assertFalse(result.is_interview)
            recognized, _ = gateway.transcribe({}, [])
            self.assertIn("事务隔离", recognized.text)
        for call in gateway.call.call_args_list:
            self.assertGreater(len(call.args[1][0]["content"]), 100)

    def test_answer_worker_reads_prompt_and_persists_success_after_move(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        connection.scalar.side_effect = [
            {"id": "offline-job", "lease_token": "offline-lease", "title": "自编问题", "evidence": []},
            True,
        ]
        gateway = Mock()
        gateway.call.return_value = (
            json.dumps({"coverage": "insufficient", "limitations": "资料不足", "sections": []}), {},
        )
        with another_working_directory():
            self.assertTrue(process_one(engine, gateway))
        gateway.call.assert_called_once()
        persisted = connection.scalar.call_args.args[1]
        self.assertIsNone(persisted["error"])
        self.assertEqual(json.loads(persisted["result"])["coverage"], "insufficient")

    def test_original_launchers_and_new_cli_modules_keep_help(self):
        # --help exits before any credential check, database access or paid request.
        for module in (
            "backend.extraction_worker", "backend.answer_worker", "backend.retrieval_worker",
            "backend.provision_runtime", "backend.maintenance_upgrade",
            "backend.cli.provision_runtime", "backend.cli.maintenance_upgrade",
        ):
            with self.subTest(module=module):
                result = subprocess.run(
                    [sys.executable, "-m", module, "--help"], cwd=PROJECT_ROOT,
                    capture_output=True, text=True, timeout=60,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("usage:", result.stdout)

    def test_alembic_history_loads_from_root_and_another_working_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            for cwd in (PROJECT_ROOT, Path(directory)):
                with self.subTest(cwd=str(cwd)):
                    result = subprocess.run(
                        [sys.executable, "-m", "alembic", "-c", str(BACKEND_ROOT / "alembic.ini"), "heads"],
                        cwd=cwd, capture_output=True, text=True, timeout=60,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("0031_resume_asset_retention (head)", result.stdout)

    def test_migration_environment_resolves_database_config_before_connecting(self):
        # Exercise env.py itself; "heads" only reads revision files.
        code = textwrap.dedent("""
            import sys
            from unittest.mock import patch
            from alembic import command
            from alembic.config import Config
            class ReachedEngine(Exception):
                pass
            with patch("sqlalchemy.create_engine", side_effect=ReachedEngine):
                try:
                    command.current(Config(sys.argv[1]))
                except ReachedEngine:
                    pass
                else:
                    raise AssertionError("Migration environment did not reach engine creation")
        """)
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-c", code, str(BACKEND_ROOT / "alembic.ini")],
                cwd=directory, capture_output=True, text=True, timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_migration_environment_resolves_database_config_before_connecting(self):
        # Exercise env.py itself; "heads" only reads revision files.
        code = textwrap.dedent("""
            import sys
            from unittest.mock import patch
            from alembic import command
            from alembic.config import Config
            class ReachedEngine(Exception):
                pass
            with patch("sqlalchemy.create_engine", side_effect=ReachedEngine):
                try:
                    command.current(Config(sys.argv[1]))
                except ReachedEngine:
                    pass
                else:
                    raise AssertionError("Migration environment did not reach engine creation")
        """)
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-c", code, str(BACKEND_ROOT / "alembic.ini")],
                cwd=directory, capture_output=True, text=True, timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
