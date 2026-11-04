"""Focused diagnostics tests; no database writes or model calls."""
import unittest
from unittest.mock import MagicMock

from backend.cli.maintenance_upgrade import require_exclusive_database, disconnect_idle_pgadmin


class MigrationConnectionsTests(unittest.TestCase):
    def test_no_matching_idle_pgadmin_never_calls_termination(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        connection.execute.return_value.mappings.return_value.first.return_value = None
        self.assertFalse(disconnect_idle_pgadmin(engine, 57980))
        connection.scalar.assert_not_called()

    def test_idle_pgadmin_is_rechecked_with_same_backend_identity(self):
        engine = MagicMock()
        connection = engine.begin.return_value.__enter__.return_value
        connection.execute.return_value.mappings.return_value.first.return_value = dict(pid=57980, backend_start="same-backend")
        connection.scalar.return_value = True
        self.assertTrue(disconnect_idle_pgadmin(engine, 57980))
        parameters = connection.scalar.call_args.args[1]
        self.assertEqual(parameters, {"pid": 57980, "started": "same-backend"})

    def test_idle_client_is_named_and_blocks_before_upgrade(self):
        engine = MagicMock()
        engine.connect.return_value.__enter__.return_value.execute.return_value.mappings.return_value.all.return_value = [
            dict(pid=123, usename="postgres", application_name="DataGrip\nconsole", state="idle", backend_type="client backend")
        ]
        with self.assertRaises(SystemExit) as error:
            require_exclusive_database(engine)
        message = str(error.exception)
        self.assertIn("PID=123", message)
        self.assertIn("DataGripconsole", message)
        self.assertIn("idle", message)
        self.assertIn("未执行备份或升级", message)
        with self.assertRaises(SystemExit) as error:
            require_exclusive_database(engine, backup_verified=True)
        self.assertIn("备份已核验并保留", str(error.exception))

    def test_no_other_connections_allows_migration_to_continue(self):
        engine = MagicMock()
        engine.connect.return_value.__enter__.return_value.execute.return_value.mappings.return_value.all.return_value = []
        require_exclusive_database(engine)
