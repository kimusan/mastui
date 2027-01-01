import sqlite3
from unittest.mock import MagicMock, patch

import pytest
from mastodon.errors import MastodonAPIError, MastodonUnauthorizedError
from requests.exceptions import ConnectionError as RequestsConnectionError
from textual.app import App
from textual.widgets import Input, ListView, Switch

from mastui.app import Mastui
from mastui.cache import Cache
from mastui.config import (
    MAX_REMOTE_TIMELINES,
    Config,
    make_remote_timeline_id,
)
from mastui.config_screen import ConfigScreen, RemoteTimelineRow
from mastui.mastodon_api import verify_remote_timeline
from mastui.timeline import Timeline, Timelines
from mastui.utils import clean_host, normalize_remote_acct
from mastui.widgets import Post


class MockConfigApp(App):
    """Test app fixture for exercising ConfigScreen."""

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


def test_clean_host_and_normalize_remote_acct():
    assert clean_host("https://Fosstodon.org/public") == "fosstodon.org"
    assert clean_host("hachyderm.io:8443") == "hachyderm.io:8443"
    assert normalize_remote_acct("alice", "fosstodon.org") == "alice@fosstodon.org"
    assert (
        normalize_remote_acct("@alice@mastodon.social", "fosstodon.org")
        == "alice@mastodon.social"
    )


def test_config_remote_timelines_persistence_and_limits(tmp_path):
    profile_dir = tmp_path / "user@home.social"
    profile_dir.mkdir()
    cfg = Config(profile_dir)
    assert cfg.remote_timelines == []

    # Add up to MAX_REMOTE_TIMELINES + 2 plus a duplicate to ensure cap & dedupe
    entries = [
        {"host": "https://fosstodon.org", "scope": "local", "enabled": True},
        {"host": "fosstodon.org", "scope": "local", "enabled": False},  # dup
        {"host": "hachyderm.io", "scope": "local", "enabled": True},
        {"host": "infosec.exchange", "scope": "federated", "enabled": False},
        {"host": "tech.lgbt", "scope": "local", "enabled": True},
        {"host": "chaos.social", "scope": "local", "enabled": True},
        {"host": "mas.to", "scope": "local", "enabled": True},
    ]
    cfg.remote_timelines = entries
    cfg.save_config()

    reloaded = Config(profile_dir)
    assert len(reloaded.remote_timelines) == MAX_REMOTE_TIMELINES
    assert reloaded.remote_timelines[0]["id"] == make_remote_timeline_id(
        "fosstodon.org", "local"
    )
    assert reloaded.remote_timelines[0]["host"] == "fosstodon.org"
    assert reloaded.remote_timelines[2]["scope"] == "federated"
    assert reloaded.remote_timelines[2]["enabled"] is False


def test_verify_remote_timeline_cases():
    with patch("mastui.mastodon_api.get_public_api") as mock_get_api:
        mock_api = MagicMock()
        mock_api.timeline_public.return_value = [{"id": "1"}]
        mock_get_api.return_value = mock_api

        ok, err = verify_remote_timeline("fosstodon.org", local_only=True)
        assert ok is True
        assert err is None
        mock_api.timeline_public.assert_called_once_with(local=True, limit=1)

    with patch("mastui.mastodon_api.get_public_api") as mock_get_api:
        mock_api = MagicMock()
        mock_api.timeline_public.side_effect = MastodonUnauthorizedError("401")
        mock_get_api.return_value = mock_api

        ok, err = verify_remote_timeline("private.example")
        assert ok is False
        assert "authentication" in err.lower()

    with patch("mastui.mastodon_api.get_public_api") as mock_get_api:
        mock_api = MagicMock()
        mock_api.timeline_public.side_effect = MastodonAPIError(
            "Mastodon API returned error", 403, "Forbidden", "Requires auth"
        )
        mock_get_api.return_value = mock_api

        ok, err = verify_remote_timeline("locked.example")
        assert ok is False
        assert "unauthenticated" in err.lower()

    with patch("mastui.mastodon_api.get_public_api") as mock_get_api:
        mock_api = MagicMock()
        mock_api.timeline_public.side_effect = RequestsConnectionError("unreachable")
        mock_get_api.return_value = mock_api

        ok, err = verify_remote_timeline("offline.example")
        assert ok is False
        assert "connect" in err.lower()


def test_cache_composite_pk_and_legacy_migration(tmp_path):
    db_path = tmp_path / "cache.db"
    # Create a legacy single-column PK database
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE posts (
            id TEXT PRIMARY KEY,
            timeline_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            data TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO posts (id, timeline_id, created_at, data) VALUES (?, ?, ?, ?)",
        (
            "42",
            "home",
            "2026-01-01T00:00:00+00:00",
            '{"id": "42", "created_at": "2026-01-01T00:00:00+00:00", "content": "home"}',
        ),
    )
    conn.commit()
    conn.close()

    cache = Cache(db_path)
    remote_id = make_remote_timeline_id("fosstodon.org", "local")
    cache.bulk_insert_posts(
        remote_id,
        [
            {
                "id": "42",
                "created_at": "2026-01-02T00:00:00+00:00",
                "content": "remote",
            }
        ],
    )

    home_posts = cache.get_posts("home")
    remote_posts = cache.get_posts(remote_id)
    assert len(home_posts) == 1 and home_posts[0]["content"] == "home"
    assert len(remote_posts) == 1 and remote_posts[0]["content"] == "remote"

    # Deleting home post 42 must NOT delete remote post 42
    cache.delete_post("42")
    assert cache.get_posts("home") == []
    assert len(cache.get_posts(remote_id)) == 1

    cache.delete_timeline(remote_id)
    assert cache.get_posts(remote_id) == []


def test_remote_post_resolution_before_like_boost_vote():
    app = Mastui()
    app.api = MagicMock()
    app.cache = MagicMock()
    app.notify = MagicMock()
    app.post_message = MagicMock()
    app.call_from_thread = lambda fn, *args, **kwargs: fn(*args, **kwargs)

    remote_url = "https://fosstodon.org/@alice/111"
    resolved_status = {
        "id": "999",
        "url": remote_url,
        "uri": remote_url,
        "favourited": True,
        "reblogged": True,
        "poll": {"id": "poll_home_7", "voted": True, "options": []},
    }
    app.api.search_v2.return_value = {"statuses": [resolved_status]}
    app.api.status_favourite.return_value = resolved_status
    app.api.status_reblog.return_value = resolved_status
    app.api.poll_vote.return_value = resolved_status

    app.do_like_post("111", False, remote_host="fosstodon.org", status_url=remote_url)
    app.api.search_v2.assert_called_with(
        q=remote_url, resolve=True, result_type="statuses"
    )
    app.api.status_favourite.assert_called_once_with("999")

    app.do_boost_post("111", False, remote_host="fosstodon.org", status_url=remote_url)
    app.api.status_reblog.assert_called_once_with("999")

    app.do_vote_on_poll(
        "poll_remote_1",
        0,
        "remote-fosstodon_org-local",
        "111",
        remote_host="fosstodon.org",
        status_url=remote_url,
    )
    app.api.poll_vote.assert_called_once_with("poll_home_7", [0])
    app.cache.bulk_insert_posts.assert_not_called()

    # Verify numeric ID collision does not match remote Post widgets
    home_post = Post({"id": "111", "created_at": "2026-01-01T00:00:00Z", "account": {"display_name": "H", "acct": "h"}}, timeline_id="home")
    remote_post = Post(
        {
            "id": "111",
            "url": remote_url,
            "uri": remote_url,
            "created_at": "2026-01-01T00:00:00Z",
            "account": {"display_name": "R", "acct": "alice"},
        },
        timeline_id="remote-fosstodon_org-local",
        remote_host="fosstodon.org",
    )
    fake_screen = MagicMock()
    fake_screen.query.return_value = [home_post, remote_post]
    app._screen_stack.append(fake_screen)
    app.query = MagicMock(return_value=[])

    assert app._find_post_widgets_by_status_id("111") == [home_post]
    assert app._find_post_widgets_by_status_id(
        "111", remote_host="fosstodon.org", status_uri=remote_url
    ) == [remote_post]


def test_timeline_fetch_posts_uses_public_api():
    tl = Timeline(
        "fosstodon.org (Local)",
        id="remote-fosstodon_org-local",
        remote_host="fosstodon.org",
        remote_scope="local",
    )
    with patch("mastui.timeline.get_public_api") as mock_get_api:
        mock_api = MagicMock()
        mock_api.timeline_public.return_value = [{"id": "55"}]
        mock_get_api.return_value = mock_api

        posts = tl.fetch_posts(limit=10)
        assert posts == [{"id": "55"}]
        mock_api.timeline_public.assert_called_once_with(
            local=True, since_id=None, max_id=None, limit=10
        )


def test_timelines_compose_includes_enabled_remote_timelines(tmp_path):
    profile_dir = tmp_path / "user@home.social"
    profile_dir.mkdir()
    cfg = Config(profile_dir)
    cfg.home_timeline_enabled = True
    cfg.local_timeline_enabled = False
    cfg.notifications_timeline_enabled = False
    cfg.federated_timeline_enabled = False
    cfg.direct_timeline_enabled = False
    cfg.remote_timelines = [
        {"host": "fosstodon.org", "scope": "local", "enabled": True},
        {"host": "hachyderm.io", "scope": "federated", "enabled": False},
    ]
    cfg.save_config()

    class DummyApp(App):
        def __init__(self, config):
            super().__init__()
            self.config = config

    app = DummyApp(cfg)
    # Timelines.compose reads self.app.config via App context
    with patch.object(Timelines, "app", new=app):
        composed = list(Timelines().compose())
        ids = [w.id for w in composed]
        assert ids == ["home", make_remote_timeline_id("fosstodon.org", "local")]


@pytest.mark.asyncio
async def test_config_screen_add_verify_toggle_and_save(tmp_path):
    from textual.widgets import Collapsible

    profile_dir = tmp_path / "user@home.social"
    profile_dir.mkdir()
    cfg = Config(profile_dir)
    cfg.mastodon_host = "home.social"

    app = MockConfigApp(cfg)
    with patch("mastui.config_screen.verify_remote_timeline", return_value=(True, None)) as mock_verify:
        async with app.run_test(size=(120, 40)) as pilot:
            screen = app.screen
            for c in screen.query(Collapsible):
                if c.title == "Remote Timelines":
                    c.collapsed = False
            await pilot.pause()

            host_input = screen.query_one("#remote_host_input", Input)
            host_input.value = "https://fosstodon.org/"
            await pilot.pause()

            await pilot.click("#remote_add_button")
            await app.workers.wait_for_complete()
            await pilot.pause()

            mock_verify.assert_called_once_with(
                "fosstodon.org", local_only=True, ssl_verify=True
            )
            rows = screen.query_one("#remote_timelines_list", ListView).query(
                RemoteTimelineRow
            )
            assert len(rows) == 1
            remote_id = make_remote_timeline_id("fosstodon.org", "local")

            for c in screen.query(Collapsible):
                c.collapsed = c.title != "Timeline Visibility"
            await pilot.pause()

            vis_switch = screen.query_one(f"#remote_vis__{remote_id}", Switch)
            assert vis_switch.value is True

            # Toggle visibility off and save
            vis_switch.value = False
            await pilot.pause()
            save_btn = screen.query_one("#save")
            save_btn.scroll_visible(animate=False)
            await pilot.pause()
            await pilot.click("#save")
            await pilot.pause()

    reloaded = Config(profile_dir)
    assert len(reloaded.remote_timelines) == 1
    assert reloaded.remote_timelines[0]["host"] == "fosstodon.org"
    assert reloaded.remote_timelines[0]["enabled"] is False
