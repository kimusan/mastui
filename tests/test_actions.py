import pytest
from unittest.mock import MagicMock
from mastodon import MastodonAPIError
from mastui.app import Mastui
from mastui.widgets import BoostPost, LikePost


def test_like_and_boost_throttling_and_error_handling():
    app = Mastui()
    app.api = MagicMock()
    app.notify = MagicMock()
    app.post_message = MagicMock()
    app.call_from_thread = lambda fn, *args, **kwargs: fn(*args, **kwargs)

    # 1. Throttling in-flight actions
    app._pending_post_actions.add(("boost", "123"))
    app.handle_boost_post(BoostPost("123", False))
    app.notify.assert_called_with(
        "You're pressing boost too fast! Action is still processing...",
        severity="warning",
    )
    app._pending_post_actions.clear()

    app._pending_post_actions.add(("like", "123"))
    app.handle_like_post(LikePost("123", False))
    app.notify.assert_called_with(
        "You're pressing like too fast! Action is still processing...",
        severity="warning",
    )
    app._pending_post_actions.clear()

    # 2. Catching MastodonAPIError "already reblogged" gracefully
    app.api.status_reblog.side_effect = MastodonAPIError(422, "You have already reblogged this status")
    app.api.status.return_value = {"id": "123", "reblogged": True}

    app._pending_post_actions.add(("boost", "123"))
    app.do_boost_post("123", False)

    assert ("boost", "123") not in app._pending_post_actions
    app.notify.assert_called_with(
        "You're pressing boost too fast! Status was already updated.",
        severity="warning",
    )

    # 3. Catching MastodonAPIError "already favourited" gracefully
    app.api.status_favourite.side_effect = MastodonAPIError(422, "You have already favourited this status")
    app.api.status.return_value = {"id": "123", "favourited": True}

    app._pending_post_actions.add(("like", "123"))
    app.do_like_post("123", False)

    assert ("like", "123") not in app._pending_post_actions
    app.notify.assert_called_with(
        "You're pressing like too fast! Status was already updated.",
        severity="warning",
    )


def test_modal_actions_guarded_before_timelines_ready():
    from textual.screen import Screen
    from mastui.help_screen import HelpScreen
    from mastui.splash import SplashScreen

    app = Mastui()
    app.push_screen = MagicMock()
    app.pause_timers = MagicMock()

    # Setup base screen on stack
    base_screen = Screen()
    app._screen_stack.append(base_screen)

    # When timelines are not ready, action_show_help should do nothing
    assert not app._timelines_ready
    app.action_show_help()
    app.push_screen.assert_not_called()

    # When screen is SplashScreen, action_show_help should do nothing
    app._timelines_ready = True
    splash = SplashScreen()
    app._screen_stack.append(splash)
    app.action_show_help()
    app.push_screen.assert_not_called()

    # When timelines are ready and splash is dismissed, action_show_help pushes HelpScreen
    app._screen_stack.remove(splash)
    app.action_show_help()
    assert app.push_screen.call_count == 1
    screen_arg = app.push_screen.call_args[0][0]
    assert isinstance(screen_arg, HelpScreen)

    # When HelpScreen is already on the stack, it should not be pushed again
    app._screen_stack.append(screen_arg)
    app.action_show_help()
    assert app.push_screen.call_count == 1


def test_safe_set_theme_falls_back_on_invalid_theme():
    """Invalid theme names should fall back to the default instead of crashing."""
    app = Mastui()
    app.notify = MagicMock()

    # Set a known good theme first
    app.theme = "textual-dark"

    # Attempt to set a theme that is not registered
    app._safe_set_theme("catppuccin-nonexistent")

    # Should have fallen back to the default
    assert app.theme == Mastui._FALLBACK_THEME
    app.notify.assert_called_once()
    call_kwargs = app.notify.call_args
    assert "not found" in call_kwargs[0][0]
    assert call_kwargs[1]["severity"] == "warning"


def test_safe_set_theme_accepts_valid_theme():
    """Valid theme names should be set without notification."""
    app = Mastui()
    app.notify = MagicMock()

    app._safe_set_theme("textual-light")

    assert app.theme == "textual-light"
    app.notify.assert_not_called()

@pytest.mark.asyncio
async def test_blood_and_hemo_themes_registered_and_selectable():
    """The built-in blood and hemo themes should be registered on mount and selectable."""
    from unittest.mock import patch

    app = Mastui()
    app.notify = MagicMock()

    with patch("mastui.app.load_custom_themes", return_value=[]), patch.object(
        Mastui, "select_profile", return_value=None
    ):
        async with app.run_test(size=(100, 30)):
            assert "blood" in app.available_themes
            blood = app.available_themes["blood"]
            assert blood.primary == "#dc1f3a"
            assert blood.background == "#0a0a0a"
            assert blood.foreground == "#e3e1dd"
            assert blood.accent == "#d1bc8c"

            assert "hemo" in app.available_themes
            hemo = app.available_themes["hemo"]
            assert hemo.primary == "#ff8fb1"
            assert hemo.background == "#161127"
            assert hemo.foreground == "#f7e6ee"
            assert hemo.accent == "#a8e0ff"

            app._safe_set_theme("blood")
            assert app.theme == "blood"
            app._safe_set_theme("hemo")
            assert app.theme == "hemo"
            app.notify.assert_not_called()
