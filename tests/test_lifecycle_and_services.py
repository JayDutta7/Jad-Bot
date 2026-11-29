"""Automated tests for application startup/shutdown, scheduler, expenses, memory, and RAG."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from src.core.bot import WakeUpBot
from src.core.scheduler import MultiPhaseScheduler, get_scheduler, reset_scheduler
from src.data.database import DatabaseManager
from src.services.expenses import ExpenseService
from src.services.memory import MemoryService
from src.services.rag import DocumentRAGService
from src.services.reminders import ReminderService


class TestLifecycleAndServices(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "lifecycle.db")
        DatabaseManager.reset_instances(self.db_path)
        reset_scheduler()

    def tearDown(self):
        reset_scheduler()
        DatabaseManager.reset_instances(self.db_path)
        self.temp_dir.cleanup()

    def test_bot_and_scheduler_startup_shutdown(self):
        bot = WakeUpBot(db_path=self.db_path)
        sched1 = get_scheduler(bot_controller=bot)
        sched2 = get_scheduler(bot_controller=bot)
        self.assertIs(sched1, sched2)  # True singleton

        sched1.start()
        sched1.shutdown()
        bot.shutdown()
        self.assertTrue(bot._stop_event.is_set())

    def test_expenses_validation_and_monthly_summary(self):
        exp_db = os.path.join(self.temp_dir.name, "exp.db")
        svc = ExpenseService(db_path=exp_db)

        with self.assertRaises(ValueError):
            svc.log_expense(amount=-10, category="Food")
        with self.assertRaises(ValueError):
            svc.log_expense(amount=50, category="")

        row_id = svc.log_expense(amount=120.50, category="Coffee", description="Matcha")
        self.assertGreater(row_id, 0)

        now = svc._now()
        summary = svc.get_monthly_summary(now.year, now.month)
        self.assertAlmostEqual(summary["total_spent"], 120.50, places=2)
        self.assertIn("Coffee", summary["by_category"])

        with self.assertRaises(ValueError):
            svc.get_monthly_summary(2026, 13)

    def test_reminders_add_complete_and_shutdown(self):
        rem_db = os.path.join(self.temp_dir.name, "rem.db")
        svc = ReminderService(db_path=rem_db)
        try:
            future_dt = svc._now() + timedelta(minutes=30)
            rem_id = svc.add_reminder("Drink water", future_dt)
            pending = svc.list_pending_reminders()
            self.assertTrue(any(r["id"] == rem_id for r in pending))

            svc.complete_reminder(rem_id)
            pending_after = svc.list_pending_reminders()
            self.assertFalse(any(r["id"] == rem_id for r in pending_after))
        finally:
            svc.shutdown()

    def test_memory_service_sqlite_fallback_save_and_recall(self):
        mem_db = os.path.join(self.temp_dir.name, "mem.db")
        with patch("src.services.memory.CHROMA_AVAILABLE", False):
            mem = MemoryService(db_dir=self.temp_dir.name, fallback_db=mem_db)
            mem_id = mem.save_memory("Boss prefers green tea at 4 PM", category="habits")
            self.assertTrue(len(mem_id) > 0)
            recalled = mem.recall_memories("green tea")
            self.assertEqual(len(recalled), 1)
            self.assertIn("green tea", recalled[0])

    def test_rag_rejects_non_pdf_and_traversal_paths(self):
        rag = DocumentRAGService(db_dir=self.temp_dir.name, allowed_doc_dirs=[self.temp_dir.name])
        with patch.object(rag, "pypdf_available", True), patch.object(rag, "chroma_available", True):
            self.assertEqual(rag.ingest_pdf("/etc/passwd", "passwd"), 0)
            self.assertEqual(rag.ingest_pdf(os.path.join(self.temp_dir.name, "notes.txt"), "notes"), 0)


if __name__ == "__main__":
    unittest.main()
