from __future__ import annotations

from datetime import datetime  # noqa: TCH003 — Pydantic needs this at runtime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field
from typing_extensions import NotRequired, Required, TypedDict

from .._models import ChronaryModel
from .._resource import AsyncAPIResource, SyncAPIResource
from .._paths import path_segment
from ..pagination import AsyncPager, ListResponse, SyncPager, parse_list_response

if TYPE_CHECKING:
    from collections.abc import Sequence

# Sentinel for distinguishing "not passed" from "explicitly passed None"
_UNSET: Any = object()


# ---------------------------------------------------------------------------
# Response model
# ---------------------------------------------------------------------------


EventStatus = Literal["confirmed", "tentative", "cancelled", "hold"]


class Event(ChronaryModel):
    """A calendar event."""

    id: str
    calendar_id: str = Field(alias="calendarId")
    title: str
    description: str | None = None
    start_time: datetime = Field(alias="startTime")
    end_time: datetime = Field(alias="endTime")
    all_day: bool = Field(default=False, alias="allDay")
    status: EventStatus
    source: Literal["internal", "external_ical"] = "internal"
    metadata: dict[str, Any] = Field(default_factory=dict)
    hold_expires_at: datetime | None = Field(default=None, alias="holdExpiresAt")
    hold_priority: int | None = Field(default=None, alias="holdPriority")
    # Reminder offsets in minutes before start_time (e.g. [10, 1440]); max 5 entries,
    # each between 1 and 40320 (28 days). None means "inherit the calendar default";
    # [] means "no reminders". The system default is [10] (10 minutes). Each reminder
    # fires an event.reminder webhook and shows as a VALARM in the iCal feed.
    reminders: list[int] | None = None
    # RFC 5545 RRULE subset (no "RRULE:" prefix) when this event is a recurring
    # series master, e.g. "FREQ=WEEKLY;BYDAY=MO,WE;COUNT=12". None = one-off event.
    recurrence_rule: str | None = Field(default=None, alias="recurrenceRule")
    # ISO 8601 starts of individually cancelled occurrences (EXDATE).
    recurrence_exdates: list[str] = Field(default_factory=list, alias="recurrenceExdates")
    # IANA time zone the series repeats in (e.g. "America/Los_Angeles"): a weekly
    # 16:00 stays 16:00 local across DST changes. None = UTC.
    timezone: str | None = None
    # Present only on expanded instances (expand=True): the id of the recurring
    # series master this instance belongs to.
    recurring_event_id: str | None = Field(default=None, alias="recurringEventId")
    # Present only on expanded instances: the occurrence start this instance
    # was generated for.
    original_start_time: datetime | None = Field(default=None, alias="originalStartTime")
    # Present only on expanded instances: the start as local wall time in the
    # series time zone (UTC when it has none), without offset, e.g.
    # "2026-03-30T09:00:00".
    start_local: str | None = Field(default=None, alias="startLocal")
    # Present only on expanded instances: the UTC offset at start_local, e.g. "-08:00".
    utc_offset: str | None = Field(default=None, alias="utcOffset")
    # Present only on expanded instances: "gap" when the local start did not exist
    # (DST spring-forward) and was moved forward by the gap; otherwise None.
    dst_adjusted: Literal["gap"] | None = Field(default=None, alias="dstAdjusted")
    # Present only on update responses that moved a recurring series (start_time,
    # recurrence_rule or timezone): cancelled occurrences whose local date has no
    # occurrence in the new series. They were removed; re-cancel the right
    # occurrence with delete(occurrence_start=...) if needed. None otherwise.
    dropped_exdates: list[str] | None = Field(default=None, alias="droppedExdates")
    created_at: datetime = Field(alias="createdAt")
    updated_at: datetime = Field(alias="updatedAt")


# ---------------------------------------------------------------------------
# Request param TypedDicts
# ---------------------------------------------------------------------------


class EventCreateParams(TypedDict):
    title: Required[str]
    start_time: Required[str]
    end_time: Required[str]
    description: NotRequired[str]
    all_day: NotRequired[bool]
    status: NotRequired[EventStatus]
    metadata: NotRequired[dict[str, Any]]
    # Reminder offsets in minutes before start_time (e.g. [10, 1440]); max 5 entries,
    # each between 1 and 40320 (28 days). Omit to inherit the calendar default ([10]);
    # pass [] for no reminders.
    reminders: NotRequired[list[int]]
    # RFC 5545 RRULE subset (no "RRULE:" prefix), e.g. "FREQ=WEEKLY;BYDAY=MO,WE;COUNT=12".
    # Not allowed with status='hold'. Free plan: 1 recurring series, and the series
    # must end within 90 days (bounded COUNT/UNTIL required); Developer plan: 50
    # recurring series, Pro plan: 1,000, both with unbounded rules allowed.
    # 400 invalid rule; 403 plan_required; 429 quota.
    recurrence_rule: NotRequired[str]
    # IANA time zone the series repeats in, e.g. "America/Los_Angeles". Omit for UTC.
    timezone: NotRequired[str]
    # Hold-specific fields (required/valid only when status='hold').
    hold_expires_at: NotRequired[str]
    hold_priority: NotRequired[int]


class EventUpdateParams(TypedDict, total=False):
    title: str
    description: str | None
    start_time: str
    end_time: str
    all_day: bool
    # Holds cannot be updated via PATCH — use confirm() or release() instead.
    status: Literal["confirmed", "tentative", "cancelled"]
    metadata: dict[str, Any]
    # Reminder offsets in minutes before start_time (e.g. [10, 1440]); max 5 entries,
    # each between 1 and 40320 (28 days). [] clears reminders.
    reminders: list[int]
    # Full-series edit: replaces the recurrence rule on the whole series.
    # Explicit None clears the rule, converting the series back to a one-off
    # event. Same plan limits as create (Free: 1 series, bounded within 90
    # days; Developer: 50, Pro: 1,000, both allow series with no end date).
    recurrence_rule: str | None
    # IANA time zone the series repeats in; None returns the series to UTC.
    timezone: str | None


class EventListParams(TypedDict, total=False):
    start_after: str
    start_before: str
    status: EventStatus
    source: Literal["internal", "external_ical"]
    limit: int
    offset: int
    # Expand recurring series masters into individual instances. When True the
    # API requires both start_after and start_before, at most 366 days apart.
    expand: bool


# ---------------------------------------------------------------------------
# Sync resource
# ---------------------------------------------------------------------------

_EVENTS_PATH = "/v1/calendars/{calendar_id}/events"
_EVENT_BY_ID_PATH = "/v1/events/{event_id}"
_ORG_EVENTS_PATH = "/v1/events"
_EVENTS_CONFIRM_PATH = "/v1/events/{event_id}/confirm"
_EVENTS_RELEASE_PATH = "/v1/events/{event_id}/release"


class Events(SyncAPIResource):
    """client.events — synchronous CRUD for calendar events."""

    def create(
        self,
        calendar_id: str,
        *,
        title: str,
        start_time: str,
        end_time: str,
        description: str | None = None,
        all_day: bool | None = None,
        status: EventStatus | None = None,
        metadata: dict[str, Any] | None = None,
        reminders: list[int] | None = None,
        recurrence_rule: str | None = None,
        timezone: str | None = None,
        hold_expires_at: str | None = None,
        hold_priority: int | None = None,
        max_retries: int | None = None,
    ) -> Event:
        """Create an event.

        ``recurrence_rule`` (RFC 5545 RRULE subset, no "RRULE:" prefix, e.g.
        ``"FREQ=WEEKLY;BYDAY=MO,WE;COUNT=12"``) makes the event a recurring
        series master. Not allowed with ``status="hold"``. Plan limits: Free —
        1 recurring series and the series must end within 90 days (bounded
        COUNT/UNTIL required); Developer — 50 recurring series, Pro — 1,000,
        and both allow series with no end date.
        Raises 400 for an invalid rule, 403 (plan_required), or 429 (quota).

        ``timezone`` (IANA, e.g. ``"America/Los_Angeles"``) makes the series
        repeat on local wall time: a weekly 16:00 stays 16:00 local across
        daylight-saving changes, and BYDAY, the ``start_time`` match and a
        date-only UNTIL are read in that zone. Omit for UTC.
        """
        path = _EVENTS_PATH.format(calendar_id=path_segment(calendar_id))
        body: dict[str, Any] = {
            "title": title,
            "start_time": start_time,
            "end_time": end_time,
        }
        if description is not None:
            body["description"] = description
        if all_day is not None:
            body["all_day"] = all_day
        if status is not None:
            body["status"] = status
        if metadata is not None:
            body["metadata"] = metadata
        if reminders is not None:
            body["reminders"] = reminders
        if recurrence_rule is not None:
            body["recurrence_rule"] = recurrence_rule
        if timezone is not None:
            body["timezone"] = timezone
        if hold_expires_at is not None:
            body["hold_expires_at"] = hold_expires_at
        if hold_priority is not None:
            body["hold_priority"] = hold_priority
        resp = self._request("POST", path, json=body, max_retries=max_retries)
        return self._build(Event, resp)

    def list(
        self,
        calendar_id: str,
        *,
        start_after: str | None = None,
        start_before: str | None = None,
        status: EventStatus | None = None,
        source: Literal["internal", "external_ical"] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        expand: bool | None = None,
        max_retries: int | None = None,
    ) -> SyncPager[Event]:
        """List events on a calendar.

        ``expand=True`` expands recurring series masters into individual
        instances (each carrying ``recurring_event_id`` and
        ``original_start_time``); the API then requires both ``start_after``
        and ``start_before``, at most 366 days apart.
        """
        path = _EVENTS_PATH.format(calendar_id=path_segment(calendar_id))
        params: dict[str, Any] = {
            "start_after": start_after,
            "start_before": start_before,
            "status": status,
            "source": source,
            "limit": limit,
            "offset": offset,
            # The API expects the literal strings "true"/"false".
            "expand": None if expand is None else ("true" if expand else "false"),
        }
        resp = self._request("GET", path, params=params, max_retries=max_retries)
        raw = resp.json()
        list_resp = ListResponse[Event](
            data=[Event.model_validate(item) for item in raw["data"]],
            total=raw["total"],
            limit=raw["limit"],
            offset=raw["offset"],
        )
        return SyncPager(
            list_resp,
            client=self._client,
            path=path,
            params=params,
            model=Event,
            request_id=resp.headers.get("X-Request-Id"),
        )

    def list_all(
        self,
        *,
        calendar_id: str | Sequence[str] | None = None,
        agent_id: str | None = None,
        start_after: str | None = None,
        start_before: str | None = None,
        status: EventStatus | None = None,
        source: Literal["internal", "external_ical"] | None = None,
        q: str | None = None,
        expand: bool | None = None,
        limit: int | None = None,
        offset: int | None = None,
        cursor: str | None = None,
        max_retries: int | None = None,
    ) -> SyncPager[Event]:
        """List events across all of the organization's calendars (``GET /v1/events``).

        Ordered by start time. An agent-scoped key sees only its agent's
        calendars. ``calendar_id`` accepts one id or a list (at most 50).
        ``q`` searches titles case-insensitively and requires ``start_after``
        and ``start_before`` at most 31 days apart. ``limit`` is at most 100.
        ``cursor`` (a previous page's ``next_cursor``) starts the list there;
        ``auto_paging_iter()`` follows ``next_cursor`` by itself, so it is not
        limited by the API's 10,000-row ``offset`` cap.
        """
        params: dict[str, Any] = {
            # A list goes over the wire as repeated calendar_id parameters.
            "calendar_id": calendar_id,
            "agent_id": agent_id,
            "start_after": start_after,
            "start_before": start_before,
            "status": status,
            "source": source,
            "q": q,
            "limit": limit,
            "offset": offset,
            "cursor": cursor,
            "expand": None if expand is None else ("true" if expand else "false"),
        }
        resp = self._request("GET", _ORG_EVENTS_PATH, params=params, max_retries=max_retries)
        raw = resp.json()
        list_resp = parse_list_response(Event, raw)
        return SyncPager(
            list_resp,
            client=self._client,
            path=_ORG_EVENTS_PATH,
            params=params,
            model=Event,
            request_id=resp.headers.get("X-Request-Id"),
        )

    def get(
        self,
        calendar_id: str,
        event_id: str,
        *,
        max_retries: int | None = None,
    ) -> Event:
        path = f"{_EVENTS_PATH.format(calendar_id=path_segment(calendar_id))}/{path_segment(event_id)}"
        resp = self._request("GET", path, max_retries=max_retries)
        return self._build(Event, resp)

    def update(
        self,
        calendar_id: str,
        event_id: str,
        *,
        title: str | None = None,
        description: str | None = _UNSET,  # type: ignore[assignment]
        start_time: str | None = None,
        end_time: str | None = None,
        all_day: bool | None = None,
        status: Literal["confirmed", "tentative", "cancelled"] | None = None,
        metadata: dict[str, Any] | None = None,
        reminders: list[int] | None = _UNSET,  # type: ignore[assignment]
        recurrence_rule: str | None = _UNSET,  # type: ignore[assignment]
        timezone: str | None = _UNSET,  # type: ignore[assignment]
        max_retries: int | None = None,
    ) -> Event:
        """Update an event.

        ``recurrence_rule`` is a full-series edit: it replaces the rule on the
        whole series. Pass ``None`` explicitly to clear the rule (converting
        the series back to a one-off event); omit it to leave the rule
        unchanged. Same plan limits as :meth:`create`.

        ``timezone`` sets or changes the IANA zone the series repeats in;
        explicit ``None`` returns it to UTC. ``timezone``, ``recurrence_rule``
        and ``start_time`` sent together are validated once, on the merged
        result, so a UTC series can move to local time in one call.

        A change to ``start_time``, ``recurrence_rule`` or ``timezone`` keeps
        each cancelled occurrence on its local date; any that no longer match
        an occurrence are removed and listed in ``Event.dropped_exdates``.
        Clearing the rule still clears them.
        """
        path = f"{_EVENTS_PATH.format(calendar_id=path_segment(calendar_id))}/{path_segment(event_id)}"
        body: dict[str, Any] = {}
        if title is not None:
            body["title"] = title
        if description is not _UNSET:
            body["description"] = description
        if start_time is not None:
            body["start_time"] = start_time
        if end_time is not None:
            body["end_time"] = end_time
        if all_day is not None:
            body["all_day"] = all_day
        if status is not None:
            body["status"] = status
        if metadata is not None:
            body["metadata"] = metadata
        if reminders is not _UNSET:
            body["reminders"] = reminders
        if recurrence_rule is not _UNSET:
            body["recurrence_rule"] = recurrence_rule
        if timezone is not _UNSET:
            body["timezone"] = timezone
        resp = self._request("PATCH", path, json=body, max_retries=max_retries)
        return self._build(Event, resp)

    def delete(
        self,
        calendar_id: str,
        event_id: str,
        *,
        occurrence_start: str | None = None,
        max_retries: int | None = None,
    ) -> Event | None:
        """Delete an event, or cancel one occurrence of a recurring series.

        Without ``occurrence_start`` the event (or the entire series, for a
        recurring master) is deleted and ``None`` is returned. With
        ``occurrence_start`` (ISO datetime of an active occurrence) only that
        occurrence is cancelled and the updated series master ``Event`` is
        returned. Raises 400 if the datetime is not an active occurrence, 409
        if the event is not a recurring series.
        """
        path = f"{_EVENTS_PATH.format(calendar_id=path_segment(calendar_id))}/{path_segment(event_id)}"
        params = {"occurrence_start": occurrence_start}
        resp = self._request("DELETE", path, params=params, max_retries=max_retries)
        if occurrence_start is not None:
            return self._build(Event, resp)
        return None

    def get_by_id(
        self,
        event_id: str,
        *,
        max_retries: int | None = None,
    ) -> Event:
        """Fetch an event by ID alone — the calendar is resolved internally."""
        path = _EVENT_BY_ID_PATH.format(event_id=path_segment(event_id))
        resp = self._request("GET", path, max_retries=max_retries)
        return self._build(Event, resp)

    def update_by_id(
        self,
        event_id: str,
        *,
        title: str | None = None,
        description: str | None = _UNSET,  # type: ignore[assignment]
        start_time: str | None = None,
        end_time: str | None = None,
        all_day: bool | None = None,
        status: Literal["confirmed", "tentative", "cancelled"] | None = None,
        metadata: dict[str, Any] | None = None,
        reminders: list[int] | None = _UNSET,  # type: ignore[assignment]
        recurrence_rule: str | None = _UNSET,  # type: ignore[assignment]
        timezone: str | None = _UNSET,  # type: ignore[assignment]
        max_retries: int | None = None,
    ) -> Event:
        """Update an event by ID alone — the calendar is resolved internally.

        ``recurrence_rule`` is a full-series edit; explicit ``None`` clears the
        rule. ``timezone`` takes explicit ``None`` to return the series to UTC
        — see :meth:`update`.
        """
        path = _EVENT_BY_ID_PATH.format(event_id=path_segment(event_id))
        body: dict[str, Any] = {}
        if title is not None:
            body["title"] = title
        if description is not _UNSET:
            body["description"] = description
        if start_time is not None:
            body["start_time"] = start_time
        if end_time is not None:
            body["end_time"] = end_time
        if all_day is not None:
            body["all_day"] = all_day
        if status is not None:
            body["status"] = status
        if metadata is not None:
            body["metadata"] = metadata
        if reminders is not _UNSET:
            body["reminders"] = reminders
        if recurrence_rule is not _UNSET:
            body["recurrence_rule"] = recurrence_rule
        if timezone is not _UNSET:
            body["timezone"] = timezone
        resp = self._request("PATCH", path, json=body, max_retries=max_retries)
        return self._build(Event, resp)

    def delete_by_id(
        self,
        event_id: str,
        *,
        occurrence_start: str | None = None,
        max_retries: int | None = None,
    ) -> Event | None:
        """Delete an event by ID alone — the calendar is resolved internally.

        With ``occurrence_start`` (ISO datetime), cancels only that occurrence
        of a recurring series and returns the updated master ``Event`` — see
        :meth:`delete`.
        """
        path = _EVENT_BY_ID_PATH.format(event_id=path_segment(event_id))
        params = {"occurrence_start": occurrence_start}
        resp = self._request("DELETE", path, params=params, max_retries=max_retries)
        if occurrence_start is not None:
            return self._build(Event, resp)
        return None

    def confirm(
        self,
        event_id: str,
        *,
        max_retries: int | None = None,
    ) -> Event:
        """Promote a held event (status='hold') to status='confirmed'."""
        path = _EVENTS_CONFIRM_PATH.format(event_id=path_segment(event_id))
        resp = self._request("PUT", path, max_retries=max_retries)
        return self._build(Event, resp)

    def release(
        self,
        event_id: str,
        *,
        max_retries: int | None = None,
    ) -> Event:
        """Manually release a held event before its TTL, freeing the slot."""
        path = _EVENTS_RELEASE_PATH.format(event_id=path_segment(event_id))
        resp = self._request("PUT", path, max_retries=max_retries)
        return self._build(Event, resp)


# ---------------------------------------------------------------------------
# Async resource
# ---------------------------------------------------------------------------


class AsyncEvents(AsyncAPIResource):
    """client.events — asynchronous CRUD for calendar events."""

    async def create(
        self,
        calendar_id: str,
        *,
        title: str,
        start_time: str,
        end_time: str,
        description: str | None = None,
        all_day: bool | None = None,
        status: EventStatus | None = None,
        metadata: dict[str, Any] | None = None,
        reminders: list[int] | None = None,
        recurrence_rule: str | None = None,
        timezone: str | None = None,
        hold_expires_at: str | None = None,
        hold_priority: int | None = None,
        max_retries: int | None = None,
    ) -> Event:
        """Create an event.

        ``recurrence_rule`` (RFC 5545 RRULE subset, no "RRULE:" prefix, e.g.
        ``"FREQ=WEEKLY;BYDAY=MO,WE;COUNT=12"``) makes the event a recurring
        series master. Not allowed with ``status="hold"``. Plan limits: Free —
        1 recurring series and the series must end within 90 days (bounded
        COUNT/UNTIL required); Developer — 50 recurring series, Pro — 1,000,
        and both allow series with no end date.
        Raises 400 for an invalid rule, 403 (plan_required), or 429 (quota).

        ``timezone`` (IANA, e.g. ``"America/Los_Angeles"``) makes the series
        repeat on local wall time: a weekly 16:00 stays 16:00 local across
        daylight-saving changes, and BYDAY, the ``start_time`` match and a
        date-only UNTIL are read in that zone. Omit for UTC.
        """
        path = _EVENTS_PATH.format(calendar_id=path_segment(calendar_id))
        body: dict[str, Any] = {
            "title": title,
            "start_time": start_time,
            "end_time": end_time,
        }
        if description is not None:
            body["description"] = description
        if all_day is not None:
            body["all_day"] = all_day
        if status is not None:
            body["status"] = status
        if metadata is not None:
            body["metadata"] = metadata
        if reminders is not None:
            body["reminders"] = reminders
        if recurrence_rule is not None:
            body["recurrence_rule"] = recurrence_rule
        if timezone is not None:
            body["timezone"] = timezone
        if hold_expires_at is not None:
            body["hold_expires_at"] = hold_expires_at
        if hold_priority is not None:
            body["hold_priority"] = hold_priority
        resp = await self._request("POST", path, json=body, max_retries=max_retries)
        return self._build(Event, resp)

    async def list(
        self,
        calendar_id: str,
        *,
        start_after: str | None = None,
        start_before: str | None = None,
        status: EventStatus | None = None,
        source: Literal["internal", "external_ical"] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        expand: bool | None = None,
        max_retries: int | None = None,
    ) -> AsyncPager[Event]:
        """List events on a calendar.

        ``expand=True`` expands recurring series masters into individual
        instances (each carrying ``recurring_event_id`` and
        ``original_start_time``); the API then requires both ``start_after``
        and ``start_before``, at most 366 days apart.
        """
        path = _EVENTS_PATH.format(calendar_id=path_segment(calendar_id))
        params: dict[str, Any] = {
            "start_after": start_after,
            "start_before": start_before,
            "status": status,
            "source": source,
            "limit": limit,
            "offset": offset,
            # The API expects the literal strings "true"/"false".
            "expand": None if expand is None else ("true" if expand else "false"),
        }
        resp = await self._request("GET", path, params=params, max_retries=max_retries)
        raw = resp.json()
        list_resp = ListResponse[Event](
            data=[Event.model_validate(item) for item in raw["data"]],
            total=raw["total"],
            limit=raw["limit"],
            offset=raw["offset"],
        )
        return AsyncPager(
            list_resp,
            client=self._client,
            path=path,
            params=params,
            model=Event,
            request_id=resp.headers.get("X-Request-Id"),
        )

    async def list_all(
        self,
        *,
        calendar_id: str | Sequence[str] | None = None,
        agent_id: str | None = None,
        start_after: str | None = None,
        start_before: str | None = None,
        status: EventStatus | None = None,
        source: Literal["internal", "external_ical"] | None = None,
        q: str | None = None,
        expand: bool | None = None,
        limit: int | None = None,
        offset: int | None = None,
        cursor: str | None = None,
        max_retries: int | None = None,
    ) -> AsyncPager[Event]:
        """List events across all of the organization's calendars (``GET /v1/events``).

        Ordered by start time. An agent-scoped key sees only its agent's
        calendars. ``calendar_id`` accepts one id or a list (at most 50).
        ``q`` searches titles case-insensitively and requires ``start_after``
        and ``start_before`` at most 31 days apart. ``limit`` is at most 100.
        ``cursor`` (a previous page's ``next_cursor``) starts the list there;
        ``auto_paging_iter()`` follows ``next_cursor`` by itself, so it is not
        limited by the API's 10,000-row ``offset`` cap.
        """
        params: dict[str, Any] = {
            # A list goes over the wire as repeated calendar_id parameters.
            "calendar_id": calendar_id,
            "agent_id": agent_id,
            "start_after": start_after,
            "start_before": start_before,
            "status": status,
            "source": source,
            "q": q,
            "limit": limit,
            "offset": offset,
            "cursor": cursor,
            "expand": None if expand is None else ("true" if expand else "false"),
        }
        resp = await self._request("GET", _ORG_EVENTS_PATH, params=params, max_retries=max_retries)
        raw = resp.json()
        list_resp = parse_list_response(Event, raw)
        return AsyncPager(
            list_resp,
            client=self._client,
            path=_ORG_EVENTS_PATH,
            params=params,
            model=Event,
            request_id=resp.headers.get("X-Request-Id"),
        )

    async def get(
        self,
        calendar_id: str,
        event_id: str,
        *,
        max_retries: int | None = None,
    ) -> Event:
        path = f"{_EVENTS_PATH.format(calendar_id=path_segment(calendar_id))}/{path_segment(event_id)}"
        resp = await self._request("GET", path, max_retries=max_retries)
        return self._build(Event, resp)

    async def update(
        self,
        calendar_id: str,
        event_id: str,
        *,
        title: str | None = None,
        description: str | None = _UNSET,  # type: ignore[assignment]
        start_time: str | None = None,
        end_time: str | None = None,
        all_day: bool | None = None,
        status: Literal["confirmed", "tentative", "cancelled"] | None = None,
        metadata: dict[str, Any] | None = None,
        reminders: list[int] | None = _UNSET,  # type: ignore[assignment]
        recurrence_rule: str | None = _UNSET,  # type: ignore[assignment]
        timezone: str | None = _UNSET,  # type: ignore[assignment]
        max_retries: int | None = None,
    ) -> Event:
        """Update an event.

        ``recurrence_rule`` is a full-series edit: it replaces the rule on the
        whole series. Pass ``None`` explicitly to clear the rule (converting
        the series back to a one-off event); omit it to leave the rule
        unchanged. Same plan limits as :meth:`create`.

        ``timezone`` sets or changes the IANA zone the series repeats in;
        explicit ``None`` returns it to UTC. ``timezone``, ``recurrence_rule``
        and ``start_time`` sent together are validated once, on the merged
        result, so a UTC series can move to local time in one call.

        A change to ``start_time``, ``recurrence_rule`` or ``timezone`` keeps
        each cancelled occurrence on its local date; any that no longer match
        an occurrence are removed and listed in ``Event.dropped_exdates``.
        Clearing the rule still clears them.
        """
        path = f"{_EVENTS_PATH.format(calendar_id=path_segment(calendar_id))}/{path_segment(event_id)}"
        body: dict[str, Any] = {}
        if title is not None:
            body["title"] = title
        if description is not _UNSET:
            body["description"] = description
        if start_time is not None:
            body["start_time"] = start_time
        if end_time is not None:
            body["end_time"] = end_time
        if all_day is not None:
            body["all_day"] = all_day
        if status is not None:
            body["status"] = status
        if metadata is not None:
            body["metadata"] = metadata
        if reminders is not _UNSET:
            body["reminders"] = reminders
        if recurrence_rule is not _UNSET:
            body["recurrence_rule"] = recurrence_rule
        if timezone is not _UNSET:
            body["timezone"] = timezone
        resp = await self._request("PATCH", path, json=body, max_retries=max_retries)
        return self._build(Event, resp)

    async def delete(
        self,
        calendar_id: str,
        event_id: str,
        *,
        occurrence_start: str | None = None,
        max_retries: int | None = None,
    ) -> Event | None:
        """Delete an event, or cancel one occurrence of a recurring series.

        Without ``occurrence_start`` the event (or the entire series, for a
        recurring master) is deleted and ``None`` is returned. With
        ``occurrence_start`` (ISO datetime of an active occurrence) only that
        occurrence is cancelled and the updated series master ``Event`` is
        returned. Raises 400 if the datetime is not an active occurrence, 409
        if the event is not a recurring series.
        """
        path = f"{_EVENTS_PATH.format(calendar_id=path_segment(calendar_id))}/{path_segment(event_id)}"
        params = {"occurrence_start": occurrence_start}
        resp = await self._request("DELETE", path, params=params, max_retries=max_retries)
        if occurrence_start is not None:
            return self._build(Event, resp)
        return None

    async def get_by_id(
        self,
        event_id: str,
        *,
        max_retries: int | None = None,
    ) -> Event:
        """Fetch an event by ID alone — the calendar is resolved internally."""
        path = _EVENT_BY_ID_PATH.format(event_id=path_segment(event_id))
        resp = await self._request("GET", path, max_retries=max_retries)
        return self._build(Event, resp)

    async def update_by_id(
        self,
        event_id: str,
        *,
        title: str | None = None,
        description: str | None = _UNSET,  # type: ignore[assignment]
        start_time: str | None = None,
        end_time: str | None = None,
        all_day: bool | None = None,
        status: Literal["confirmed", "tentative", "cancelled"] | None = None,
        metadata: dict[str, Any] | None = None,
        reminders: list[int] | None = _UNSET,  # type: ignore[assignment]
        recurrence_rule: str | None = _UNSET,  # type: ignore[assignment]
        timezone: str | None = _UNSET,  # type: ignore[assignment]
        max_retries: int | None = None,
    ) -> Event:
        """Update an event by ID alone — the calendar is resolved internally.

        ``recurrence_rule`` is a full-series edit; explicit ``None`` clears the
        rule. ``timezone`` takes explicit ``None`` to return the series to UTC
        — see :meth:`update`.
        """
        path = _EVENT_BY_ID_PATH.format(event_id=path_segment(event_id))
        body: dict[str, Any] = {}
        if title is not None:
            body["title"] = title
        if description is not _UNSET:
            body["description"] = description
        if start_time is not None:
            body["start_time"] = start_time
        if end_time is not None:
            body["end_time"] = end_time
        if all_day is not None:
            body["all_day"] = all_day
        if status is not None:
            body["status"] = status
        if metadata is not None:
            body["metadata"] = metadata
        if reminders is not _UNSET:
            body["reminders"] = reminders
        if recurrence_rule is not _UNSET:
            body["recurrence_rule"] = recurrence_rule
        if timezone is not _UNSET:
            body["timezone"] = timezone
        resp = await self._request("PATCH", path, json=body, max_retries=max_retries)
        return self._build(Event, resp)

    async def delete_by_id(
        self,
        event_id: str,
        *,
        occurrence_start: str | None = None,
        max_retries: int | None = None,
    ) -> Event | None:
        """Delete an event by ID alone — the calendar is resolved internally.

        With ``occurrence_start`` (ISO datetime), cancels only that occurrence
        of a recurring series and returns the updated master ``Event`` — see
        :meth:`delete`.
        """
        path = _EVENT_BY_ID_PATH.format(event_id=path_segment(event_id))
        params = {"occurrence_start": occurrence_start}
        resp = await self._request("DELETE", path, params=params, max_retries=max_retries)
        if occurrence_start is not None:
            return self._build(Event, resp)
        return None

    async def confirm(
        self,
        event_id: str,
        *,
        max_retries: int | None = None,
    ) -> Event:
        """Promote a held event (status='hold') to status='confirmed'."""
        path = _EVENTS_CONFIRM_PATH.format(event_id=path_segment(event_id))
        resp = await self._request("PUT", path, max_retries=max_retries)
        return self._build(Event, resp)

    async def release(
        self,
        event_id: str,
        *,
        max_retries: int | None = None,
    ) -> Event:
        """Manually release a held event before its TTL, freeing the slot."""
        path = _EVENTS_RELEASE_PATH.format(event_id=path_segment(event_id))
        resp = await self._request("PUT", path, max_retries=max_retries)
        return self._build(Event, resp)


# ---------------------------------------------------------------------------
# Sync agent-scoped sub-resource
# ---------------------------------------------------------------------------

_AGENT_EVENTS_PATH = "/v1/agents/{agent_id}/events"


class AgentEvents(SyncAPIResource):
    """client.agents.events — agent-scoped event listing."""

    def list(
        self,
        agent_id: str,
        *,
        start_after: str | None = None,
        start_before: str | None = None,
        status: EventStatus | None = None,
        source: Literal["internal", "external_ical"] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        expand: bool | None = None,
        max_retries: int | None = None,
    ) -> SyncPager[Event]:
        """List events across an agent's calendars.

        ``expand=True`` expands recurring series masters into individual
        instances; the API then requires both ``start_after`` and
        ``start_before``, at most 366 days apart.
        """
        path = _AGENT_EVENTS_PATH.format(agent_id=path_segment(agent_id))
        params: dict[str, Any] = {
            "start_after": start_after,
            "start_before": start_before,
            "status": status,
            "source": source,
            "limit": limit,
            "offset": offset,
            # The API expects the literal strings "true"/"false".
            "expand": None if expand is None else ("true" if expand else "false"),
        }
        resp = self._request("GET", path, params=params, max_retries=max_retries)
        raw = resp.json()
        list_resp = ListResponse[Event](
            data=[Event.model_validate(item) for item in raw["data"]],
            total=raw["total"],
            limit=raw["limit"],
            offset=raw["offset"],
        )
        return SyncPager(
            list_resp,
            client=self._client,
            path=path,
            params=params,
            model=Event,
            request_id=resp.headers.get("X-Request-Id"),
        )


# ---------------------------------------------------------------------------
# Async agent-scoped sub-resource
# ---------------------------------------------------------------------------


class AsyncAgentEvents(AsyncAPIResource):
    """client.agents.events — async agent-scoped event listing."""

    async def list(
        self,
        agent_id: str,
        *,
        start_after: str | None = None,
        start_before: str | None = None,
        status: EventStatus | None = None,
        source: Literal["internal", "external_ical"] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        expand: bool | None = None,
        max_retries: int | None = None,
    ) -> AsyncPager[Event]:
        """List events across an agent's calendars.

        ``expand=True`` expands recurring series masters into individual
        instances; the API then requires both ``start_after`` and
        ``start_before``, at most 366 days apart.
        """
        path = _AGENT_EVENTS_PATH.format(agent_id=path_segment(agent_id))
        params: dict[str, Any] = {
            "start_after": start_after,
            "start_before": start_before,
            "status": status,
            "source": source,
            "limit": limit,
            "offset": offset,
            # The API expects the literal strings "true"/"false".
            "expand": None if expand is None else ("true" if expand else "false"),
        }
        resp = await self._request("GET", path, params=params, max_retries=max_retries)
        raw = resp.json()
        list_resp = ListResponse[Event](
            data=[Event.model_validate(item) for item in raw["data"]],
            total=raw["total"],
            limit=raw["limit"],
            offset=raw["offset"],
        )
        return AsyncPager(
            list_resp,
            client=self._client,
            path=path,
            params=params,
            model=Event,
            request_id=resp.headers.get("X-Request-Id"),
        )
