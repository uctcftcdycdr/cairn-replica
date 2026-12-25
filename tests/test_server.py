import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from cairn.core import Blackboard
from cairn.server import BlackboardHandler


class BlackboardApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.board = Blackboard(Path(self.temp_dir.name) / "api.db")
        handler = type("TestHandler", (BlackboardHandler,), {"board": self.board})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.board.close()
        self.temp_dir.cleanup()

    def request(self, path, method="GET", payload=None):
        data = None if payload is None else json.dumps(payload).encode()
        request = Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"} if data is not None else {},
        )
        try:
            response = urlopen(request)
        except HTTPError as error:
            return error.code, json.loads(error.read())
        return response.status, json.loads(response.read())

    def test_project_board_entry_and_completion_flow(self):
        status, project = self.request(
            "/projects",
            "POST",
            {"title": "Demo", "origin": "start", "goal": "finish"},
        )
        self.assertEqual(status, 201)
        project_id = project["id"]

        status, fact = self.request(
            f"/projects/{project_id}/facts", "POST", {"content": "A confirmed finding"}
        )
        self.assertEqual(status, 201)
        self.assertEqual(fact["kind"], "fact")

        status, board = self.request(f"/projects/{project_id}/board")
        self.assertEqual(status, 200)
        self.assertEqual(len(board["entries"]), 1)

        status, completed = self.request(f"/projects/{project_id}/complete", "POST")
        self.assertEqual(status, 200)
        self.assertEqual(completed["status"], "completed")

    def test_invalid_json_and_unknown_project_return_errors(self):
        request = Request(
            self.base_url + "/projects",
            data=b"{",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(HTTPError) as raised:
            urlopen(request)
        self.assertEqual(raised.exception.code, 400)
        status, body = self.request("/projects/missing/board")
        self.assertEqual(status, 404)
        self.assertIn("error", body)

    def test_site_assets_and_project_listing_are_served(self):
        for path, expected in (
            ("/", "Cairn — Problem space"),
            ("/app.js", "async function api"),
            ("/style.css", "--green: #315d4c"),
        ):
            with urlopen(self.base_url + path) as response:
                self.assertEqual(response.status, 200)
                self.assertIn("text/", response.headers["Content-Type"])
                self.assertIn(expected, response.read().decode())

        self.board.create_project("Example", "start", "finish")
        status, result = self.request("/projects")
        self.assertEqual(status, 200)
        self.assertEqual(result["projects"][0]["title"], "Example")


if __name__ == "__main__":
    unittest.main()
