from textual.app import App, ComposeResult, InvalidThemeError
from textual.binding import Binding
from textual.widgets import Footer
from textual import on, events
from textual.screen import ModalScreen
from mastui import __version__ as package_version
from mastui.header import CustomHeader
from mastui.login import LoginScreen
from mastui.post import PostScreen
from mastui.reply import ReplyScreen
from mastui.edit_post_screen import EditPostScreen
from mastui.splash import SplashScreen
from mastui.mastodon_api import get_api
from mastui.timeline import Timelines, Timeline
from mastui.widgets import (
    Post,
    Notification,
    LikePost,
    BoostPost,
    DeletePost,
    VoteOnPoll,
    PostDeleted,
)
from mastui.profile import ProfileScreen
from mastui.config_screen import ConfigScreen
from mastui.filter_screen import FiltersScreen
from mastui.help_screen import HelpScreen
from mastui.search_screen import SearchScreen
from mastui.hashtag_timeline import HashtagTimeline
from mastui.conversation_screen import ConversationScreen
from mastui.keybind_manager import KeybindManager
from mastui.log_viewer_screen import LogViewerScreen
from mastui.logging_config import setup_logging
from mastui.blood import blood_theme, hemo_theme
from mastui.retro import retro_theme_builtin
from mastui.theme_manager import load_custom_themes
from mastui.config import Config
from mastui.profile_manager import profile_manager
from mastui.profile_selection import ProfileSelectionScreen
from mastui.version_check import check_for_update, get_installed_version
from mastui.update_dialog import UpdateAvailableScreen
from mastui.autocomplete import AutocompleteProvider
from mastui.messages import (
    PostStatusUpdate,
    ActionFailed,
    FocusNextTimeline,
    FocusPreviousTimeline,
    ViewProfile,
    ViewHashtag,
    ViewConversation,
    ConversationRead,
)
from mastui.cache import Cache
from mastui.url_selector import URLSelectorScreen
from mastodon.errors import MastodonAPIError
import logging
import argparse
import os
import sys
from collections.abc import Callable
from urllib.parse import urlparse

# Set up logging
log = logging.getLogger(__name__)


def _resolve_css_path() -> str:
    """Resolve the path to app.css across development runs and PyInstaller bundles."""
    candidates = [
        os.path.join(os.path.dirname(__file__), "app.css"),
        os.path.join(os.path.dirname(__file__), "mastui", "app.css"),
    ]
    if hasattr(sys, "_MEIPASS"):
        candidates.extend([
            os.path.join(sys._MEIPASS, "mastui", "app.css"),
            os.path.join(sys._MEIPASS, "app.css"),
        ])
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return candidates[0]


# Get the absolute path to the CSS file
css_path = _resolve_css_path()


def _mastodon_api_status_code(error: MastodonAPIError) -> int | None:
    """Return the HTTP status code embedded in Mastodon.py API errors."""
    for arg in error.args:
        if isinstance(arg, int):
            return arg
    return None


def _mastodon_api_error_message(error: MastodonAPIError) -> str:
    """Return the server-provided Mastodon.py error message, if available."""
    for arg in reversed(error.args):
        if isinstance(arg, str) and arg:
            return arg
    return str(error)


class Mastui(App):
    """A Textual app to interact with Mastodon."""

    BINDINGS = [Binding("?", "show_help", "Help")]
    SPLASH_HOLD_SECONDS = 4
    CSS_PATH = css_path
    initial_data = None
    max_characters = 500  # Default value
    log_file_path: str | None = None
    config: Config = None
    cache: Cache = None
    me: dict | None = None
    notified_dm_ids: set[str] = set()
    keybind_manager: KeybindManager = None
    autocomplete_provider: AutocompleteProvider | None = None
    current_version: str = "0.0.0"
    update_check_timer = None
    _bound_keys: set[str]
    _timelines_widget: Timelines | None
    _profile_load_generation: int
    _login_cancel_callback: Callable[[str], None] | None

    def __init__(self, action=None, ssl_verify=True, debug=False):
        super().__init__()
        self.action = action
        self.ssl_verify = ssl_verify
        self._debug = debug
        self._bound_keys = set()
        self.autocomplete_provider = None
        self._timelines_widget = None
        self._profile_load_generation = 0
        self._login_cancel_callback = None
        self.notified_dm_ids = set()
        self._pending_post_actions = set()
        self._timelines_ready = False
        log.debug(f"Mastui app initialized with action: {self.action}")

    def get_driver_class(self):
        """Return PipeDriver when running on Android or when TEXTUAL_DRIVER / MASTUI_WEB is configured."""
        if (
            hasattr(sys, "getandroidapilevel")
            or "ANDROID_DATA" in os.environ
            or "ANDROID_ROOT" in os.environ
            or bool(os.environ.get("TEXTUAL_DRIVER"))
            or bool(os.environ.get("MASTUI_WEB"))
        ):
            try:
                from mastui.web import PipeDriver
                return PipeDriver
            except Exception:  # nosec B110 - fallback to default driver if PipeDriver unavailable
                pass
        return super().get_driver_class()

    def compose(self) -> ComposeResult:
        """Create child widgets for the app."""
        yield CustomHeader()
        yield Footer()

    def on_mount(self) -> None:
        """Called when the app is mounted."""
        log.debug("Mastui app mounted.")

        # Load and register all themes
        for theme in load_custom_themes():
            self.register_theme(theme)
        self.register_theme(retro_theme_builtin)
        self.register_theme(blood_theme)
        self.register_theme(hemo_theme)

        if self.action == "add_account":
            log.debug(f"Action '{self.action}' specified, showing login screen.")
            self.call_later(self.show_login_screen)
        else:
            log.debug("No 'add_account' action specified, selecting profile.")
            self.select_profile()

    def select_profile(self):
        """Select a profile to use, or load the last used one."""
        migrated = profile_manager.migrate_old_profile()
        if migrated:
            self.notify(
                "Your profile has been migrated to the new multi-profile system.",
                title="Profile Migrated",
            )

        # Try to load the last used profile
        last_profile = profile_manager.get_last_profile()
        if last_profile and last_profile in profile_manager.get_profiles():
            self.load_profile(last_profile)
            return

        # Fallback to selection screen
        profiles = profile_manager.get_profiles()
        if len(profiles) == 1:
            self.load_profile(profiles[0])
        elif len(profiles) > 1:
            self.push_screen(ProfileSelectionScreen(profiles), self.on_profile_selected)
        else:
            self.show_login_screen()

    def on_profile_selected(self, profile_name: str):
        """Called when a profile is selected."""
        if profile_name == "add_new_profile":
            self.show_login_screen()
        else:
            self.load_profile(profile_name)

    def load_profile(self, profile_name: str):
        """Load a profile and start the app."""
        self._profile_load_generation += 1
        profile_load_generation = self._profile_load_generation
        log.debug(f"Loading profile: {profile_name}")
        profile_path = profile_manager.get_profile_path(profile_name)
        log.debug(f"Profile path: {profile_path}")
        self.config = Config(profile_path)
        self.config.ssl_verify = self.ssl_verify
        log.debug(
            f"Loaded access token: {'Yes' if self.config.mastodon_access_token else 'No'}"
        )

        # Check if the profile is incomplete (migrated without access token)
        if not self.config.mastodon_access_token:
            log.error(
                f"Profile '{profile_name}' is incomplete and missing access token."
            )
            self.notify(
                f"Profile '{profile_name}' must be re-authorized.",
                title="Re-authorization Required",
                severity="error",
            )
            # Get the host from the broken profile and go to the login screen
            host = self.config.mastodon_host
            self.call_later(lambda: self.show_login_screen(host=host))
            return

        self.cache = Cache(profile_path / "cache.db")

        # Initialize and load keybindings
        self.keybind_manager = KeybindManager(profile_path)
        self.keybind_manager.load_keymap()
        self.bind_keys()

        # Save this as the last successfully loaded profile
        profile_manager.set_last_profile(profile_name)

        # Update the header with the profile name
        self.sub_title = profile_name

        self._safe_set_theme(self.config.theme)
        self.theme_changed_signal.subscribe(self, self.on_theme_changed)

        self.push_screen(SplashScreen())
        self.api = get_api(self.config)
        if self.api:
            self.run_worker(
                lambda generation=profile_load_generation: self._load_profile_data(
                    generation
                ),
                thread=True,
                exclusive=True,
            )
        else:
            log.error("API object could not be created. Forcing login.")
            self.call_later(self.show_login_screen)

    def _load_profile_data(self, generation: int):
        """Worker to fetch initial profile data in the background."""
        if generation != self._profile_load_generation:
            log.debug(
                "Ignoring stale profile load worker (generation %s, active %s).",
                generation,
                self._profile_load_generation,
            )
            return
        splash_screen = self.screen
        try:
            # Update splash screen status
            if isinstance(splash_screen, SplashScreen):
                self.call_from_thread(splash_screen.update_status, "Authenticating")

            # Fetch the user's info once and store it
            self.me = self.api.me()
            self.autocomplete_provider = AutocompleteProvider(self.api, self.config, self.me)

            # Update splash screen status
            if isinstance(splash_screen, SplashScreen):
                self.call_from_thread(
                    splash_screen.update_status, "Fetching instance details"
                )

            # Fetch instance info
            instance = self.api.instance()
            self.max_characters = instance["configuration"]["statuses"][
                "max_characters"
            ]
        except Exception as e:
            log.error(
                f"Failed to verify credentials or fetch instance info: {e}",
                exc_info=True,
            )
            self.call_from_thread(
                self.notify,
                "Failed to connect to your instance. Please try again.",
                severity="error",
            )
            self.call_from_thread(self.show_login_screen)
            return

        # Update splash screen status
        if isinstance(splash_screen, SplashScreen):
            self.call_from_thread(splash_screen.update_status, "Loading timelines")

        # Once data is loaded, show the timelines
        self.call_from_thread(self.show_timelines, generation)

        # Start other background tasks
        if self.config.auto_prune_cache:
            self.run_worker(self.prune_cache, thread=True, exclusive=True)
        self.set_interval(
            300,
            lambda: self.run_worker(self.check_for_dms, thread=True, exclusive=True),
        )  # Check for DMs every 5 minutes
        self.run_worker(self.check_for_dms, thread=True, exclusive=True)  # Also check right after startup

    def check_for_dms(self):
        """Background worker to check for new direct messages."""
        if not self.api or (self.config and self.config.direct_timeline_enabled):
            try:
                header = self.query_one(CustomHeader)
                self.call_from_thread(header.hide_dm_notification)
            except Exception as e:
                log.debug("Could not hide DM notification on header: %s", e)
            return

        log.debug("Checking for new direct messages in the background...")
        try:
            all_convos = self.api.conversations()  # Fetches up to 20 by default
            try:
                header = self.query_one(CustomHeader)
            except Exception as e:
                log.debug("Could not query header widget for DM update: %s", e)
                header = None

            if not all_convos:
                if header:
                    self.call_from_thread(header.hide_dm_notification)
                return

            unread_convos = [c for c in all_convos if c.get("unread")]

            if not unread_convos:
                if header:
                    self.call_from_thread(header.hide_dm_notification)
                return

            if header:
                self.call_from_thread(header.show_dm_notification)

            for convo in unread_convos:
                if convo["id"] not in self.notified_dm_ids:
                    # Find the other participant
                    other_participants = [
                        acc for acc in convo["accounts"] if self.me and acc["id"] != self.me.get("id")
                    ]
                    if other_participants:
                        participant_name = other_participants[0]["acct"]
                        self.call_from_thread(
                            self.notify, f"New DM from @{participant_name}", title="New DM"
                        )
                    else:  # Should not happen, but as a fallback
                        self.call_from_thread(
                            self.notify, "You have a new Direct Message", title="New DM"
                        )

                    self.notified_dm_ids.add(convo["id"])

        except Exception as e:
            log.error(f"Background DM check failed: {e}", exc_info=True)

    def fetch_instance_info(self):
        """Fetches instance information from the API."""
        try:
            instance = self.api.instance()
            self.max_characters = instance["configuration"]["statuses"][
                "max_characters"
            ]
        except Exception as e:
            log.error(f"Error fetching instance info: {e}", exc_info=True)
            self.notify("Could not fetch instance information.", severity="error")

    def prune_cache(self):
        """Prunes the image cache."""
        try:
            count = self.cache.prune_image_cache()
            if count > 0:
                self.notify(f"Pruned {count} items from the image cache.")
        except Exception as e:
            log.error(f"Error pruning cache: {e}", exc_info=True)
            self.notify("Error pruning image cache.", severity="error")

    def on_theme_changed(self, event) -> None:
        """Called when the app's theme is changed."""
        new_theme = event.name
        if self.config is not None:
            self.config.theme = new_theme
            if "light" in new_theme:
                self.config.preferred_light_theme = new_theme
            else:
                self.config.preferred_dark_theme = new_theme
            try:
                self.config.save_config()
            except Exception as e:
                log.debug(f"Could not save config on theme change: {e}")

    def show_login_screen(
        self, host: str = None, on_cancel: Callable[[str], None] | None = None
    ):
        log.debug(f"Attempting to show login screen for host: {host}")
        if isinstance(self.screen, SplashScreen):
            self.pop_screen()
        self._login_cancel_callback = on_cancel or self.on_profile_selected
        self.push_screen(LoginScreen(host=host), self.on_login)

    def on_login(self, result: tuple | None) -> None:
        """Called when the login screen is dismissed."""
        if result is None:
            log.info("Login canceled.")
            profiles = profile_manager.get_profiles()
            callback = self._login_cancel_callback or self.on_profile_selected
            self._login_cancel_callback = None
            if profiles:
                self.push_screen(ProfileSelectionScreen(profiles), callback)
            else:
                self.exit()
            return

        self._login_cancel_callback = None
        api, env_content = result
        log.info("Login successful.")
        self.api = api

        try:
            # Create a default profile name
            me = api.me()
            # Sanitize username for directory name
            sanitized_username = "".join(
                c for c in me["username"] if c.isalnum() or c in "-_"
            ).rstrip()
            host = urlparse(me["url"]).hostname
            profile_name = f"{sanitized_username}@{host}"

            # Create the new profile
            log.debug("Creating profile '%s' after successful login.", profile_name)
            profile_manager.create_profile(profile_name, env_content)

            # If a profile is currently active, switch cleanly.
            if self.config is not None:
                self._tear_down_profile()
            self.load_profile(profile_name)
        except Exception as e:
            log.error(f"Error creating profile after login: {e}", exc_info=True)
            self.notify("Failed to create profile. Please try again.", severity="error")
            self.call_later(self.show_login_screen)

    def show_timelines(self, generation: int | None = None):
        if (
            generation is not None
            and generation != self._profile_load_generation
        ):
            log.debug(
                "Skipping show_timelines for stale generation %s (active %s).",
                generation,
                self._profile_load_generation,
            )
            return

        log.info("Showing timelines...")
        for existing_timelines in list(self.query(Timelines)):
            try:
                existing_timelines.remove()
            except Exception as exc:
                log.warning("Failed to remove existing timelines: %s", exc)

        timelines = Timelines()
        self._timelines_widget = timelines

        try:
            base_screen = self._screen_stack[0]
            base_screen.mount(timelines)
        except Exception as exc:
            log.error(f"Failed to mount timelines on base screen: {exc}", exc_info=True)
            self.mount(timelines)

        # Keep splash visible briefly so initial timeline content has time to render.
        self.set_timer(self.SPLASH_HOLD_SECONDS, self._dismiss_splash_screen)
        self.call_later(self.check_layout_mode)
        self.call_later(lambda: self.schedule_update_checks(initial=True))

    @on(events.Resize)
    def on_resize(self, event: events.Resize) -> None:
        """Called when the app is resized."""
        self.check_layout_mode()

    def check_layout_mode(self) -> None:
        """Check and apply the layout mode based on screen size."""
        if not self.config:
            return
        is_narrow = (
            self.config.force_single_column or self.size.width < self.size.height
        )
        timelines = self._timelines_widget
        if timelines:
            timelines.set_class(is_narrow, "single-column-mode")
        else:
            log.debug("Timelines widget not yet mounted; skipping layout check.")

    _FALLBACK_THEME = "textual-dark"

    def _safe_set_theme(self, theme_name: str) -> None:
        """Set the app theme, falling back to a safe default if the theme is invalid."""
        try:
            self.theme = theme_name
        except InvalidThemeError:
            log.warning(
                "Theme %r is not registered; falling back to %r.",
                theme_name,
                self._FALLBACK_THEME,
            )
            self.theme = self._FALLBACK_THEME
            self.notify(
                f"Theme '{theme_name}' not found. Using default theme.",
                severity="warning",
            )

    def action_toggle_dark(self) -> None:
        """An action to toggle dark mode."""
        if not self.config:
            return
        if "light" in self.theme:
            self._safe_set_theme(self.config.preferred_dark_theme)
        else:
            self._safe_set_theme(self.config.preferred_light_theme)

    def _is_modal_or_splash_active(self) -> bool:
        """Check whether modal dialogs or splash screen are active, or timelines not yet ready."""
        if not self._timelines_ready:
            return True
        try:
            screen = self.screen
            if isinstance(screen, (ModalScreen, SplashScreen)):
                return True
        except Exception:
            return True
        return False

    def action_open_options(self) -> None:
        """An action to open the options screen."""
        if self._is_modal_or_splash_active():
            return
        self.pause_timers()
        self.push_screen(ConfigScreen(), self.on_config_screen_dismiss)

    def action_open_filters(self) -> None:
        """An action to open the filter manager screen."""
        if self._is_modal_or_splash_active():
            return
        self.pause_timers()
        self.push_screen(FiltersScreen(self.api), self.on_filters_screen_dismiss)

    def action_show_help(self) -> None:
        """An action to show the help screen."""
        if self._is_modal_or_splash_active():
            return
        if any(isinstance(s, HelpScreen) for s in self._screen_stack):
            return
        self.pause_timers()
        self.push_screen(HelpScreen(), self.on_help_screen_dismiss)

    def action_search(self) -> None:
        """An action to open the search screen."""
        if self._is_modal_or_splash_active():
            return
        self.pause_timers()
        log.debug(f"SEARCH: API object base URL is {self.api.api_base_url}")
        self.push_screen(SearchScreen(api=self.api), self.on_search_screen_dismiss)

    def on_search_screen_dismiss(self, _) -> None:
        """Called when the search screen is dismissed."""
        self.resume_timers()

    def on_help_screen_dismiss(self) -> None:
        """Called when the help screen is dismissed."""
        self.resume_timers()

    def on_filters_screen_dismiss(self, _) -> None:
        """Called when the filters screen is dismissed."""
        self.resume_timers()

    def on_config_screen_dismiss(self, result: bool) -> None:
        """Called when the config screen is dismissed."""
        self.resume_timers()
        if result:
            for timelines in list(self.query(Timelines)):
                try:
                    timelines.remove()
                except Exception as e:
                    log.warning("Failed to remove timelines after saving config: %s", e)
            new_timelines = Timelines()
            self.mount(new_timelines)
            self._timelines_widget = new_timelines
            self.call_later(self.check_layout_mode)

    def action_refresh_timelines(self) -> None:
        """An action to refresh the timelines."""
        if not self._timelines_ready:
            return
        log.info("Refreshing all timelines...")
        for timeline in self.query(Timeline):
            timeline.refresh_posts()

    def action_compose_post(self) -> None:
        """An action to compose a new post."""
        if self._is_modal_or_splash_active():
            return
        self.pause_timers()
        self.push_screen(
            PostScreen(max_characters=self.max_characters), self.on_post_screen_dismiss
        )

    def action_reply_to_post(self) -> None:
        focused = self.query("Timeline:focus")
        if focused:
            self.pause_timers()
            focused.first().reply_to_post()

    def action_delete_post(self) -> None:
        """Action to delete the selected post if it belongs to the current user."""
        focused = self.query("Timeline:focus")
        if focused:
            focused.first().delete_post()

    def schedule_update_checks(self, initial: bool = False) -> None:
        """Schedule update checks (immediately and every 24 hours)."""
        try:
            self.current_version = get_installed_version()
        except Exception as e:
            log.debug(f"Could not detect installed version, using package version: {e}")
            self.current_version = package_version or "0.0.0"

        # Kick off an immediate check (respecting 24h window inside check_for_update)
        self.run_worker(
            lambda: self.check_for_updates(force=initial), thread=True, exclusive=False
        )

        # Set up daily checks
        if not self.update_check_timer:
            self.update_check_timer = self.set_interval(
                24 * 60 * 60,
                lambda: self.run_worker(
                    self.check_for_updates, thread=True, exclusive=False
                ),
            )

    def check_for_updates(self, force: bool = False) -> None:
        """Background update check against PyPI."""
        if not self.config:
            return
        try:
            result = check_for_update(
                profile_path=self.config.profile_path,
                current_version=self.current_version,
                force=force,
            )
            if result.get("should_notify") and result.get("latest_version"):
                latest = result["latest_version"]
                release_url = result.get("release_url", "")
                self.call_from_thread(self.show_update_dialog, latest, release_url)
        except Exception as e:
            log.debug(f"Update check failed: {e}", exc_info=True)

    def show_update_dialog(self, latest_version: str, release_url: str) -> None:
        """Show a modal dialog about a newer version."""
        if isinstance(self.screen, ModalScreen):
            # Avoid stacking on top of other modals; try again shortly.
            self.call_later(
                lambda: self.show_update_dialog(latest_version, release_url)
            )
            return
        dialog = UpdateAvailableScreen(
            current_version=self.current_version,
            latest_version=latest_version,
            release_url=release_url,
        )
        self.push_screen(dialog)

    def action_edit_post(self) -> None:
        """Action to edit the selected post."""
        focused = self.query("Timeline:focus")
        if not focused:
            return

        selected_item = focused.first().content_container.selected_item
        if not isinstance(selected_item, Post):
            self.notify("Only your own posts can be edited.", severity="warning")
            return

        status = selected_item.post.get("reblog") or selected_item.post

        # Check if the post is by the current user
        if status["account"]["id"] != self.me["id"]:
            self.notify("You can only edit your own posts.", severity="error")
            return

        self.pause_timers()
        self.push_screen(
            EditPostScreen(status=status, max_characters=self.max_characters),
            lambda result: self.on_edit_post_screen_dismiss((result, status["id"])),
        )

    def on_post_screen_dismiss(self, result: dict) -> None:
        """Called when the post screen is dismissed."""
        self.resume_timers()
        if result:
            self.run_worker(
                lambda: self._do_post_status(result),
                thread=True,
            )

    def _do_post_status(self, result: dict) -> None:
        try:
            log.info("Sending post...")
            self.api.status_post(
                status=result["content"],
                spoiler_text=result["spoiler_text"],
                language=result["language"],
                poll=result["poll"],
                visibility=result["visibility"],
            )
            log.info("Post sent successfully.")
            self.call_from_thread(
                self.notify, "Post sent successfully!", severity="information"
            )
            self.call_from_thread(self.action_refresh_timelines)
        except Exception as e:
            log.error(f"Error sending post: {e}", exc_info=True)
            self.call_from_thread(
                self.notify, f"Error sending post: {e}", severity="error"
            )

    def on_reply_screen_dismiss(self, result: dict) -> None:
        """Called when the reply screen is dismissed."""
        self.resume_timers()
        if result:
            self.run_worker(
                lambda: self._do_reply_status(result),
                thread=True,
            )

    def _do_reply_status(self, result: dict) -> None:
        try:
            log.info(f"Sending reply to post {result['in_reply_to_id']}...")
            self.api.status_post(
                status=result["content"],
                spoiler_text=result["spoiler_text"],
                language=result["language"],
                in_reply_to_id=result["in_reply_to_id"],
                visibility=result["visibility"],
            )
            log.info("Reply sent successfully.")
            self.call_from_thread(
                self.notify, "Reply sent successfully!", severity="information"
            )
            self.call_from_thread(self.action_refresh_timelines)
        except Exception as e:
            log.error(f"Error sending reply: {e}", exc_info=True)
            self.call_from_thread(
                self.notify, f"Error sending reply: {e}", severity="error"
            )

    def on_edit_post_screen_dismiss(self, result: tuple) -> None:
        """Called when the edit post screen is dismissed."""
        self.resume_timers()
        if result and result[0] is not None:
            new_content, post_id = result
            self.run_worker(
                lambda: self._do_edit_post(new_content, post_id),
                thread=True,
            )

    def _do_edit_post(self, new_content: dict, post_id: str) -> None:
        try:
            log.info(f"Updating post {post_id}...")
            updated_post = self.api.status_update(
                id=post_id,
                status=new_content["content"],
                spoiler_text=new_content["spoiler_text"],
            )
            log.info(f"Post {post_id} updated successfully.")
            self.call_from_thread(
                self.notify, "Post updated successfully!", severity="information"
            )

            # Update the post in the cache for all timelines it might be in
            if self.cache:
                for timeline_id in [
                    "home",
                    "notifications",
                ]:
                    self.cache.bulk_insert_posts(timeline_id, [updated_post])

            self.call_from_thread(self.post_message, PostStatusUpdate(updated_post))
        except Exception as e:
            log.error(f"Error updating post {post_id}: {e}", exc_info=True)
            self.call_from_thread(
                self.notify, f"Error updating post: {e}", severity="error"
            )

    def resolve_remote_status(self, status_url: str | None) -> dict | None:
        """Resolve a remote status URL onto the user's home instance."""
        if not self.api or not status_url:
            return None
        results = self.api.search_v2(
            q=status_url, resolve=True, result_type="statuses"
        )
        statuses = results.get("statuses") or []
        if statuses:
            return statuses[0]
        return None

    def open_remote_reply(self, post_to_reply_to: dict, remote_host: str) -> None:
        """Resolve a remote post on the home instance before opening ReplyScreen."""
        status_url = post_to_reply_to.get("url") or post_to_reply_to.get("uri")
        if not status_url:
            self.resume_timers()
            self.notify(
                "Could not reply: remote post has no URL to resolve.",
                severity="error",
            )
            return

        def worker():
            try:
                resolved = self.resolve_remote_status(status_url)
                if not resolved:
                    self.call_from_thread(
                        self.notify,
                        f"Could not resolve post from {remote_host} on your home instance.",
                        severity="warning",
                    )
                    self.call_from_thread(self.resume_timers)
                    return

                def push_reply():
                    self.push_screen(
                        ReplyScreen(
                            resolved,
                            max_characters=self.max_characters,
                            visibility=resolved.get("visibility", "public"),
                        ),
                        self.on_reply_screen_dismiss,
                    )

                self.call_from_thread(push_reply)
            except Exception as e:
                log.error(f"Error resolving remote reply {status_url}: {e}", exc_info=True)
                self.call_from_thread(
                    self.notify, f"Error preparing reply: {e}", severity="error"
                )
                self.call_from_thread(self.resume_timers)

        self.run_worker(worker, thread=True)

    @staticmethod
    def _pending_action_key(
        action: str, post_id: str, remote_host: str | None = None
    ) -> tuple:
        if remote_host:
            return (action, remote_host, post_id)
        return (action, post_id)

    @on(LikePost)
    def handle_like_post(self, message: LikePost):
        action_key = self._pending_action_key(
            "like", message.post_id, message.remote_host
        )
        if action_key in self._pending_post_actions:
            self.notify(
                "You're pressing like too fast! Action is still processing...",
                severity="warning",
            )
            return
        self._pending_post_actions.add(action_key)
        self.run_worker(
            lambda: self.do_like_post(
                message.post_id,
                message.favourited,
                remote_host=message.remote_host,
                status_url=message.status_url,
            ),
            thread=True,
        )

    def do_like_post(
        self,
        post_id: str,
        favourited: bool,
        remote_host: str | None = None,
        status_url: str | None = None,
    ):
        action_key = self._pending_action_key("like", post_id, remote_host)
        target_id = post_id
        try:
            if remote_host:
                resolved = self.resolve_remote_status(status_url)
                if not resolved:
                    self.post_message(
                        ActionFailed(
                            post_id, remote_host=remote_host, status_uri=status_url
                        )
                    )
                    self.call_from_thread(
                        self.notify,
                        f"Could not resolve post from {remote_host} on your home instance.",
                        severity="warning",
                    )
                    return
                target_id = resolved["id"]

            if favourited:
                post_data = self.api.status_unfavourite(target_id)
            else:
                post_data = self.api.status_favourite(target_id)
            self.post_message(
                PostStatusUpdate(
                    post_data, source_post_id=post_id, source_uri=status_url
                )
            )
        except MastodonAPIError as e:
            self.post_message(
                ActionFailed(post_id, remote_host=remote_host, status_uri=status_url)
            )
            err_msg = _mastodon_api_error_message(e)
            err_lower = err_msg.lower()
            if any(
                k in err_lower
                for k in ("already", "exist", "duplicate", "too fast", "favourited", "favorited")
            ):
                log.info("Duplicate like/unlike ignored for post %s: %s", post_id, err_msg)
                self.call_from_thread(
                    self.notify,
                    "You're pressing like too fast! Status was already updated.",
                    severity="warning",
                )
                try:
                    fresh_post = self.api.status(target_id)
                    self.post_message(
                        PostStatusUpdate(
                            fresh_post, source_post_id=post_id, source_uri=status_url
                        )
                    )
                except Exception as sync_err:
                    log.debug("Could not fetch fresh post status after duplicate like: %s", sync_err)
                return
            log.error(f"Error liking/unliking post {post_id}: {e}", exc_info=True)
            self.call_from_thread(
                self.notify, f"Error liking post: {err_msg}", severity="error"
            )
        except Exception as e:
            log.error(f"Error liking/unliking post {post_id}: {e}", exc_info=True)
            self.post_message(
                ActionFailed(post_id, remote_host=remote_host, status_uri=status_url)
            )
            self.call_from_thread(
                self.notify, f"Error liking post: {e}", severity="error"
            )
        finally:
            self._pending_post_actions.discard(action_key)

    @on(BoostPost)
    def handle_boost_post(self, message: BoostPost):
        action_key = self._pending_action_key(
            "boost", message.post_id, message.remote_host
        )
        if action_key in self._pending_post_actions:
            self.notify(
                "You're pressing boost too fast! Action is still processing...",
                severity="warning",
            )
            return
        self._pending_post_actions.add(action_key)
        self.run_worker(
            lambda: self.do_boost_post(
                message.post_id,
                message.reblogged,
                remote_host=message.remote_host,
                status_url=message.status_url,
            ),
            thread=True,
        )

    def do_boost_post(
        self,
        post_id: str,
        already_reblogged: bool,
        remote_host: str | None = None,
        status_url: str | None = None,
    ):
        action_key = self._pending_action_key("boost", post_id, remote_host)
        target_id = post_id
        try:
            if remote_host:
                resolved = self.resolve_remote_status(status_url)
                if not resolved:
                    self.post_message(
                        ActionFailed(
                            post_id, remote_host=remote_host, status_uri=status_url
                        )
                    )
                    self.call_from_thread(
                        self.notify,
                        f"Could not resolve post from {remote_host} on your home instance.",
                        severity="warning",
                    )
                    return
                target_id = resolved["id"]

            if already_reblogged:
                post_data = self.api.status_unreblog(target_id)
            else:
                post_data = self.api.status_reblog(target_id)
            self.post_message(
                PostStatusUpdate(
                    post_data, source_post_id=post_id, source_uri=status_url
                )
            )
        except MastodonAPIError as e:
            self.post_message(
                ActionFailed(post_id, remote_host=remote_host, status_uri=status_url)
            )
            err_msg = _mastodon_api_error_message(e)
            err_lower = err_msg.lower()
            if not already_reblogged and _mastodon_api_status_code(e) == 403:
                log.info("Boost rejected for post %s: %s", post_id, err_msg)
                self.call_from_thread(
                    self.notify,
                    "This post cannot be boosted because boosting is not allowed.",
                    severity="warning",
                )
                return
            if any(
                k in err_lower
                for k in ("already", "exist", "duplicate", "too fast", "reblogged", "repost")
            ):
                log.info("Duplicate boost/unboost ignored for post %s: %s", post_id, err_msg)
                self.call_from_thread(
                    self.notify,
                    "You're pressing boost too fast! Status was already updated.",
                    severity="warning",
                )
                try:
                    fresh_post = self.api.status(target_id)
                    self.post_message(
                        PostStatusUpdate(
                            fresh_post, source_post_id=post_id, source_uri=status_url
                        )
                    )
                except Exception as sync_err:
                    log.debug("Could not fetch fresh post status after duplicate boost: %s", sync_err)
                return
            log.error(f"Error boosting/unboosting post {post_id}: {e}", exc_info=True)
            self.call_from_thread(
                self.notify,
                f"Error boosting post: {err_msg}",
                severity="error",
            )
        except Exception as e:
            log.error(f"Error boosting/unboosting post {post_id}: {e}", exc_info=True)
            self.post_message(
                ActionFailed(post_id, remote_host=remote_host, status_uri=status_url)
            )
            self.call_from_thread(
                self.notify, f"Error boosting post: {e}", severity="error"
            )
        finally:
            self._pending_post_actions.discard(action_key)

    @on(DeletePost)
    def handle_delete_post(self, message: DeletePost):
        self.run_worker(
            lambda: self.do_delete_post(message.post_id), exclusive=True, thread=True
        )

    def do_delete_post(self, post_id: str):
        try:
            self.api.status_delete(post_id)
            self.cache.delete_post(post_id)
            self.post_message(PostDeleted(post_id))
            self.notify("Post deleted.", severity="information")
        except Exception as e:
            log.error(f"Error deleting post {post_id}: {e}", exc_info=True)
            self.post_message(ActionFailed(post_id))

    @on(VoteOnPoll)
    def handle_vote_on_poll(self, message: VoteOnPoll):
        self.run_worker(
            lambda: self.do_vote_on_poll(
                message.poll_id,
                message.choice,
                message.timeline_id,
                message.post_id,
                remote_host=message.remote_host,
                status_url=message.status_url,
            ),
            exclusive=True,
            thread=True,
        )

    def do_vote_on_poll(
        self,
        poll_id: str,
        choice: int,
        timeline_id: str,
        post_id: str,
        remote_host: str | None = None,
        status_url: str | None = None,
    ):
        target_poll_id = poll_id
        target_post_id = post_id
        is_remote = bool(remote_host or timeline_id.startswith("remote-"))
        try:
            if remote_host:
                resolved = self.resolve_remote_status(status_url)
                if not resolved or not resolved.get("poll"):
                    self.call_from_thread(
                        self.notify,
                        f"Could not resolve poll from {remote_host} on your home instance.",
                        severity="warning",
                    )
                    return
                target_poll_id = resolved["poll"]["id"]
                target_post_id = resolved["id"]

            # The API returns the updated post object after voting
            updated_post_data = self.api.poll_vote(target_poll_id, [choice])

            # Update the cache with the new post data for home timelines
            if not is_remote and timeline_id not in ["thread", "search"]:
                self.cache.bulk_insert_posts(timeline_id, [updated_post_data])

            self.post_message(
                PostStatusUpdate(
                    updated_post_data, source_post_id=post_id, source_uri=status_url
                )
            )
            self.notify("Vote cast successfully!", severity="information")
        except MastodonAPIError as e:
            if "You have already voted on this poll" in str(e):
                log.info(
                    f"User already voted on poll {target_poll_id}. Fetching latest post state for post {target_post_id}."
                )
                try:
                    # Fetch the latest post data to get the correct poll state
                    updated_post_data = self.api.status(target_post_id)
                    if not is_remote and timeline_id not in ["thread", "search"]:
                        self.cache.bulk_insert_posts(timeline_id, [updated_post_data])
                    self.post_message(
                        PostStatusUpdate(
                            updated_post_data,
                            source_post_id=post_id,
                            source_uri=status_url,
                        )
                    )
                except Exception as fetch_e:
                    log.error(
                        f"Error fetching post {target_post_id} after 'already voted' error: {fetch_e}",
                        exc_info=True,
                    )
                    self.notify("Could not refresh poll state.", severity="error")
            else:
                log.error(f"Error voting on poll {target_poll_id}: {e}", exc_info=True)
                self.notify(f"Error casting vote: {e}", severity="error")
                self.action_refresh_timelines()  # Fallback
        except Exception as e:
            log.error(f"Unexpected error voting on poll {target_poll_id}: {e}", exc_info=True)
            self.notify(f"Error casting vote: {e}", severity="error")
            self.action_refresh_timelines()

    def on_post_status_update(self, message: PostStatusUpdate) -> None:
        updated_post_data = message.post_data
        target_post = updated_post_data.get("reblog") or updated_post_data
        target_id = target_post["id"]
        target_id_str = str(target_id)
        status_uri = message.source_uri or target_post.get("uri") or target_post.get("url")
        log.debug(f"Received PostStatusUpdate for post ID {target_id_str}")

        matching_posts = self._find_post_widgets_by_status_id(
            target_id_str, status_uri=status_uri
        )
        matching_notifs = self._find_notification_widgets_by_status_id(target_id_str)

        for post_widget in matching_posts:
            log.debug(f"Found matching post widget: {post_widget}")
            post_widget.update_from_post(updated_post_data)

        for notif_widget in matching_notifs:
            if hasattr(notif_widget, "update_from_post"):
                log.debug(f"Found matching notification widget: {notif_widget}")
                notif_widget.update_from_post(updated_post_data)

        if not matching_posts and not matching_notifs:
            log.warning(f"Could not find a Post widget to update for ID {target_id}")

    @on(PostDeleted)
    def on_post_deleted(self, message: PostDeleted) -> None:
        deleted_id = str(message.post_id)
        log.debug(f"Received PostDeleted for post ID {deleted_id}")
        for post_widget in self._find_post_widgets_by_status_id(deleted_id):
            log.debug(
                f"Removing post widget {post_widget} for deleted ID {deleted_id}"
            )
            content_container = post_widget.parent
            post_widget.remove()
            if (
                hasattr(content_container, "selected_item")
                and content_container.selected_item is post_widget
            ):
                content_container.selected_item = None
                content_container.select_first_item()

        for notif_widget in self._find_notification_widgets_by_status_id(deleted_id):
            log.debug(
                f"Removing notification widget {notif_widget} for deleted ID {deleted_id}"
            )
            notif_widget.remove()

    def on_action_failed(self, message: ActionFailed) -> None:
        log.debug(f"Received ActionFailed for post ID {message.post_id}")
        target_id = str(message.post_id)
        matching_posts = self._find_post_widgets_by_status_id(
            target_id,
            remote_host=message.remote_host,
            status_uri=message.status_uri,
        )
        matching_notifs = (
            []
            if message.remote_host
            else self._find_notification_widgets_by_status_id(target_id)
        )

        for post_widget in matching_posts:
            log.debug(
                f"Found matching post widget to hide spinner: {post_widget}"
            )
            post_widget.hide_spinner()

        for notif_widget in matching_notifs:
            if hasattr(notif_widget, "hide_spinner"):
                log.debug(
                    f"Found matching notification widget to hide spinner: {notif_widget}"
                )
                notif_widget.hide_spinner()

        if not matching_posts and not matching_notifs:
            log.warning(
                f"Could not find a Post widget to hide spinner for ID {message.post_id}"
            )
        else:
            log.debug(f"Spinner hidden for post ID {message.post_id}")

    def _find_post_widgets_by_status_id(
        self,
        status_id: str,
        remote_host: str | None = None,
        status_uri: str | None = None,
    ) -> list[Post]:
        """Return Post widgets whose backing status (or reblog target) matches."""
        matches: list[Post] = []
        seen_widget_ids: set[int] = set()
        for container in [self.screen, *self.query(Timelines)]:
            for post_widget in container.query(Post):
                widget_identity = id(post_widget)
                if widget_identity in seen_widget_ids:
                    continue
                seen_widget_ids.add(widget_identity)

                original_status = post_widget.post.get("reblog") or post_widget.post
                if not original_status:
                    continue
                widget_remote_host = getattr(post_widget, "remote_host", None)
                if status_uri and (
                    original_status.get("uri") == status_uri
                    or original_status.get("url") == status_uri
                ):
                    matches.append(post_widget)
                    continue
                if widget_remote_host is None and remote_host is None:
                    if str(original_status.get("id")) == status_id:
                        matches.append(post_widget)
                elif (
                    widget_remote_host == remote_host
                    and remote_host is not None
                    and str(original_status.get("id")) == status_id
                ):
                    matches.append(post_widget)
        return matches

    def _find_notification_widgets_by_status_id(
        self, status_id: str
    ) -> list[Notification]:
        """Return Notification widgets whose status (or reblog target) matches."""
        matches: list[Notification] = []
        seen_widget_ids: set[int] = set()
        for container in [self.screen, *self.query(Timelines)]:
            for notif_widget in container.query(Notification):
                widget_identity = id(notif_widget)
                if widget_identity in seen_widget_ids:
                    continue
                seen_widget_ids.add(widget_identity)

                notif_status = notif_widget.notif.get("status")
                if not notif_status:
                    continue
                original_status = notif_status.get("reblog") or notif_status
                if original_status and str(original_status.get("id")) == status_id:
                    matches.append(notif_widget)
        return matches


    @on(FocusNextTimeline)
    def on_focus_next_timeline(self, message: FocusNextTimeline) -> None:
        self._focus_timeline(1)

    @on(FocusPreviousTimeline)
    def on_focus_previous_timeline(self, message: FocusPreviousTimeline) -> None:
        self._focus_timeline(-1)

    def _focus_timeline(self, offset: int) -> None:
        """Focus the timeline offset from the current focused timeline."""
        timelines = self.query(Timeline)
        if not timelines:
            return
        for i, timeline in enumerate(timelines):
            if timeline.has_focus:
                timelines[(i + offset) % len(timelines)].focus()
                return
        # If none focused, focus the first timeline
        timelines.first().focus()

    def action_focus_next_column(self) -> None:
        """Focus the next visible timeline column."""
        self._focus_timeline(1)

    def action_focus_previous_column(self) -> None:
        """Focus the previous visible timeline column."""
        self._focus_timeline(-1)

    def _move_focused_column(self, offset: int) -> None:
        """Swap the focused timeline column with its left/right neighbor and persist."""
        if self._is_modal_or_splash_active() or not self.config:
            return
        try:
            timelines_container = self.query_one(Timelines)
        except Exception:
            return
        visible = list(timelines_container.query(Timeline))
        if len(visible) < 2:
            return

        focused_idx = next((i for i, tl in enumerate(visible) if tl.has_focus), None)
        if focused_idx is None:
            return
        target_idx = focused_idx + offset
        if not (0 <= target_idx < len(visible)):
            return

        focused_tl = visible[focused_idx]
        neighbor_tl = visible[target_idx]
        if offset < 0:
            timelines_container.move_child(focused_tl, before=neighbor_tl)
        else:
            timelines_container.move_child(focused_tl, after=neighbor_tl)
        focused_tl.scroll_visible(animate=False)
        focused_tl.focus()

        order = self.config.get_ordered_timeline_ids()
        if focused_tl.id in order and neighbor_tl.id in order:
            idx_a = order.index(focused_tl.id)
            idx_b = order.index(neighbor_tl.id)
            order[idx_a], order[idx_b] = order[idx_b], order[idx_a]
            self.config.timeline_order = order
            self.config.save_config()

    def action_move_column_left(self) -> None:
        """Move the focused timeline column one position to the left."""
        self._move_focused_column(-1)

    def action_move_column_right(self) -> None:
        """Move the focused timeline column one position to the right."""
        self._move_focused_column(1)

    @on(ViewProfile)
    def on_view_profile(self, message: ViewProfile) -> None:
        if isinstance(self.screen, ModalScreen):
            return
        self.pause_timers()
        self.push_screen(
            ProfileScreen(
                message.account_id,
                self.api,
                account_query=message.account_query,
            ),
            self.on_profile_screen_dismiss,
        )

    @on(ViewHashtag)
    def on_view_hashtag(self, message: ViewHashtag) -> None:
        """Called when a hashtag is clicked."""
        if isinstance(self.screen, ModalScreen):
            return
        self.pause_timers()
        self.push_screen(
            HashtagTimeline(hashtag=message.hashtag, api=self.api),
            self.on_hashtag_screen_dismiss,
        )

    @on(ViewConversation)
    def on_view_conversation(self, message: ViewConversation) -> None:
        """Called when a conversation is selected."""
        if isinstance(self.screen, ModalScreen):
            return
        self.pause_timers()
        self.push_screen(
            ConversationScreen(
                conversation_id=message.conversation_id,
                last_status_id=message.last_status_id,
                api=self.api,
            ),
            self.on_conversation_screen_dismiss,
        )

    def on_hashtag_screen_dismiss(self, _) -> None:
        """Called when the hashtag timeline screen is dismissed."""
        self.resume_timers()

    @on(ConversationRead)
    def on_conversation_read(self, message: ConversationRead) -> None:
        """Called when a conversation has been marked as read."""
        try:
            # Update the cache immediately
            self.cache.mark_conversation_as_read(message.conversation_id)

            # Find the summary widget and update it for responsiveness
            summary_widget = self.query_one(f"#conv-{message.conversation_id}")
            summary_widget.conversation["unread"] = False
            summary_widget.remove_class("unread")
            summary_widget.border_title = summary_widget.border_title.replace(
                "📩", "📭"
            )
        except Exception as e:
            log.warning(
                f"Could not update conversation summary after marking as read: {e}"
            )

    def on_conversation_screen_dismiss(self, conversation_id: str) -> None:
        """Called when the conversation screen is dismissed."""
        self.resume_timers()
        try:
            # Trigger a refresh from the server to confirm
            self.query_one("#direct").refresh_posts()
        except Exception as e:
            log.warning(
                f"Could not refresh DM timeline after closing conversation: {e}"
            )

    def action_link_clicked(self, link: str) -> None:
        """Called when a link is clicked."""
        import webbrowser
        from urllib.parse import urlparse

        parsed = urlparse(link)
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https"}:
            self.notify(
                f"Blocked non-web link scheme: {scheme or 'unknown'}",
                severity="warning",
            )
            log.warning("Blocked opening link with scheme '%s': %s", scheme, link)
            return

        webbrowser.open(link)

    def on_profile_screen_dismiss(self, _) -> None:
        """Called when the profile screen is dismissed."""
        self.resume_timers()

    def action_toggle_dms(self) -> None:
        """Toggles the visibility of the Direct Messages timeline."""
        self.config.direct_timeline_enabled = not self.config.direct_timeline_enabled
        self.config.save_config()

        try:
            timelines_container = self.query_one(Timelines)
            dm_timeline_query = timelines_container.query("#direct")

            if self.config.direct_timeline_enabled:
                # Show the timeline
                self.query_one(CustomHeader).hide_dm_notification()
                if not dm_timeline_query:  # If it doesn't exist, create it
                    new_timeline = Timeline("Direct Messages", id="direct")
                    mounted_timelines = list(timelines_container.query(Timeline))
                    order = self.config.get_ordered_timeline_ids()
                    dm_pos = order.index("direct") if "direct" in order else len(order)
                    before_widget = next(
                        (
                            tl
                            for tl in mounted_timelines
                            if tl.id in order and order.index(tl.id) > dm_pos
                        ),
                        None,
                    )
                    if before_widget is not None:
                        timelines_container.mount(new_timeline, before=before_widget)
                    else:
                        timelines_container.mount(new_timeline)
                    new_timeline.scroll_visible()  # Make sure it's visible
                    new_timeline.focus()  # Focus the new timeline
            else:
                # Hide the timeline
                if dm_timeline_query:
                    timeline_to_remove = dm_timeline_query.first()
                    # If the timeline to be removed has focus, move focus first
                    if timeline_to_remove.has_focus:
                        all_timelines = timelines_container.query(Timeline)
                        try:
                            idx = all_timelines.nodes.index(timeline_to_remove)
                            if idx > 0:
                                all_timelines[idx - 1].focus()
                            elif len(all_timelines) > 1:
                                all_timelines[1].focus()
                        except ValueError:
                            # Fallback if something goes wrong
                            if len(all_timelines) > 1:
                                all_timelines[0].focus()
                    timeline_to_remove.remove()

        except Exception as e:
            log.error(f"Error toggling DM timeline smoothly: {e}", exc_info=True)
            # Fallback to the old method if the smooth one fails
            try:
                self.query_one(Timelines).remove()
                self.mount(Timelines())
            except Exception as fallback_e:
                log.error(
                    f"Error re-rendering timelines after DM toggle fallback: {fallback_e}",
                    exc_info=True,
                )

        self.call_later(self.check_layout_mode)

    def action_view_profile(self) -> None:
        """An action to view the profile of the selected post's author."""
        focused = self.query("Timeline:focus")
        if focused:
            focused.first().view_profile()

    def action_like_post(self) -> None:
        """An action to like the selected post."""
        focused = self.query("Timeline:focus")
        if focused:
            focused.first().like_post()

    def action_boost_post(self) -> None:
        """An action to boost the selected post."""
        focused = self.query("Timeline:focus")
        if focused:
            focused.first().boost_post()

    def action_scroll_up(self) -> None:
        """An action to scroll up the focused timeline."""
        focused = self.query("Timeline:focus")
        if focused:
            focused.first().scroll_up()

    def action_scroll_down(self) -> None:
        """An action to scroll down the focused timeline."""
        focused = self.query("Timeline:focus")
        if focused:
            focused.first().scroll_down()

    def action_go_to_top(self) -> None:
        """An action to scroll to the top of the focused timeline."""
        focused = self.query("Timeline:focus")
        if focused:
            focused.first().go_to_top()

    def action_show_urls(self) -> None:
        """Find the selected post and show the URL selector screen."""
        post_to_extract = None

        # Case 1: A modal screen is active (e.g., Thread, Conversation)
        if isinstance(self.screen, ModalScreen) and hasattr(
            self.screen, "selected_item"
        ):
            selected_item = self.screen.selected_item
            if isinstance(selected_item, Post):
                post_to_extract = selected_item.post

        # Case 2: A main timeline is focused
        else:
            focused = self.query("Timeline:focus")
            if focused:
                selected_item = focused.first().content_container.selected_item
                if isinstance(selected_item, Post):
                    post_to_extract = selected_item.post
                elif isinstance(
                    selected_item, Notification
                ) and selected_item.notif.get("status"):
                    post_to_extract = selected_item.notif["status"]

        if post_to_extract:
            self.pause_timers()
            self.push_screen(
                URLSelectorScreen(post_to_extract), lambda _: self.resume_timers()
            )
        else:
            self.notify("No post selected or post has no content.", severity="warning")

    def action_copy_link(self) -> None:
        """An action to copy the selected post link to clipboard."""
        if isinstance(self.screen, ModalScreen) and hasattr(
            self.screen, "selected_item"
        ):
            selected_item = self.screen.selected_item
            if isinstance(selected_item, Post):
                status = selected_item.post.get("reblog") or selected_item.post
                url = status.get("url") or status.get("uri")
                if url:
                    try:
                        import clipman
                        try:
                            clipman.init()
                        except Exception:  # nosec B110 - clipman initialization may fail if no display
                            pass
                        clipman.set(url)
                    except Exception as clip_err:  # nosec B110 - best-effort clipboard copy
                        log.debug("Could not copy URL to system clipboard: %s", clip_err)
                    self.notify(f"Copied link to clipboard: {url}")
                    return
        focused = self.query("Timeline:focus")
        if focused:
            focused.first().copy_link()

    def action_switch_profile(self) -> None:
        """An action to switch the user profile."""
        if self._is_modal_or_splash_active():
            return
        self.pause_timers()
        profiles = profile_manager.get_profiles()
        self.push_screen(
            ProfileSelectionScreen(profiles), self.on_profile_selected_for_switch
        )

    def on_profile_selected_for_switch(self, profile_name: str | None) -> None:
        """Called when a profile is selected from the switcher."""
        if profile_name == "add_new_profile":
            self.show_login_screen(on_cancel=self.on_profile_selected_for_switch)
        elif not profile_name:
            self.resume_timers()
        elif self.config is None or profile_name != self.config.profile_path.name:
            self.switch_profile(profile_name)
        else:
            # If the same profile is chosen, or selection is cancelled, just resume
            self.resume_timers()

    def bind_keys(self):
        """(Re)bind all keys from the keybind manager."""
        if self._bound_keys:
            for key in self._bound_keys:
                self.bind(key, "", show=False)
            self._bound_keys.clear()

        # Load the latest map from disk (in case it was just changed)
        self.keybind_manager.load_keymap()

        # Bind the new keys without showing them in the footer (help screen covers these)
        for action, key in self.keybind_manager.keymap.items():
            self.bind(
                key,
                action,
                description=self.keybind_manager.action_descriptions.get(action, ""),
                show=False,
            )
            self._bound_keys.add(key)
        self.bind("x", "show_urls", description="Extract URLs from post", show=False)

    def _dismiss_splash_screen(self) -> None:
        self._timelines_ready = True
        for screen in list(self._screen_stack):
            if isinstance(screen, SplashScreen):
                try:
                    if self.screen is screen:
                        self.pop_screen()
                    else:
                        self._screen_stack.remove(screen)
                except Exception:  # nosec B110 - splash screen may already be popped
                    pass
        if isinstance(self.screen, SplashScreen):
            try:
                self.pop_screen()
            except Exception:  # nosec B110 - splash screen already dismissed
                pass

    def get_autocomplete_provider(self) -> AutocompleteProvider | None:
        if not self.autocomplete_provider and self.api and self.config:
            try:
                self.autocomplete_provider = AutocompleteProvider(
                    self.api, self.config, self.me
                )
            except Exception as exc:  # pragma: no cover - depends on runtime API availability
                log.warning("Unable to initialize autocomplete provider: %s", exc)
                self.autocomplete_provider = None
        return self.autocomplete_provider

    def switch_profile(self, profile_name: str) -> None:
        """Performs a soft restart to switch to a new profile."""
        log.info(f"Switching profile to {profile_name}...")
        self._tear_down_profile()
        self.load_profile(profile_name)

    def _tear_down_profile(self):
        """Removes the current profile's UI and data."""
        log.debug("Tearing down current profile.")
        self._timelines_ready = False
        self._profile_load_generation += 1

        if self._timelines_widget:
            self._timelines_widget = None

        for timelines_widget in list(self.query(Timelines)):
            try:
                timelines_widget.remove()
            except Exception as e:
                log.warning(f"Could not remove Timelines widget during tear down: {e}")

        self.api = None
        self.config = None
        self.cache = None
        self.me = None
        self.notified_dm_ids = set()
        self._pending_post_actions.clear()
        self.sub_title = ""
        self.autocomplete_provider = None

    def pause_timers(self):
        """Pauses all timeline timers."""
        for timeline in self.query(Timeline):
            timeline.pause_timers()

    def resume_timers(self):
        """Resumes all timeline timers."""
        for timeline in self.query(Timeline):
            timeline.resume_timers()

    def action_view_log(self) -> None:
        """An action to view the application log file."""
        if self._is_modal_or_splash_active():
            return
        if self._debug and self.log_file_path:
            if not isinstance(self.screen, LogViewerScreen):
                self.push_screen(LogViewerScreen(self.log_file_path))


def main():
    parser = argparse.ArgumentParser(
        description="A Textual app to interact with Mastodon."
    )
    parser.add_argument(
        "--no-ssl-verify",
        action="store_false",
        dest="ssl_verify",
        help="Disable SSL verification.",
    )
    parser.add_argument("--debug", action="store_true", help="Enable debug logging.")
    parser.add_argument("--add-account", action="store_true", help="Add a new account.")
    parser.add_argument("--web", action="store_true", help="Run Mastui in web browser / WebView mode.")
    parser.add_argument("--web-host", default="127.0.0.1", help="Host address for web interface (default: 127.0.0.1).")
    parser.add_argument("--web-port", type=int, default=8000, help="Port for web interface (default: 8000).")
    parser.add_argument("--web-token", default=None, help="Secret token required to access web terminal session.")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open web browser.")
    args = parser.parse_args()

    if args.web:
        from mastui.web import run_server

        forwarded = []
        if not args.ssl_verify:
            forwarded.append("--no-ssl-verify")
        if args.debug:
            forwarded.append("--debug")
        if args.add_account:
            forwarded.append("--add-account")

        run_server(
            host=args.web_host,
            port=args.web_port,
            open_browser=not args.no_browser,
            cli_args=forwarded,
            auth_token=args.web_token,
        )
        return

    log_file_path = setup_logging(debug=args.debug)

    action = "add_account" if args.add_account else None
    app = Mastui(action=action, ssl_verify=args.ssl_verify, debug=args.debug)
    app.log_file_path = log_file_path
    app.run()

    if app.log_file_path:
        print(f"Log file written to: {app.log_file_path}")


if __name__ == "__main__":
    main()
