from mastodon import Mastodon, MastodonError
from mastodon.errors import (
    MastodonAPIError,
    MastodonNotFoundError,
    MastodonUnauthorizedError,
)
from requests import Session
from requests.exceptions import RequestException
import logging

log = logging.getLogger(__name__)


def get_api(config_obj):
    """Initializes and returns a Mastodon API instance."""
    conf = config_obj
    if conf.mastodon_access_token:
        s = Session()
        s.verify = conf.ssl_verify
        return Mastodon(
            access_token=conf.mastodon_access_token,
            api_base_url=f"https://{conf.mastodon_host}",
            session=s,
            mastodon_version="4.0.0",
        )
    return None


def get_public_api(host: str, ssl_verify: bool = True, request_timeout: float = 15.0):
    """Initializes and returns an unauthenticated Mastodon API client for a remote host."""
    s = Session()
    s.verify = ssl_verify
    return Mastodon(
        api_base_url=f"https://{host}",
        session=s,
        mastodon_version="4.0.0",
        request_timeout=request_timeout,
    )


def verify_remote_timeline(
    host: str, local_only: bool = True, ssl_verify: bool = True
) -> tuple[bool, str | None]:
    """Verify that a remote server exposes an accessible public timeline."""
    try:
        api = get_public_api(host, ssl_verify=ssl_verify, request_timeout=10.0)
        posts = api.timeline_public(local=local_only, limit=1)
        if not isinstance(posts, list):
            return (
                False,
                f"Unexpected response from '{host}' when fetching its public timeline.",
            )
        return True, None
    except MastodonUnauthorizedError:
        return (
            False,
            f"'{host}' requires authentication to view its public timeline.",
        )
    except MastodonNotFoundError:
        return (
            False,
            f"Public timeline endpoint not found on '{host}'. Is it a Mastodon server?",
        )
    except MastodonAPIError as e:
        log.warning(
            "Mastodon API error verifying remote timeline on '%s': %s", host, e
        )
        status_code = e.args[1] if len(e.args) > 1 else None
        if status_code in (401, 403):
            return (
                False,
                f"'{host}' does not allow unauthenticated public timeline access.",
            )
        return False, f"Server '{host}' returned an API error: {e}"
    except MastodonError as e:
        log.warning("Mastodon error verifying remote timeline on '%s': %s", host, e)
        msg = str(e)
        if "Expecting value" in msg:
            return (
                False,
                f"Could not parse response from '{host}'. It may not be a Mastodon server.",
            )
        return False, f"Could not verify '{host}': {msg}"
    except (RequestException, OSError, ValueError, TypeError) as e:
        log.warning("Network error verifying remote timeline on '%s': %s", host, e)
        return False, f"Could not connect to '{host}': {e}"


def login(host, client_id, client_secret, auth_code, ssl_verify=True):
    """Logs in to a Mastodon instance using an auth code and returns the API object or an error."""
    try:
        s = Session()
        s.verify = ssl_verify
        mastodon = Mastodon(
            client_id=client_id,
            client_secret=client_secret,
            api_base_url=f"https://{host}",
            session=s,
            mastodon_version="4.0.0",
        )
        access_token = mastodon.log_in(
            code=auth_code,
            redirect_uri="urn:ietf:wg:oauth:2.0:oob",
            scopes=["read", "write", "follow", "push"],
        )
        # Create the content for the .env file
        env_content = (
            f"MASTODON_HOST={host}\n"
            f"MASTODON_CLIENT_ID={client_id}\n"
            f"MASTODON_CLIENT_SECRET={client_secret}\n"
            f"MASTODON_ACCESS_TOKEN={access_token}\n"
        )

        final_session = Session()
        final_session.verify = ssl_verify
        # Re-initialize with the new access token
        api = Mastodon(
            access_token=access_token,
            api_base_url=f"https://{host}",
            session=final_session,
        )
        return api, env_content, None
    except MastodonError as e:
        log.error(f"Mastodon API error during login for host '{host}': {e}", exc_info=True)
        return None, None, str(e)
    except (RequestException, OSError, ValueError, TypeError) as e:
        log.error(f"Unexpected error during login for host '{host}': {e}", exc_info=True)
        return None, None, str(e)


def create_app(host, ssl_verify=True):
    """Creates a new Mastodon app and returns the auth URL."""
    try:
        s = Session()
        s.verify = ssl_verify
        client_id, client_secret = Mastodon.create_app(
            "mastui",
            api_base_url=f"https://{host}",
            scopes=["read", "write", "follow", "push"],
            redirect_uris="urn:ietf:wg:oauth:2.0:oob",
            session=s,
        )

        mastodon = Mastodon(
            client_id=client_id,
            client_secret=client_secret,
            api_base_url=f"https://{host}",
            session=s,
            mastodon_version="4.0.0",
        )
        auth_url = mastodon.auth_request_url(
            redirect_uris="urn:ietf:wg:oauth:2.0:oob",
            scopes=["read", "write", "follow", "push"],
        )
        return auth_url, client_id, client_secret, None

    except MastodonError as e:
        log.error(
            f"Mastodon API error during app creation for host '{host}': {e}",
            exc_info=True,
        )

        # Log the raw response if available on the exception
        if hasattr(e, "text") and e.text:
            log.debug(f"Raw server response from '{host}':\n{e.text}")

        error_message = str(e)
        if "Expecting value" in error_message:
            error_message = f"Could not parse server response from '{host}'. The instance may be offline, misconfigured, or not a Mastodon instance."

        return None, None, None, error_message
    except (RequestException, OSError, ValueError, TypeError) as e:
        # Catch any other potential errors (e.g., network issues not caught by MastodonError)
        log.error(
            f"Unexpected error during app creation for host '{host}': {e}",
            exc_info=True,
        )
        return None, None, None, str(e)
