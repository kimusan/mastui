from unittest.mock import MagicMock, patch

import pytest
from textual.app import App
from textual.widgets import Collapsible, ListView

from mastui.app import Mastui
from mastui.config import (
    Config,
    make_remote_timeline_id,
    normalize_timeline_order,
)
from mastui.config_screen import ConfigScreen, TimelineOrderRow
from mastui.timeline import Timeline, Timelines


class MockOrderConfigApp(App):
    """Test app fixture for exercising ConfigScreen timeline ordering."""

    CSS_PATH = Mastui.CSS_PATH
    ssl_verify = True

    def __init__(self, config: Config):
        super().__init__()
        self.config = config
        self.cache = None
        self.api = MagicMock()
        self.keybind_manager = MagicMock()

    def on_mount(self):
        self.push_screen(ConfigScreen())

    def prune_cache(self):
        return 0


def test_timeline_order_defaults_normalization_and_persistence(tmp_path):
    profile_dir = tmp_path / "user@home.social"
    profile_dir.mkdir()
    cfg = Config(profile_dir)

    assert cfg.get_ordered_timeline_ids() == [
        "home",
        "local",
        "notifications",
        "federated",
        "direct",
    ]

    remote_id = make_remote_timeline_id("fosstodon.org", "local")
    cfg.remote_timelines = [{"host": "fosstodon.org", "scope": "local", "enabled": True}]
    # New remote should insert before direct by default
    assert cfg.get_ordered_timeline_ids() == [
        "home",
        "local",
        "notifications",
        "federated",
        remote_id,
        "direct",
    ]

    cfg.timeline_order = [
        remote_id,
        "direct",
        "home",
        "notifications",
        "federated",
        "local",
    ]
    cfg.save_config()

    reloaded = Config(profile_dir)
    assert reloaded.timeline_order == [
        remote_id,
        "direct",
        "home",
        "notifications",
        "federated",
        "local",
    ]

    # Removing the remote cleans it up while keeping the rest of the custom order
    normalized_after_delete = normalize_timeline_order(reloaded.timeline_order, [])
    assert normalized_after_delete == [
        "direct",
        "home",
        "notifications",
        "federated",
        "local",
    ]


def test_timelines_compose_respects_custom_order(tmp_path):
    profile_dir = tmp_path / "user@home.social"
    profile_dir.mkdir()
    cfg = Config(profile_dir)
    cfg.home_timeline_enabled = True
    cfg.local_timeline_enabled = True
    cfg.notifications_timeline_enabled = False
    cfg.federated_timeline_enabled = True
    cfg.direct_timeline_enabled = True
    remote_id = make_remote_timeline_id("fosstodon.org", "local")
    cfg.remote_timelines = [{"host": "fosstodon.org", "scope": "local", "enabled": True}]
    cfg.timeline_order = [
        remote_id,
        "direct",
        "federated",
        "local",
        "notifications",
        "home",
    ]
    cfg.save_config()

    class DummyApp(App):
        def __init__(self, config):
            super().__init__()
            self.config = config

    app = DummyApp(cfg)
    with patch.object(Timelines, "app", new=app):
        composed = list(Timelines().compose())
        assert [w.id for w in composed] == [
            remote_id,
            "direct",
            "federated",
            "local",
            "home",
        ]


@pytest.mark.asyncio
async def test_config_screen_timeline_order_move_reset_and_save(tmp_path):
    profile_dir = tmp_path / "user@home.social"
    profile_dir.mkdir()
    cfg = Config(profile_dir)
    remote_id = make_remote_timeline_id("fosstodon.org", "local")
    cfg.remote_timelines = [{"host": "fosstodon.org", "scope": "local", "enabled": True}]
    cfg.save_config()

    app = MockOrderConfigApp(cfg)
    async with app.run_test(size=(120, 40)) as pilot:
        screen = app.screen
        for c in screen.query(Collapsible):
            c.collapsed = c.title != "Timeline Order"
        await pilot.pause()

        rows = list(screen.query_one("#timeline_order_list", ListView).query(TimelineOrderRow))
        assert [r.timeline_id for r in rows] == [
            "home",
            "local",
            "notifications",
            "federated",
            remote_id,
            "direct",
        ]

        # Move remote timeline up twice
        up_btn = screen.query_one(f"#timeline_order_up__{remote_id}")
        up_btn.scroll_visible(animate=False)
        await pilot.pause()
        await pilot.click(f"#timeline_order_up__{remote_id}")
        await pilot.pause()
        await pilot.click(f"#timeline_order_up__{remote_id}")
        await pilot.pause()

        rows = list(screen.query_one("#timeline_order_list", ListView).query(TimelineOrderRow))
        assert [r.timeline_id for r in rows] == [
            "home",
            "local",
            remote_id,
            "notifications",
            "federated",
            "direct",
        ]

        # Reset order
        reset_btn = screen.query_one("#timeline_order_reset_button")
        reset_btn.scroll_visible(animate=False)
        await pilot.pause()
        await pilot.click("#timeline_order_reset_button")
        await pilot.pause()

        rows = list(screen.query_one("#timeline_order_list", ListView).query(TimelineOrderRow))
        assert [r.timeline_id for r in rows] == [
            "home",
            "local",
            "notifications",
            "federated",
            remote_id,
            "direct",
        ]

        # Move home down once and save
        down_btn = screen.query_one("#timeline_order_down__home")
        down_btn.scroll_visible(animate=False)
        await pilot.pause()
        await pilot.click("#timeline_order_down__home")
        await pilot.pause()

        save_btn = screen.query_one("#save")
        save_btn.scroll_visible(animate=False)
        await pilot.pause()
        await pilot.click("#save")
        await pilot.pause()

    reloaded = Config(profile_dir)
    assert reloaded.timeline_order[0:2] == ["local", "home"]


@pytest.mark.asyncio
async def test_move_focused_column_and_toggle_dms_order(tmp_path):
    profile_dir = tmp_path / "user@home.social"
    profile_dir.mkdir()
    cfg = Config(profile_dir)
    cfg.home_timeline_enabled = True
    cfg.local_timeline_enabled = False
    cfg.notifications_timeline_enabled = True
    cfg.federated_timeline_enabled = True
    cfg.direct_timeline_enabled = True
    cfg.timeline_order = [
        "home",
        "local",
        "direct",
        "notifications",
        "federated",
    ]
    cfg.save_config()

    app = Mastui()
    app.config = cfg
    app.api = MagicMock()
    app.cache = MagicMock()
    app._timelines_ready = True

    with patch.object(Mastui, "select_profile", return_value=None), patch.object(
        Timeline, "on_mount", return_value=None
    ):
        async with app.run_test(size=(120, 40)) as pilot:
            timelines = Timelines()
            await app.mount(timelines)
            await pilot.pause()

            mounted = list(timelines.query(Timeline))
            assert [tl.id for tl in mounted] == [
                "home",
                "direct",
                "notifications",
                "federated",
            ]

            # Focus home and move it right (swaps with direct)
            home_tl = timelines.query_one("#home", Timeline)
            home_tl.focus()
            await pilot.pause()

            app.action_move_column_right()
            await pilot.pause()

            mounted = list(timelines.query(Timeline))
            assert [tl.id for tl in mounted] == [
                "direct",
                "home",
                "notifications",
                "federated",
            ]
            assert cfg.timeline_order == [
                "direct",
                "local",
                "home",
                "notifications",
                "federated",
            ]

            # Toggle DMs off and back on: direct should mount back at index 0 (before home), not at the end
            app.action_toggle_dms()
            await pilot.pause()
            assert [tl.id for tl in timelines.query(Timeline)] == [
                "home",
                "notifications",
                "federated",
            ]

            app.action_toggle_dms()
            await pilot.pause()
            assert [tl.id for tl in timelines.query(Timeline)] == [
                "direct",
                "home",
                "notifications",
                "federated",
            ]
