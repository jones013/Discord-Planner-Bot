"""Unit tests for SQLite persistence and isolation logic in database.py."""
import sqlite3
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import database


class TestDatabase(unittest.TestCase):
    """Test suite for database CRUD operations, reminders, and user isolation."""
    def setUp(self):
        """Initialize an isolated temporary SQLite database before each test."""
        folder = self.enterContext(TemporaryDirectory())
        self.test_db = Path(folder) / "test_events.db"
        self.enterContext(patch.object(database, "DB_PATH", self.test_db))

        real_connect = sqlite3.connect

        def connect_for_test(*args, **kwargs):
            connection = real_connect(*args, **kwargs)
            self.addCleanup(connection.close)
            return connection

        self.enterContext(
            patch.object(database.sqlite3, "connect", side_effect=connect_for_test)
        )
        database.init_db()

    def _add_assignment(
        self, title="Reading", guild_id=1, user_id=3, reminder_time=None
    ):
        """Helper method to insert a sample assignment into the test database."""
        if reminder_time is None:
            reminder_time = datetime(2026, 12, 10, 16, 0)

        return database.add_event(
            guild_id=guild_id,
            title=title,
            due=datetime(2026, 12, 10, 17, 0),
            reminder_time=reminder_time,
            channel_id=2,
            user_id=user_id,
        )

    def test_init_db_creates_events_table(self):
        """Verify init_db creates the expected events table in SQLite."""
        with closing(sqlite3.connect(self.test_db)) as connection:
            table = connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name = 'events'"
            ).fetchone()

        self.assertEqual(table, ("events",))

    def test_add_event_saves_assignment(self):
        """Verify add_event persists all assignment fields accurately."""
        event_id = self._add_assignment()

        events = database.get_events(guild_id=1, user_id=3)

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["id"], event_id)
        self.assertEqual(events[0]["title"], "Reading")
        self.assertEqual(events[0]["due"], "2026-12-10T17:00:00")
        self.assertEqual(events[0]["reminder_time"], "2026-12-10T16:00:00")
        self.assertEqual(events[0]["channel_id"], 2)

    def test_get_events_returns_only_assignments_for_user_and_server(self):
        """Verify get_events enforces multi-user and multi-server isolation."""
        own_id = self._add_assignment(title="My assignment")
        self._add_assignment(title="Another user's assignment", user_id=4)
        self._add_assignment(title="Another server's assignment", guild_id=9)

        events = database.get_events(guild_id=1, user_id=3)

        self.assertEqual([event["id"] for event in events], [own_id])

    def test_get_due_events_returns_only_pending_reminders(self):
        """Verify get_due_events excludes future, already reminded, and completed tasks."""
        due_id = self._add_assignment(title="Ready for reminder")
        self._add_assignment(
            title="Future reminder",
            reminder_time=datetime(2026, 12, 10, 16, 30),
        )

        reminded_id = self._add_assignment(title="Already reminded")
        database.mark_reminded(reminded_id)

        completed_id = self._add_assignment(title="Already completed")
        database.complete_event(completed_id, guild_id=1, user_id=3)

        with patch.object(database, "datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 10, 16, 0)
            events = database.get_due_events()

        self.assertEqual([event["id"] for event in events], [due_id])

    def test_delete_event_requires_matching_user_and_server(self):
        """Verify delete_event only deletes an assignment when guild_id and user_id match."""
        event_id = self._add_assignment()

        database.delete_event(event_id, guild_id=1, user_id=4)
        database.delete_event(event_id, guild_id=9, user_id=3)
        events = database.get_events(guild_id=1, user_id=3)
        self.assertEqual([event["id"] for event in events], [event_id])

        database.delete_event(event_id, guild_id=1, user_id=3)

        self.assertEqual(database.get_events(guild_id=1, user_id=3), [])

    def test_mark_reminded_saves_reminder_status(self):
        """Verify mark_reminded updates the reminded flag from 0 to 1."""
        event_id = self._add_assignment()
        event = database.get_events(guild_id=1, user_id=3)[0]
        self.assertEqual(event["reminded"], 0)

        database.mark_reminded(event_id)

        event = database.get_events(guild_id=1, user_id=3)[0]
        self.assertEqual(event["reminded"], 1)

    def test_complete_event_marks_assignment_complete(self):
        """Verify complete_event updates the completed flag from 0 to 1."""
        event_id = self._add_assignment()
        event = database.get_events(guild_id=1, user_id=3)[0]
        self.assertEqual(event["completed"], 0)

        database.complete_event(event_id, guild_id=1, user_id=3)

        event = database.get_events(guild_id=1, user_id=3)[0]
        self.assertEqual(event["completed"], 1)

    def test_complete_event_requires_matching_user_and_server(self):
        """Verify complete_event cannot modify another user's or server's assignment."""
        event_id = self._add_assignment()

        database.complete_event(event_id, guild_id=1, user_id=4)
        database.complete_event(event_id, guild_id=9, user_id=3)

        event = database.get_events(guild_id=1, user_id=3)[0]
        self.assertEqual(event["completed"], 0)
