from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Label,
    Input,
    Switch,
    Static,
    Select,
    Collapsible,
    ListView,
    ListItem,
    LoadingIndicator,
)
from textual.containers import Grid, Vertical, Horizontal
from textual import on

from mastui.config import (
    BUILTIN_TIMELINE_LABELS,
    MAX_REMOTE_TIMELINES,
    default_timeline_order,
    make_remote_timeline_id,
    normalize_remote_timeline_entry,
    normalize_timeline_order,
)
from mastui.keybind_screen import KeybindScreen
from mastui.languages import (
    LANGUAGE_SELECT_BLANK,
    get_available_language_options,
    get_default_language_codes,
    get_language_label,
    normalize_language_code,
)
from mastui.filter_screen import FiltersScreen
from mastui.mastodon_api import verify_remote_timeline
from mastui.utils import clean_host


class LanguageRow(ListItem):
    """Visual row for a configured language."""

    def __init__(self, label: str, code: str, is_first: bool, is_last: bool) -> None:
        super().__init__(classes="language-row-item")
        self.can_focus = False
        self.label_text = label
        self.code = code
        self.is_first = is_first
        self.is_last = is_last

    def compose(self):
        with Horizontal(classes="language-row"):
            yield Label(f"{self.label_text} ({self.code})", classes="language-row-label")
            with Horizontal(classes="language-row-actions"):
                yield Button(
                    "↑",
                    id=f"language-up-{self.code}",
                    disabled=self.is_first,
                    classes="language-row-button",
                )
                yield Button(
                    "↓",
                    id=f"language-down-{self.code}",
                    disabled=self.is_last,
                    classes="language-row-button",
                )
                yield Button(
                    "x",
                    id=f"language-remove-{self.code}",
                    classes="language-row-button",
                )


class RemoteTimelineRow(ListItem):
    """Visual row for a verified remote Mastodon timeline."""

    def __init__(self, entry: dict) -> None:
        super().__init__(classes="remote-row-item")
        self.can_focus = False
        self.entry = entry

    def compose(self):
        scope_label = "Local" if self.entry.get("scope", "local") == "local" else "Federated"
        status_label = "Enabled" if self.entry.get("enabled", True) else "Hidden"
        with Horizontal(classes="remote-row"):
            yield Label(
                f"{self.entry['host']} ({scope_label}) [{status_label}]",
                classes="remote-row-label",
            )
            with Horizontal(classes="remote-row-actions"):
                yield Button(
                    "x",
                    id=f"remote_remove__{self.entry['id']}",
                    classes="remote-row-button",
                    compact=True,
                )


class TimelineOrderRow(ListItem):
    """Visual row for ordering a timeline column."""

    def __init__(
        self,
        timeline_id: str,
        label: str,
        enabled: bool,
        is_first: bool,
        is_last: bool,
    ) -> None:
        super().__init__(classes="remote-row-item")
        self.can_focus = False
        self.timeline_id = timeline_id
        self.label_text = label
        self.enabled = enabled
        self.is_first = is_first
        self.is_last = is_last

    def compose(self):
        status_label = "Visible" if self.enabled else "Hidden"
        with Horizontal(classes="remote-row"):
            yield Label(
                f"{self.label_text} [{status_label}]",
                classes="remote-row-label",
            )
            with Horizontal(classes="remote-row-actions"):
                yield Button(
                    "↑",
                    id=f"timeline_order_up__{self.timeline_id}",
                    disabled=self.is_first,
                    classes="remote-row-button",
                    compact=True,
                )
                yield Button(
                    "↓",
                    id=f"timeline_order_down__{self.timeline_id}",
                    disabled=self.is_last,
                    classes="remote-row-button",
                    compact=True,
                )


class ConfigScreen(ModalScreen):
    """A modal screen for changing settings."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.language_codes: list[str] = []
        self.remote_timelines: list[dict] = []
        self.timeline_order: list[str] = []
        self._verifying_remote: bool = False

    def compose(self):
        config = self.app.config  # Use the app's config object
        self.language_codes = list(config.post_languages) or get_default_language_codes()
        self.remote_timelines = [
            dict(entry) for entry in getattr(config, "remote_timelines", [])
        ]
        self.timeline_order = normalize_timeline_order(
            getattr(config, "timeline_order", None), self.remote_timelines
        )
        with Vertical(id="config-dialog") as d:
            d.border_title = "Mastui Options"

            with Collapsible(title="Timeline Visibility"):
                with Grid(classes="config-group-body", id="timeline_visibility_grid"):
                    yield Label("Enable Home timeline?", classes="config-label")
                    yield Switch(
                        value=config.home_timeline_enabled, id="home_timeline_enabled"
                    )
                    yield Static()  # Spacer

                    yield Label("Enable Local timeline?", classes="config-label")
                    yield Switch(
                        value=config.local_timeline_enabled, id="local_timeline_enabled"
                    )
                    yield Static()  # Spacer

                    yield Label(
                        "Enable Notifications timeline?", classes="config-label"
                    )
                    yield Switch(
                        value=config.notifications_timeline_enabled,
                        id="notifications_timeline_enabled",
                    )
                    yield Static()  # Spacer

                    yield Label("Enable Federated timeline?", classes="config-label")
                    yield Switch(
                        value=config.federated_timeline_enabled,
                        id="federated_timeline_enabled",
                    )
                    yield Static()  # Spacer

                    yield Label("Enable Direct Messages timeline?", classes="config-label")
                    yield Switch(
                        value=config.direct_timeline_enabled,
                        id="direct_timeline_enabled",
                    )
                    yield Static()  # Spacer

                    for widget in self._remote_visibility_widgets():
                        yield widget

                    yield Label(
                        "Force single-column mode?",
                        classes="config-label",
                        id="force_single_column_label",
                    )
                    yield Switch(
                        value=config.force_single_column, id="force_single_column"
                    )
                    yield Static() # Spacer

            with Collapsible(title="Remote Timelines"):
                with Vertical(classes="language-config-group"):
                    yield Static(
                        f"Add public timelines from other Mastodon servers (max {MAX_REMOTE_TIMELINES}). "
                        "Toggle their visibility under Timeline Visibility.",
                        classes="language-help-text",
                    )
                    with ListView(id="remote_timelines_list"):
                        for row in self._remote_timeline_row_widgets():
                            yield row
                    with Horizontal(id="remote_add_controls"):
                        yield Input(
                            placeholder="e.g. fosstodon.org",
                            id="remote_host_input",
                        )
                        yield Select(
                            [("Local", "local"), ("Federated", "federated")],
                            value="local",
                            allow_blank=False,
                            id="remote_scope_select",
                        )
                        yield Button(
                            "Verify & Add",
                            variant="primary",
                            id="remote_add_button",
                        )
                    with Horizontal(id="remote_status_row"):
                        yield LoadingIndicator(
                            id="remote_verify_spinner", classes="hidden"
                        )
                        yield Static("", id="remote_verify_status")

            with Collapsible(title="Timeline Order"):
                with Vertical(classes="language-config-group"):
                    yield Static(
                        "Set the left-to-right column order of your timelines (or use [ / ] in the main view).",
                        classes="language-help-text",
                    )
                    with ListView(id="timeline_order_list"):
                        for row in self._timeline_order_row_widgets():
                            yield row
                    with Horizontal(id="timeline_order_actions"):
                        yield Button("Reset Order", id="timeline_order_reset_button")

            with Collapsible(title="Auto-Refresh (in minutes)"):
                with Grid(classes="config-group-body", id="auto_refresh_grid"):
                    yield Label("Auto-refresh home?", classes="config-label")
                    yield Switch(value=config.home_auto_refresh, id="home_auto_refresh")
                    yield Input(
                        str(config.home_auto_refresh_interval),
                        id="home_auto_refresh_interval",
                    )

                    yield Label("Auto-refresh local?", classes="config-label")
                    yield Switch(value=config.local_auto_refresh, id="local_auto_refresh")
                    yield Input(
                        str(config.local_auto_refresh_interval),
                        id="local_auto_refresh_interval",
                    )

                    yield Label("Auto-refresh notifications?", classes="config-label")
                    yield Switch(
                        value=config.notifications_auto_refresh,
                        id="notifications_auto_refresh",
                    )
                    yield Input(
                        str(config.notifications_auto_refresh_interval),
                        id="notifications_auto_refresh_interval",
                    )

                    yield Label("Auto-refresh federated?", classes="config-label")
                    yield Switch(
                        value=config.federated_auto_refresh, id="federated_auto_refresh"
                    )
                    yield Input(
                        str(config.federated_auto_refresh_interval),
                        id="federated_auto_refresh_interval",
                    )

                    for widget in self._remote_refresh_widgets():
                        yield widget

            with Collapsible(title="Images & Cache"):
                with Grid(classes="config-group-body"):
                    yield Label("Show images?", classes="config-label")
                    yield Switch(value=config.image_support, id="image_support")
                    yield Select(
                        [
                            ("Auto", "auto"),
                            ("ANSI", "ansi"),
                            ("Sixel", "sixel"),
                            ("TGP (iTerm2)", "tgp"),
                        ],
                        value=config.image_renderer,
                        id="image_renderer",
                    )

                    yield Label(
                        "Auto-prune cache (older than 30 days)?", classes="config-label"
                    )
                    yield Switch(value=config.auto_prune_cache, id="auto_prune_cache")
                    yield Static()  # Spacer

            with Collapsible(title="Notifications"):
                with Grid(classes="config-group-body"):
                    yield Label("Pop-up on new mentions?", classes="config-label")
                    yield Switch(value=config.notifications_popups_mentions, id="notifications_popups_mentions")
                    yield Static()

                    yield Label("Pop-up on new follows?", classes="config-label")
                    yield Switch(value=config.notifications_popups_follows, id="notifications_popups_follows")
                    yield Static()

                    yield Label("Pop-up on new reblogs?", classes="config-label")
                    yield Switch(value=config.notifications_popups_reblogs, id="notifications_popups_reblogs")
                    yield Static()

                    yield Label("Pop-up on new favourites?", classes="config-label")
                    yield Switch(value=config.notifications_popups_favourites, id="notifications_popups_favourites")
                    yield Static()

            with Collapsible(title="Posting Languages"):
                with Vertical(classes="language-config-group"):
                    yield Static(
                        "Languages appear in compose/reply screens in the order below.",
                        classes="language-help-text",
                    )
                    with ListView(id="language_rows_list"):
                        for row in self._language_row_widgets():
                            yield row
                    with Horizontal(id="language_add_controls"):
                        yield Select(
                            get_available_language_options(self.language_codes),
                            prompt="Add language...",
                            id="language_add_select",
                        )
                        yield Input(
                            placeholder="or type ISO code",
                            id="language_add_input",
                        )
                        yield Button("Add", id="language_add_button")
                    with Horizontal(id="language_list_actions"):
                        yield Button("Reset to Defaults", id="language_reset_button")

            with Horizontal(id="config-buttons"):
                yield Button("Customize Keys", id="keybinds")
                yield Button("Manage Filters", id="manage_filters")
                yield Button("Save", variant="primary", id="save")
                yield Button("Cancel", id="cancel")

    @on(Input.Submitted, "#remote_host_input")
    def on_remote_host_submitted(self) -> None:
        self._start_remote_timeline_verification()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button_id = event.button.id
        if button_id == "save":
            self.save_settings()
            self.dismiss(True)
        elif button_id == "keybinds":
            self.app.push_screen(
                KeybindScreen(self.app.keybind_manager), self.on_keybind_screen_dismiss
            )
        elif button_id == "manage_filters":
            self.app.push_screen(FiltersScreen(self.app.api))
        elif button_id == "remote_add_button":
            self._start_remote_timeline_verification()
        elif button_id and button_id.startswith("remote_remove__"):
            remote_id = button_id.split("remote_remove__", 1)[1]
            self._remove_remote_timeline(remote_id)
        elif button_id == "timeline_order_reset_button":
            self.timeline_order = default_timeline_order(self.remote_timelines)
            self._render_timeline_order_rows()
        elif button_id and button_id.startswith("timeline_order_up__"):
            tid = button_id.split("timeline_order_up__", 1)[1]
            self._move_timeline_order(tid, -1)
        elif button_id and button_id.startswith("timeline_order_down__"):
            tid = button_id.split("timeline_order_down__", 1)[1]
            self._move_timeline_order(tid, 1)
        elif button_id == "language_add_button":
            self._add_language_from_controls()
        elif button_id == "language_reset_button":
            self.language_codes = get_default_language_codes()
            self._render_language_rows()
            self._refresh_language_select()
        elif button_id and button_id.startswith("language-"):
            if self._handle_language_action(button_id):
                return
        else:
            self.dismiss(False)

    def on_keybind_screen_dismiss(self, result: bool) -> None:
        if result:
            self.app.bind_keys()


    @on(Collapsible.Toggled)
    def on_collapsible_toggled(self, event: Collapsible.Toggled) -> None:
        """When a collapsible is opened, close the others."""
        if not event.collapsible.collapsed:
            for collapsible in self.query(Collapsible):
                if collapsible is not event.collapsible:
                    collapsible.collapsed = True

    def on_switch_changed(self, event: Switch.Changed) -> None:
        switch_id = event.switch.id or ""
        if switch_id == "auto_prune_cache" and event.value:
            self.app.prune_cache()
        elif switch_id.startswith("remote_vis__"):
            remote_id = switch_id.split("remote_vis__", 1)[1]
            for entry in self.remote_timelines:
                if entry["id"] == remote_id:
                    entry["enabled"] = bool(event.value)
                    break
            self._render_remote_timeline_rows()
            self._render_timeline_order_rows()
        elif switch_id in {
            "home_timeline_enabled",
            "local_timeline_enabled",
            "notifications_timeline_enabled",
            "federated_timeline_enabled",
            "direct_timeline_enabled",
        }:
            self._render_timeline_order_rows()

    def _remote_timeline_row_widgets(self):
        if not self.remote_timelines:
            empty_item = ListItem(
                Static(
                    "No remote timelines configured yet.",
                    classes="language-empty",
                )
            )
            empty_item.disabled = True
            yield empty_item
            return
        for entry in self.remote_timelines:
            yield RemoteTimelineRow(entry)

    def _remote_visibility_widgets(self):
        for entry in self.remote_timelines:
            scope_label = "Local" if entry.get("scope", "local") == "local" else "Federated"
            yield Label(
                f"Enable {entry['host']} ({scope_label})?",
                classes="config-label remote-vis-item",
            )
            yield Switch(
                value=entry.get("enabled", True),
                id=f"remote_vis__{entry['id']}",
                classes="remote-vis-item",
            )
            yield Static(classes="remote-vis-item")

    def _remote_refresh_widgets(self):
        for entry in self.remote_timelines:
            scope_label = "Local" if entry.get("scope", "local") == "local" else "Federated"
            yield Label(
                f"Auto-refresh {entry['host']} ({scope_label})?",
                classes="config-label remote-refresh-item",
            )
            yield Switch(
                value=entry.get("auto_refresh", True),
                id=f"remote_refresh__{entry['id']}",
                classes="remote-refresh-item",
            )
            yield Input(
                str(entry.get("auto_refresh_interval", 2.0)),
                id=f"remote_interval__{entry['id']}",
                classes="remote-refresh-item",
            )

    def _sync_remote_controls_to_state(self) -> None:
        """Read current switch and interval inputs into self.remote_timelines."""
        for entry in self.remote_timelines:
            rid = entry["id"]
            try:
                entry["enabled"] = bool(
                    self.query_one(f"#remote_vis__{rid}", Switch).value
                )
            except Exception:  # nosec B110 - control may not be mounted during updates
                pass
            try:
                entry["auto_refresh"] = bool(
                    self.query_one(f"#remote_refresh__{rid}", Switch).value
                )
            except Exception:  # nosec B110
                pass
            try:
                raw_val = self.query_one(f"#remote_interval__{rid}", Input).value
                parsed = round(float(raw_val), 2)
                if parsed > 0:
                    entry["auto_refresh_interval"] = parsed
            except Exception:  # nosec B110
                pass

    def _render_remote_timeline_rows(self) -> None:
        list_view = self.query_one("#remote_timelines_list", ListView)
        for child in list(list_view.children):
            child.remove()
        for row in self._remote_timeline_row_widgets():
            list_view.mount(row)

    def _render_remote_visibility_and_refresh(self) -> None:
        vis_grid = self.query_one("#timeline_visibility_grid", Grid)
        for widget in list(vis_grid.query(".remote-vis-item")):
            widget.remove()
        anchor = self.query_one("#force_single_column_label", Label)
        for widget in self._remote_visibility_widgets():
            vis_grid.mount(widget, before=anchor)

        refresh_grid = self.query_one("#auto_refresh_grid", Grid)
        for widget in list(refresh_grid.query(".remote-refresh-item")):
            widget.remove()
        for widget in self._remote_refresh_widgets():
            refresh_grid.mount(widget)

    def _set_remote_verify_state(self, verifying: bool, message: str = "") -> None:
        self._verifying_remote = verifying
        spinner = self.query_one("#remote_verify_spinner", LoadingIndicator)
        spinner.set_class(not verifying, "hidden")
        self.query_one("#remote_verify_status", Static).update(message)
        self.query_one("#remote_add_button", Button).disabled = verifying

    def _start_remote_timeline_verification(self) -> None:
        if self._verifying_remote:
            return
        self._sync_remote_controls_to_state()

        if len(self.remote_timelines) >= MAX_REMOTE_TIMELINES:
            msg = f"Maximum of {MAX_REMOTE_TIMELINES} remote timelines reached."
            self.query_one("#remote_verify_status", Static).update(msg)
            self.app.notify(msg, severity="warning")
            return

        host_input = self.query_one("#remote_host_input", Input)
        scope_select = self.query_one("#remote_scope_select", Select)
        host = clean_host(host_input.value)
        scope = str(scope_select.value or "local")

        if not host:
            msg = "Please enter a valid Mastodon server hostname."
            self.query_one("#remote_verify_status", Static).update(msg)
            self.app.notify(msg, severity="warning")
            return

        home_host = clean_host(getattr(self.app.config, "mastodon_host", "") or "")
        if home_host and host == home_host:
            msg = f"{host} is your home instance — enable Local or Federated above instead."
            self.query_one("#remote_verify_status", Static).update(msg)
            self.app.notify(msg, severity="warning")
            return

        candidate_id = make_remote_timeline_id(host, scope)
        if any(item["id"] == candidate_id for item in self.remote_timelines):
            scope_label = "Local" if scope == "local" else "Federated"
            msg = f"{host} ({scope_label}) is already added."
            self.query_one("#remote_verify_status", Static).update(msg)
            self.app.notify(msg, severity="warning")
            return

        self._set_remote_verify_state(True, f"Verifying {host}...")
        ssl_verify = getattr(self.app, "ssl_verify", True)

        def worker():
            ok, err = verify_remote_timeline(
                host, local_only=(scope == "local"), ssl_verify=ssl_verify
            )
            self.app.call_from_thread(self._on_remote_verified, host, scope, ok, err)

        self.run_worker(worker, thread=True, exclusive=True)

    def _on_remote_verified(
        self, host: str, scope: str, ok: bool, error: str | None
    ) -> None:
        if not self.is_mounted:
            return
        if not ok:
            err_msg = error or f"Could not verify {host}."
            self._set_remote_verify_state(False, err_msg)
            self.app.notify(err_msg, severity="error")
            return

        if len(self.remote_timelines) >= MAX_REMOTE_TIMELINES:
            msg = f"Maximum of {MAX_REMOTE_TIMELINES} remote timelines reached."
            self._set_remote_verify_state(False, msg)
            self.app.notify(msg, severity="warning")
            return

        entry = normalize_remote_timeline_entry(
            {
                "host": host,
                "scope": scope,
                "enabled": True,
                "auto_refresh": True,
                "auto_refresh_interval": 2.0,
            }
        )
        if entry and not any(item["id"] == entry["id"] for item in self.remote_timelines):
            self.remote_timelines.append(entry)
        self.timeline_order = normalize_timeline_order(
            self.timeline_order, self.remote_timelines
        )
        self.query_one("#remote_host_input", Input).value = ""
        self._render_remote_timeline_rows()
        self._render_remote_visibility_and_refresh()
        self._render_timeline_order_rows()
        scope_label = "Local" if scope == "local" else "Federated"
        self._set_remote_verify_state(False, f"Verified and added {host} ({scope_label}).")
        self.app.notify(f"Added {host} ({scope_label}).", severity="information")

    def _remove_remote_timeline(self, remote_id: str) -> None:
        self._sync_remote_controls_to_state()
        self.remote_timelines = [
            item for item in self.remote_timelines if item["id"] != remote_id
        ]
        self.timeline_order = normalize_timeline_order(
            self.timeline_order, self.remote_timelines
        )
        self._render_remote_timeline_rows()
        self._render_remote_visibility_and_refresh()
        self._render_timeline_order_rows()
        self.query_one("#remote_verify_status", Static).update("")

    def _timeline_display_info(self, timeline_id: str) -> tuple[str, bool]:
        """Return (display_label, is_enabled) for a built-in or remote timeline ID."""
        if timeline_id in BUILTIN_TIMELINE_LABELS:
            switch_id = f"#{timeline_id}_timeline_enabled"
            try:
                enabled = bool(self.query_one(switch_id, Switch).value)
            except Exception:
                config = self.app.config
                enabled = bool(getattr(config, f"{timeline_id}_timeline_enabled", False))
            return BUILTIN_TIMELINE_LABELS[timeline_id], enabled

        for entry in self.remote_timelines:
            if entry["id"] == timeline_id:
                scope_label = "Local" if entry.get("scope", "local") == "local" else "Federated"
                return f"{entry['host']} ({scope_label})", bool(entry.get("enabled", True))
        return timeline_id, False

    def _timeline_order_row_widgets(self):
        ordered = normalize_timeline_order(self.timeline_order, self.remote_timelines)
        self.timeline_order = ordered
        last_index = len(ordered) - 1
        for index, tid in enumerate(ordered):
            label, enabled = self._timeline_display_info(tid)
            yield TimelineOrderRow(
                tid, label, enabled, index == 0, index == last_index
            )

    def _render_timeline_order_rows(self) -> None:
        list_view = self.query_one("#timeline_order_list", ListView)
        for child in list(list_view.children):
            child.remove()
        for row in self._timeline_order_row_widgets():
            list_view.mount(row)

    def _move_timeline_order(self, timeline_id: str, offset: int) -> None:
        ordered = normalize_timeline_order(self.timeline_order, self.remote_timelines)
        try:
            current_index = ordered.index(timeline_id)
        except ValueError:
            return
        new_index = current_index + offset
        if not 0 <= new_index < len(ordered):
            return
        ordered[current_index], ordered[new_index] = (
            ordered[new_index],
            ordered[current_index],
        )
        self.timeline_order = ordered
        self._render_timeline_order_rows()

    def _language_row_widgets(self):
        if not self.language_codes:
            yield Static(
                "No languages configured. Add at least one to enable composing.",
                classes="language-empty",
            )
            return
        last_index = len(self.language_codes) - 1
        for index, code in enumerate(self.language_codes):
            label = get_language_label(code)
            yield LanguageRow(label, code, index == 0, index == last_index)

    def _render_language_rows(self) -> None:
        list_view = self.query_one("#language_rows_list", ListView)
        for child in list(list_view.children):
            child.remove()
        for row in self._language_row_widgets():
            list_view.mount(row)

    def _refresh_language_select(self) -> None:
        select = self.query_one("#language_add_select", Select)
        options = get_available_language_options(self.language_codes)
        select.set_options(options)
        select.clear()

    def _add_language_from_controls(self) -> None:
        select = self.query_one("#language_add_select", Select)
        manual_input = self.query_one("#language_add_input", Input)
        select_value = None if select.value is LANGUAGE_SELECT_BLANK else select.value
        candidate = select_value or manual_input.value
        normalized = normalize_language_code(candidate)
        if not normalized:
            self.app.notify("Select or type a language code to add.", severity="warning")
            return
        if normalized in self.language_codes:
            self.app.notify("Language already in the list.", severity="warning")
            return
        self.language_codes.append(normalized)
        manual_input.value = ""
        self._render_language_rows()
        self._refresh_language_select()

    def _move_language(self, code: str, offset: int) -> None:
        try:
            current_index = self.language_codes.index(code)
        except ValueError:
            return
        new_index = current_index + offset
        if not 0 <= new_index < len(self.language_codes):
            return
        self.language_codes[current_index], self.language_codes[new_index] = (
            self.language_codes[new_index],
            self.language_codes[current_index],
        )

    def _handle_language_action(self, button_id: str) -> bool:
        try:
            _, action, code = button_id.split("-", 2)
        except ValueError:
            return False

        if action == "remove":
            self.language_codes = [c for c in self.language_codes if c != code]
        elif action == "up":
            self._move_language(code, -1)
        elif action == "down":
            self._move_language(code, 1)
        else:
            return False

        self._render_language_rows()
        self._refresh_language_select()
        return True

    def save_settings(self):
        """Saves the current settings to the config object."""
        config = self.app.config
        config.home_auto_refresh = self.query_one("#home_auto_refresh").value
        config.home_auto_refresh_interval = round(float(
            self.query_one("#home_auto_refresh_interval").value
        ), 2)
        config.local_auto_refresh = self.query_one("#local_auto_refresh").value
        config.local_auto_refresh_interval = round(float(
            self.query_one("#local_auto_refresh_interval").value
        ), 2)
        config.notifications_auto_refresh = self.query_one(
            "#notifications_auto_refresh"
        ).value
        config.notifications_auto_refresh_interval = round(float(
            self.query_one("#notifications_auto_refresh_interval").value
        ), 2)
        config.federated_auto_refresh = self.query_one("#federated_auto_refresh").value
        config.federated_auto_refresh_interval = round(float(
            self.query_one("#federated_auto_refresh_interval").value
        ), 2)
        config.image_support = self.query_one("#image_support").value
        config.image_renderer = self.query_one("#image_renderer").value
        config.auto_prune_cache = self.query_one("#auto_prune_cache").value
        config.home_timeline_enabled = self.query_one("#home_timeline_enabled").value
        config.local_timeline_enabled = self.query_one("#local_timeline_enabled").value
        config.notifications_timeline_enabled = self.query_one(
            "#notifications_timeline_enabled"
        ).value
        config.federated_timeline_enabled = self.query_one(
            "#federated_timeline_enabled"
        ).value
        config.direct_timeline_enabled = self.query_one(
            "#direct_timeline_enabled"
        ).value
        config.force_single_column = self.query_one("#force_single_column").value

        # Save notification settings
        config.notifications_popups_mentions = self.query_one("#notifications_popups_mentions").value
        config.notifications_popups_follows = self.query_one("#notifications_popups_follows").value
        config.notifications_popups_reblogs = self.query_one("#notifications_popups_reblogs").value
        config.notifications_popups_favourites = self.query_one("#notifications_popups_favourites").value

        if not self.language_codes:
            self.language_codes = get_default_language_codes()
            self._render_language_rows()
            self.app.notify(
                "At least one compose language is required. Restored defaults.",
                severity="warning",
            )
        config.post_languages = list(self.language_codes)

        self._sync_remote_controls_to_state()
        previous_remote_ids = {
            item["id"] for item in getattr(config, "remote_timelines", [])
        }
        new_remote_ids = {item["id"] for item in self.remote_timelines}
        removed_ids = previous_remote_ids - new_remote_ids
        config.remote_timelines = [dict(item) for item in self.remote_timelines]
        config.timeline_order = normalize_timeline_order(
            self.timeline_order, config.remote_timelines
        )
        cache = getattr(self.app, "cache", None)
        if cache and removed_ids:
            for removed_id in removed_ids:
                cache.delete_timeline(removed_id)
        
        config.save_config()
