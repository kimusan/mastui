from textual.message import Message
from textual.widget import Widget

class PostStatusUpdate(Message):
    """A message to update a post's status."""
    def __init__(
        self,
        post_data: dict,
        source_post_id: str | None = None,
        source_uri: str | None = None,
    ) -> None:
        self.post_data = post_data
        self.source_post_id = source_post_id
        self.source_uri = source_uri
        super().__init__()


class ActionFailed(Message):
    """A message to indicate that an action failed."""
    def __init__(
        self,
        post_id: str,
        remote_host: str | None = None,
        status_uri: str | None = None,
    ) -> None:
        self.post_id = post_id
        self.remote_host = remote_host
        self.status_uri = status_uri
        super().__init__()


class TimelineData(Message):
    """A message to send timeline data."""
    def __init__(self, timeline_id: str, posts: list) -> None:
        self.timeline_id = timeline_id
        self.posts = posts
        super().__init__()


class FocusNextTimeline(Message):
    """A message to focus the next timeline."""
    pass


class FocusPreviousTimeline(Message):
    """A message to focus the previous timeline."""
    pass


class TimelineUpdate(Message):
    """A message to update the timeline with new posts."""
    def __init__(self, posts: list, since_id: str = None, max_id: str = None) -> None:
        self.posts = posts
        self.since_id = since_id
        self.max_id = max_id
        super().__init__()


class ViewProfile(Message):
    """A message to view a user's profile."""
    def __init__(
        self, account_id: str | None, account_query: str | None = None
    ) -> None:
        self.account_id = account_id
        self.account_query = account_query
        super().__init__()


class ViewHashtag(Message):
    """A message to view a hashtag timeline."""
    def __init__(self, hashtag: str) -> None:
        self.hashtag = hashtag
        super().__init__()


class ViewConversation(Message):
    """A message to view a direct message conversation."""
    def __init__(self, conversation_id: str, last_status_id: str) -> None:
        self.conversation_id = conversation_id
        self.last_status_id = last_status_id
        super().__init__()


class ConversationRead(Message):
    """A message indicating a conversation has been marked as read."""
    def __init__(self, conversation_id: str) -> None:
        self.conversation_id = conversation_id
        super().__init__()

class VoteOnPoll(Message):
    """A message to vote on a poll."""
    def __init__(
        self,
        poll_id: str,
        choice: int,
        timeline_id: str,
        post_id: str,
        remote_host: str | None = None,
        status_url: str | None = None,
    ) -> None:
        self.poll_id = poll_id
        self.choice = choice
        self.timeline_id = timeline_id
        self.post_id = post_id
        self.remote_host = remote_host
        self.status_url = status_url
        super().__init__()


class SelectPost(Message):
    """A message to select a post in a timeline."""
    def __init__(self, post_widget: Widget) -> None:
        self.post_widget = post_widget
        super().__init__()


class ResumeTimers(Message):
    """A message to resume the timeline auto-refresh timers."""
    pass
