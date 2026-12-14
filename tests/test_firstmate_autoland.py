import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from firstmate_sync_main import Stopped, complete_pending, needs_manual_deployment, synchronize


class FirstmateAutolandTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.upstream = self.root / "upstream"
        self.clone = self.root / "deployed"
        self.state = self.root / "landing.json"
        self.upstream.mkdir()
        self.git(self.upstream, "init", "-q", "-b", "main")
        self.git(self.upstream, "config", "user.name", "Test")
        self.git(self.upstream, "config", "user.email", "test@example.invalid")
        (self.upstream / "README.md").write_text("base\n")
        self.git(self.upstream, "add", ".")
        self.git(self.upstream, "commit", "-qm", "base")
        self.git(self.root, "clone", "-q", str(self.upstream), str(self.clone))
        self.old = self.git(self.clone, "rev-parse", "HEAD")

    def git(self, directory, *args):
        return subprocess.run(
            ("git", *args), cwd=directory, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, name, content):
        path = self.upstream / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        self.git(self.upstream, "add", ".")
        self.git(self.upstream, "commit", "-qm", f"change {name}")
        return self.git(self.upstream, "rev-parse", "HEAD")

    def test_fast_forward_and_manual_guards(self):
        target = self.commit("docs/note.md", "note\n")
        synchronize(self.clone, self.state)
        self.assertEqual(self.git(self.clone, "rev-parse", "HEAD"), target)
        self.assertEqual(json.loads(self.state.read_text()), {"deployed": target})

        self.assertTrue(needs_manual_deployment("bin/fm-pr-merge.sh"))
        self.assertTrue(needs_manual_deployment("scripts/firstmate_sync_main.py"))
        self.assertTrue(needs_manual_deployment("docs/local-dev/firstmate-sync-main.service"))

        manual_target = self.commit("bin/fm-pr-merge.sh", "#!/usr/bin/env bash\n")
        with self.assertRaises(Stopped):
            synchronize(self.clone, self.state)
        self.assertEqual(self.git(self.clone, "rev-parse", "HEAD"), target)

        self.git(self.clone, "fetch", "--quiet", "origin", "main")
        self.git(self.clone, "merge", "--ff-only", manual_target)
        complete_pending(self.clone, self.state, manual_target)
        self.assertEqual(json.loads(self.state.read_text()), {"deployed": manual_target})


if __name__ == "__main__":
    unittest.main()
