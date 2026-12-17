"""Тесты состояния desktop-клиентов (последний вид и размер окна)."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from desktop import runtime, runner


class ViewStateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.config_dir = Path(self._tmp.name) / "TeaLarder"
        self.config_dir.mkdir(parents=True)
        patcher = patch("desktop.runtime.config_dir", return_value=self.config_dir)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.config_path = self.config_dir / "config.json"

    def _write(self, data: dict) -> None:
        self.config_path.write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8"
        )

    def test_defaults_without_config(self):
        self.assertEqual(runtime.client_last_view(), "showcase")
        self.assertIsNone(runtime.client_window_size())

    def test_save_view_and_size_preserves_other_keys(self):
        self._write({"mode": "local", "base_url": "http://127.0.0.1:8000"})
        runtime.save_view_state(view="table", size=(1280, 800))
        data = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertEqual(data["last_view"], "table")
        self.assertEqual(data["window_size"], {"width": 1280, "height": 800})
        self.assertEqual(data["mode"], "local")
        self.assertEqual(data["base_url"], "http://127.0.0.1:8000")
        self.assertEqual(runtime.client_last_view(), "table")
        self.assertEqual(runtime.client_window_size(), (1280, 800))

    def test_invalid_values_are_ignored(self):
        self._write(
            {
                "last_view": "unknown",
                "window_size": {"width": "big", "height": True},
            }
        )
        self.assertEqual(runtime.client_last_view(), "showcase")
        self.assertIsNone(runtime.client_window_size())
        runtime.save_view_state(view="nope", size=(10, 10))
        data = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.assertEqual(data["last_view"], "unknown")
        self.assertEqual(data["window_size"], {"width": "big", "height": True})

    def test_broken_config_falls_back_to_defaults(self):
        self.config_path.write_text("{not json", encoding="utf-8")
        self.assertEqual(runtime.client_last_view(), "showcase")
        self.assertIsNone(runtime.client_window_size())

    def test_runner_normalizes_view_names(self):
        self.assertEqual(runner.normalize_view("showcase"), "showcase")
        self.assertEqual(runner.normalize_view("table"), "table")
        self.assertIsNone(runner.normalize_view("local"))
        self.assertIsNone(runner.normalize_view(None))


class RunnerSwitchTests(unittest.TestCase):
    def _run(self, preferred, config_data=None):
        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / "TeaLarder"
            config_dir.mkdir(parents=True)
            if config_data is not None:
                (config_dir / "config.json").write_text(
                    json.dumps(config_data, ensure_ascii=False),
                    encoding="utf-8",
                )
            with patch(
                "desktop.runtime.config_dir", return_value=config_dir
            ):
                created: list[str] = []

                class FakeShell:
                    def __init__(
                        self,
                        session,
                        config=None,
                        account=None,
                        initial_view="showcase",
                    ):
                        created.append(initial_view)

                    def update_idletasks(self):
                        pass

                    def mainloop(self):
                        pass

                with patch(
                    "desktop.client.run_startup",
                    return_value=({"mode": "local"}, None, None),
                ), patch(
                    "desktop.showcase.load_credentials",
                    side_effect=OSError("no creds"),
                ), patch(
                    "desktop.showcase.build_session",
                    side_effect=lambda *a, **k: requests.Session(),
                ), patch(
                    "desktop.client.stop_local_server"
                ), patch(
                    "desktop.runner._reset_tk_globals"
                ), patch(
                    "desktop.runner.runtime.signal_switch_ready"
                ), patch(
                    "desktop.view.TeaShell", FakeShell
                ):
                    result = runner.run_desktop(preferred)

                self.assertEqual(result, 0)
                return created, runtime.client_last_view()

    def test_runner_opens_preferred_view_in_single_shell(self):
        created, last_view = self._run("table")
        self.assertEqual(created, ["table"])
        self.assertEqual(last_view, "table")

    def test_runner_uses_last_view_from_config(self):
        created, last_view = self._run(
            None, config_data={"mode": "local", "last_view": "table"}
        )
        self.assertEqual(created, ["table"])
        self.assertEqual(last_view, "table")


class ShellSwitchTests(unittest.TestCase):
    def test_modes_switch_in_one_window_and_keep_size(self):
        try:
            import tkinter as tk

            probe = tk.Tk()
            probe.withdraw()
            probe.destroy()
        except Exception as exc:  # noqa: BLE001 — тест не для headless-среды
            self.skipTest(f"нет графического дисплея: {exc}")

        import requests

        from desktop import showcase, table
        from desktop.view import TeaShell

        with tempfile.TemporaryDirectory() as tmp:
            config_dir = Path(tmp) / "TeaLarder"
            config_dir.mkdir(parents=True)
            with patch(
                "desktop.runtime.config_dir", return_value=config_dir
            ), patch.object(
                showcase, "fetch_teas_stream", lambda *a, **k: iter(())
            ), patch.object(
                table, "fetch_all", lambda *a, **k: ([], 0)
            ):
                shell = TeaShell(
                    requests.Session(),
                    config={"mode": "local"},
                    initial_view="showcase",
                )
                try:
                    self._pump(shell, 0.35)
                    show = shell._current_view
                    self.assertEqual(shell._current_name, "showcase")
                    root_id = shell.winfo_id()
                    show._only_available = True
                    show.geometry("1300x760")
                    self._pump(shell, 0.25)
                    size = (shell.winfo_width(), shell.winfo_height())
                    self.assertEqual(size, (1300, 760))

                    show.nav_button.invoke()
                    self._pump(shell, 0.7)
                    self.assertEqual(shell._current_name, "table")
                    self.assertEqual(shell.winfo_id(), root_id)
                    self.assertEqual(
                        (shell.winfo_width(), shell.winfo_height()), size
                    )
                    self.assertFalse(show.winfo_ismapped())
                    self.assertIs(shell._views["showcase"], show)

                    shell._current_view.nav_button.invoke()
                    self._pump(shell, 0.7)
                    self.assertEqual(shell._current_name, "showcase")
                    self.assertIs(shell._current_view, show)
                    self.assertTrue(show._only_available)
                    self.assertEqual(
                        (shell.winfo_width(), shell.winfo_height()), size
                    )
                finally:
                    shell.close_window()
                    self._pump(shell, 0.05)
                stored = json.loads(
                    (config_dir / "config.json").read_text(encoding="utf-8")
                )
                self.assertEqual(stored["last_view"], "showcase")
                self.assertEqual(
                    stored["window_size"],
                    {"width": size[0], "height": size[1]},
                )

    @staticmethod
    def _pump(app, seconds: float) -> None:
        end = time.time() + seconds
        while time.time() < end:
            app.update()
            time.sleep(0.01)


if __name__ == "__main__":
    unittest.main()
