import tempfile
import unittest
from pathlib import Path

from cairn.core import Blackboard, NotFoundError, ValidationError


class BlackboardTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.board = Blackboard(Path(self.temp_dir.name) / "test.db")
        self.project = self.board.create_project("Example", "start", "finish")

    def tearDown(self):
        self.board.close()
        self.temp_dir.cleanup()

    def test_entries_share_project_board_and_persist(self):
        self.board.add_entry(self.project["id"], "fact", "Port 80 is open")
        self.board.add_entry(self.project["id"], "intent", "Inspect the web service")
        self.board.add_entry(self.project["id"], "hint", "Check the login page")

        board = self.board.get_board(self.project["id"])
        self.assertEqual([entry["kind"] for entry in board["entries"]], ["fact", "intent", "hint"])
        self.assertEqual(board["entries"][2]["source"], "human")

        self.board.close()
        self.board = Blackboard(Path(self.temp_dir.name) / "test.db")
        self.assertEqual(len(self.board.get_board(self.project["id"])["entries"]), 3)

    def test_completion_updates_project_status(self):
        project = self.board.complete_project(self.project["id"])
        self.assertEqual(project["status"], "completed")

    def test_project_listing_includes_entry_count(self):
        self.board.add_entry(self.project["id"], "fact", "A confirmed finding")
        projects = self.board.list_projects()
        self.assertEqual(len(projects), 1)
        self.assertEqual(projects[0]["id"], self.project["id"])
        self.assertEqual(projects[0]["entry_count"], 1)

    def test_rejects_invalid_project_and_entry(self):
        with self.assertRaises(ValidationError):
            self.board.create_project("", "start", "finish")
        with self.assertRaises(ValidationError):
            self.board.add_entry(self.project["id"], "fact", " ")
        with self.assertRaises(NotFoundError):
            self.board.add_entry("missing", "fact", "finding")


if __name__ == "__main__":
    unittest.main()
