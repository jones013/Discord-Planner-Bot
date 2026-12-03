import os
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch


with (
    patch.dict(os.environ, {"DISCORD_TOKEN": "unit-test-token"}),
    patch("dotenv.load_dotenv"),
    patch("database.init_db"),
    patch("discord.Client.run"),
):
    import bot


class TestBot(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.interaction = SimpleNamespace(
            guild_id=1,
            channel_id=2,
            user=SimpleNamespace(id=3),
            response=SimpleNamespace(send_message=AsyncMock()),
        )

    def test_parse_date_accepts_supported_formats_and_rejects_invalid_date(self):
        self.assertEqual(
            bot.parse_date(" 12/10/2026 17:00 "),
            datetime(2026, 12, 10, 17, 0),
        )
        self.assertEqual(bot.parse_date("12/10/2026"), datetime(2026, 12, 10))
        self.assertIsNone(bot.parse_date("02/30/2026"))

    async def test_add_saves_assignment_and_confirms(self):
        with patch.object(bot, "add_event") as add_event:
            await bot.add.callback(
                self.interaction,
                title="Reading",
                due="12/10/2026 17:00",
                remind_at="12/10/2026 16:00",
            )

        add_event.assert_called_once_with(
            1,
            "Reading",
            datetime(2026, 12, 10, 17, 0),
            datetime(2026, 12, 10, 16, 0),
            2,
            3,
        )
        self.interaction.response.send_message.assert_awaited_once_with(
            "Added: Reading\nDue: 12/10/2026 17:00\n"
            "Reminder Set For: 12/10/2026 16:00",
            ephemeral=True,
        )

    async def test_add_rejects_invalid_date(self):
        with patch.object(bot, "add_event") as add_event:
            await bot.add.callback(
                self.interaction,
                title="Reading",
                due="tomorrow",
                remind_at="12/10/2026 16:00",
            )

        add_event.assert_not_called()
        self.interaction.response.send_message.assert_awaited_once_with(
            "Invalid date format. Use MM/DD/YYYY HH:MM",
            ephemeral=True,
        )

    async def test_schedule_lists_assignments_and_statuses(self):
        dates = {
            "due": "2026-12-10T17:00:00",
            "reminder_time": "2026-12-10T16:00:00",
        }
        events = [
            dict(dates, title="Reading", completed=0, reminded=0),
            dict(dates, title="Quiz", completed=0, reminded=1),
            dict(dates, title="Homework", completed=1, reminded=1),
        ]

        with patch.object(bot, "get_events", return_value=events) as get_events:
            await bot.schedule.callback(self.interaction)

        get_events.assert_called_once_with(1, 3)
        send_message = self.interaction.response.send_message
        send_message.assert_awaited_once()
        message = send_message.await_args.args[0]
        self.assertIn("**1.** Reading (Pending)", message)
        self.assertIn("**2.** Quiz (Reminder Sent)", message)
        self.assertIn("**3.** Homework (Completed ✅)", message)
        self.assertIn("Due: `12/10/2026 17:00`", message)
        self.assertIn("Alert at: `12/10/2026 16:00`", message)
        self.assertTrue(send_message.await_args.kwargs["ephemeral"])

    async def test_schedule_reports_empty_queue(self):
        with patch.object(bot, "get_events", return_value=[]):
            await bot.schedule.callback(self.interaction)

        self.interaction.response.send_message.assert_awaited_once_with(
            "No assignments yet.",
            ephemeral=True,
        )

    async def test_delete_removes_selected_assignment_and_confirms(self):
        events = [{"id": 41, "title": "Reading"}, {"id": 42, "title": "Quiz"}]

        with (
            patch.object(bot, "get_events", return_value=events),
            patch.object(bot, "delete_event") as delete_event,
        ):
            await bot.delete.callback(self.interaction, number=2)

        delete_event.assert_called_once_with(42, 1, 3)
        self.interaction.response.send_message.assert_awaited_once_with(
            "Deleted: Quiz",
            ephemeral=True,
        )

    async def test_delete_rejects_invalid_queue_number(self):
        events = [{"id": 41, "title": "Reading"}]

        with (
            patch.object(bot, "get_events", return_value=events),
            patch.object(bot, "delete_event") as delete_event,
        ):
            await bot.delete.callback(self.interaction, number=2)

        delete_event.assert_not_called()
        self.interaction.response.send_message.assert_awaited_once_with(
            "Invalid number. Use /schedule to see your queue.",
            ephemeral=True,
        )

    async def test_complete_marks_selected_assignment_complete(self):
        events = [
            {"id": 41, "title": "Reading", "completed": 0},
            {"id": 42, "title": "Networking homework", "completed": 0},
        ]

        with (
            patch.object(bot, "get_events", return_value=events) as get_events,
            patch.object(bot, "complete_event") as complete_event,
        ):
            await bot.complete.callback(self.interaction, number=2)

        get_events.assert_called_once_with(1, 3)
        complete_event.assert_called_once_with(42, 1, 3)
        self.interaction.response.send_message.assert_awaited_once_with(
            "✅ Marked complete: **Networking homework**",
            ephemeral=True,
        )

    async def test_complete_rejects_invalid_queue_number(self):
        events = [{"id": 41, "title": "Reading", "completed": 0}]

        with (
            patch.object(bot, "get_events", return_value=events),
            patch.object(bot, "complete_event") as complete_event,
        ):
            await bot.complete.callback(self.interaction, number=2)

        complete_event.assert_not_called()
        self.interaction.response.send_message.assert_awaited_once_with(
            "Invalid number. Use /schedule to see your queue.",
            ephemeral=True,
        )

    async def test_complete_reports_already_completed_assignment(self):
        events = [{"id": 41, "title": "Reading", "completed": 1}]

        with (
            patch.object(bot, "get_events", return_value=events),
            patch.object(bot, "complete_event") as complete_event,
        ):
            await bot.complete.callback(self.interaction, number=1)

        complete_event.assert_not_called()
        self.interaction.response.send_message.assert_awaited_once_with(
            "`Reading` is already marked as complete!",
            ephemeral=True,
        )

    async def test_check_due_dates_sends_and_records_reminder(self):
        event = {
            "id": 41,
            "title": "Reading",
            "channel_id": 2,
            "user_id": 3,
            "due": "2026-12-10T17:00:00",
        }
        channel = Mock(spec=bot.discord.abc.Messageable)
        channel.send = AsyncMock()

        with (
            patch.object(bot, "get_due_events", return_value=[event]),
            patch.object(bot.client, "get_channel", return_value=channel),
            patch.object(bot, "mark_reminded") as mark_reminded,
        ):
            await bot.check_due_dates.coro()

        channel.send.assert_awaited_once_with(
            "<@3> **Reminder:** Assignment `Reading` is due now!\n"
            "Final deadline is: 12/10/2026 17:00"
        )
        mark_reminded.assert_called_once_with(41)

    async def test_on_ready_starts_reminders_and_syncs_commands(self):
        with (
            patch.object(bot.check_due_dates, "is_running", return_value=False),
            patch.object(bot.check_due_dates, "start") as start,
            patch.object(bot.tree, "sync", new_callable=AsyncMock) as sync,
        ):
            await bot.on_ready()

        start.assert_called_once_with()
        sync.assert_awaited_once_with()