"""Show scheduler — Sprint 3, "The show runs itself".

Calendar-based scheduling for shows: dates, start/stop times,
sunset-relative triggers, recurring weekday rules, per-day
overrides and holiday blackout dates. One versioned JSON store
(``data/schedule.json``)::

    {"version": 1,
     "config": {"latitude": 39.13235, "longitude": -77.70795,
                "timezone": "America/New_York"},
     "disarmed": false,
     "manual_hold_until": null,
     "entries": [
        {"id": "sched-xxxxxxxx", "name": "December evenings",
         "enabled": true, "show_id": "show-xxxxxxxx",
         "start": {"type": "sunset", "offset_min": -30},
         "stop": {"type": "time", "time": "23:00", "offset_min": 0},
         "days": "all", "date_from": "2026-12-01",
         "date_to": "2026-12-31",
         "overrides": [{"date": "2026-12-24", "action": "skip"}],
         "blackout_dates": ["2026-12-25"],
         "created": "...", "updated": "..."}]}

An entry's ``start`` / ``stop`` is a *time spec*: ``{"type":
"time", "time": "HH:MM", "offset_min": int}`` or ``{"type":
"sunset", "offset_min": int}``. ``offset_min`` shifts the
resolved time for both kinds (sunset -30 = thirty minutes before
sunset). A stop at or before its start rolls to the next day, so
overnight windows (22:00 -> 02:00) work.

``days`` is a list of weekday numbers (Mon=0 .. Sun=6) or
``"all"``. ``date_from`` / ``date_to`` are inclusive YYYY-MM-DD
bounds. ``overrides`` are per-date instructions that beat the
weekday rule: ``"skip"`` (no run that day), ``"start"`` (run that
day even if the weekday does not match), ``"stop"`` (do not start,
but still stop the show at the stop time that day — a manual
start does not cancel a scheduled stop). ``blackout_dates`` are
dates the entry never runs on; a blackout beats an override.

Sunset is computed with the NOAA solar algorithm (pure stdlib,
no new dependency) from the config latitude/longitude, then
converted to the config timezone.

:class:`Scheduler` drives the schedule. It takes three callbacks
injected by ``bridge.py`` — ``start_show_fn(show_id) -> bool``,
``stop_show_fn()`` and ``is_show_running_fn() -> bool`` — plus a
``tick(now)`` method that evaluates what is due at ``now`` and
returns the list of actions it took. A background thread
(:meth:`Scheduler.start` / :meth:`Scheduler.stop`) ticks every
30 seconds. With no entries configured the scheduler is a no-op.

Safety rules, in one place:

* ``disarmed`` (set by the emergency stop, cleared by
  :meth:`Scheduler.enable`) suppresses ALL scheduled starts
  until cleared.
* A manual stop (:meth:`Scheduler.manual_stop`, called by the
  bridge's stop routes) records ``manual_hold_until`` — the next
  scheduled start — and suppresses scheduler starts until then,
  so the scheduler never restarts a show the user just stopped.
* A manual start does not cancel the next scheduled stop: a stop
  event fires at the scheduled stop time even when the running
  show was started by hand.
* A start that fails (unknown show id, engine error) is not
  retried every tick for the rest of the window.
"""

import datetime
import json
import math
import os
import re
import threading
import time
import uuid

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9
    ZoneInfo = None

CURRENT_VERSION = 1
TICK_INTERVAL_SECONDS = 30
SCAN_DAYS_AHEAD = 366

DEFAULT_CONFIG = {
    "latitude": 39.13235,
    "longitude": -77.70795,
    "timezone": "America/New_York",
}

_HHMM = re.compile(r"^(\d{1,2}):(\d{2})$")
WEEKDAYS_ALL = [0, 1, 2, 3, 4, 5, 6]
OVERRIDE_ACTIONS = ("skip", "start", "stop")


def _now_iso():
    return datetime.datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# timezone
# ---------------------------------------------------------------------------

def get_tzinfo(name):
    """tzinfo for ``name``.

    ``zoneinfo`` first; if the zone database is missing (a slim
    container without tzdata) fall back to the process local zone
    (the ``TZ`` environment variable), and finally UTC. A wrong
    fallback shifts sunset triggers by the offset error, so the
    chain is worth spelling out rather than failing silently.
    """
    if ZoneInfo is not None and name:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    try:
        local = datetime.datetime.now().astimezone().tzinfo
        if local is not None:
            return local
    except Exception:
        pass
    return datetime.timezone.utc


# ---------------------------------------------------------------------------
# solar maths (NOAA solar calculator algorithm)
# ---------------------------------------------------------------------------

def _julian_day(year, month, day):
    """Julian day number at 0h UT for a calendar date."""
    if month <= 2:
        year -= 1
        month += 12
    a = math.floor(year / 100)
    b = 2 - a + math.floor(a / 4)
    return (math.floor(365.25 * (year + 4716))
            + math.floor(30.6001 * (month + 1))
            + day + b - 1524.5)


def _julian_century(julian_day):
    return (julian_day - 2451545.0) / 36525.0


def _geom_mean_long_sun(t):
    return (280.46646 + t * (36000.76983 + t * 0.0003032)) % 360


def _geom_mean_anom_sun(t):
    return 357.52911 + t * (35999.05029 - 0.0001537 * t)


def _eccent_earth_orbit(t):
    return 0.016708634 - t * (0.000042037 + 0.0000001267 * t)


def _sun_eq_of_ctr(t):
    m = math.radians(_geom_mean_anom_sun(t))
    return (math.sin(m) * (1.914602 - t * (0.004817 + 0.000014 * t))
            + math.sin(2 * m) * (0.019993 - 0.000101 * t)
            + math.sin(3 * m) * 0.000289)


def _sun_true_long(t):
    return _geom_mean_long_sun(t) + _sun_eq_of_ctr(t)


def _sun_app_long(t):
    return _sun_true_long(t) - 0.00569 - 0.00478 * math.sin(
        math.radians(125.04 - 1934.136 * t))


def _mean_obliq_ecliptic(t):
    return 23 + (26 + ((21.448 - t * (46.815 + t * (0.00059 - t * 0.001813)))
                       / 60)) / 60


def _obliq_corr(t):
    return _mean_obliq_ecliptic(t) + 0.00256 * math.cos(
        math.radians(125.04 - 1934.136 * t))


def _sun_declination(t):
    e = math.radians(_obliq_corr(t))
    lam = math.radians(_sun_app_long(t))
    return math.degrees(math.asin(math.sin(e) * math.sin(lam)))


def _var_y(t):
    return math.tan(math.radians(_obliq_corr(t) / 2)) ** 2


def _eq_of_time(t):
    """Equation of time, in minutes."""
    l0 = math.radians(_geom_mean_long_sun(t))
    m = math.radians(_geom_mean_anom_sun(t))
    e = _eccent_earth_orbit(t)
    y = _var_y(t)
    eq = (y * math.sin(2 * l0) - 2 * e * math.sin(m)
          + 4 * e * y * math.sin(m) * math.cos(2 * l0)
          - 0.5 * y * y * math.sin(4 * l0)
          - 1.25 * e * e * math.sin(2 * m))
    return math.degrees(eq) * 4


def _hour_angle_sunrise(latitude, declination):
    """Hour angle at sunrise/sunset, in degrees.

    None when the sun never rises or never sets that day (polar
    day / polar night) — the caller treats that as "no sun event".
    """
    lat = math.radians(latitude)
    dec = math.radians(declination)
    cos_ha = ((math.cos(math.radians(90.833))
               - math.sin(lat) * math.sin(dec))
              / (math.cos(lat) * math.cos(dec)))
    if cos_ha > 1 or cos_ha < -1:
        return None
    return math.degrees(math.acos(cos_ha))


def sun_times_utc(date, latitude, longitude):
    """(sunrise, sunset) as aware UTC datetimes for ``date``.

    Either element is None when the sun does not rise/set that
    day. Times are for the UTC calendar date given, so callers
    converting to a local date must check neighbouring UTC dates
    (see :func:`sun_time`).
    """
    t = _julian_century(_julian_day(date.year, date.month, date.day))
    eqtime = _eq_of_time(t)
    decl = _sun_declination(t)
    ha = _hour_angle_sunrise(latitude, decl)
    if ha is None:
        return None, None
    solar_noon = (720.0 - 4.0 * longitude - eqtime) / 1440.0
    sunrise = solar_noon - ha * 4.0 / 1440.0
    sunset = solar_noon + ha * 4.0 / 1440.0
    base = datetime.datetime(date.year, date.month, date.day,
                             tzinfo=datetime.timezone.utc)
    return (base + datetime.timedelta(days=sunrise),
            base + datetime.timedelta(days=sunset))


def sun_time(kind, local_date, latitude, longitude, tz):
    """Sunrise/sunset as an aware datetime in ``tz`` on ``local_date``.

    ``kind`` is ``"sunrise"`` or ``"sunset"``. Returns None when
    the sun does not rise/set that day.
    """
    if kind not in ("sunrise", "sunset"):
        raise ValueError("kind must be sunrise or sunset")
    for delta in (-1, 0, 1):
        d = local_date + datetime.timedelta(days=delta)
        rise_utc, set_utc = sun_times_utc(d, latitude, longitude)
        dt = set_utc if kind == "sunset" else rise_utc
        if dt is None:
            continue
        local = dt.astimezone(tz)
        if local.date() == local_date:
            return local
    return None


# ---------------------------------------------------------------------------
# validation (raises ValueError with a clear message)
# ---------------------------------------------------------------------------

def _parse_hhmm(value, field):
    if not isinstance(value, str):
        raise ValueError("%s must be a HH:MM string" % field)
    m = _HHMM.match(value.strip())
    if not m:
        raise ValueError("%s must be a HH:MM time, got %r"
                         % (field, value))
    hour, minute = int(m.group(1)), int(m.group(2))
    if hour > 23 or minute > 59:
        raise ValueError("%s must be a HH:MM time, got %r"
                         % (field, value))
    return hour, minute


def _parse_date(value, field):
    if not isinstance(value, str):
        raise ValueError("%s must be a YYYY-MM-DD string" % field)
    try:
        return datetime.date.fromisoformat(value.strip())
    except ValueError:
        raise ValueError("%s must be a YYYY-MM-DD date, got %r"
                         % (field, value))


def _as_int(value, field, lo=None, hi=None):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("%s must be an integer" % field)
    if lo is not None and value < lo:
        raise ValueError("%s must be >= %d" % (field, lo))
    if hi is not None and value > hi:
        raise ValueError("%s must be <= %d" % (field, hi))
    return value


def validate_time_spec(spec, field="start"):
    """Validate (and normalise) one start/stop time spec.

    Returns ``{"type": "time"|"sunset", "time": "HH:MM"|None,
    "offset_min": int}``. ``offset_min`` shifts the resolved time
    for both kinds; for a "time" spec the time itself is required.
    """
    if not isinstance(spec, dict):
        raise ValueError("%s must be an object" % field)
    kind = spec.get("type")
    if kind not in ("time", "sunset"):
        raise ValueError('%s.type must be "time" or "sunset"' % field)
    offset = spec.get("offset_min", 0)
    if offset is None:
        offset = 0
    offset = _as_int(offset, "%s.offset_min" % field, -720, 720)
    if kind == "time":
        hour, minute = _parse_hhmm(spec.get("time"), "%s.time" % field)
        return {"type": "time",
                "time": "%02d:%02d" % (hour, minute),
                "offset_min": offset}
    return {"type": "sunset", "time": None, "offset_min": offset}


def validate_config(config):
    """Validate (and normalise) a config dict.

    Returns ``{"latitude": float, "longitude": float, "timezone":
    str}``. The timezone is checked only for being a non-empty
    string — :func:`get_tzinfo` falls back gracefully at runtime
    if the zone database is missing, so validation must not fail
    a good name for a missing database.
    """
    if not isinstance(config, dict):
        raise ValueError("config must be an object")
    cleaned = {}
    for field, lo, hi in (("latitude", -90, 90),
                          ("longitude", -180, 180)):
        value = config.get(field)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("config.%s must be a number" % field)
        value = float(value)
        if not lo <= value <= hi:
            raise ValueError("config.%s must be between %s and %s"
                             % (field, lo, hi))
        cleaned[field] = value
    tz = config.get("timezone")
    if not isinstance(tz, str) or not tz.strip():
        raise ValueError("config.timezone must be a non-empty string")
    cleaned["timezone"] = tz.strip()
    return cleaned


def validate_entry(data, partial=False):
    """Validate (and normalise) a schedule entry.

    Returns the cleaned entry dict. Raises ValueError on the first
    problem, with a message naming the field. ``partial`` allows
    PATCH-style updates with only some fields present.
    """
    if not isinstance(data, dict):
        raise ValueError("schedule entry must be an object")
    cleaned = {}
    if not partial or "name" in data:
        name = data.get("name")
        name = name.strip() if isinstance(name, str) else ""
        if not name:
            raise ValueError("name required")
        cleaned["name"] = name
    if "enabled" in data:
        cleaned["enabled"] = bool(data.get("enabled"))
    if not partial or "show_id" in data:
        show_id = data.get("show_id")
        show_id = show_id.strip() if isinstance(show_id, str) else ""
        if not show_id:
            raise ValueError("show_id required")
        cleaned["show_id"] = show_id
    if not partial or "start" in data:
        if "start" not in data:
            raise ValueError("start required")
        cleaned["start"] = validate_time_spec(data["start"], "start")
    if not partial or "stop" in data:
        if "stop" not in data:
            raise ValueError("stop required")
        cleaned["stop"] = validate_time_spec(data["stop"], "stop")
    if "days" in data:
        days = data.get("days")
        if days == "all":
            cleaned["days"] = list(WEEKDAYS_ALL)
        elif (isinstance(days, list) and days
              and all(isinstance(d, int) and not isinstance(d, bool)
                      and 0 <= d <= 6 for d in days)):
            cleaned["days"] = sorted(set(days))
        else:
            raise ValueError('days must be "all" or a list of weekday '
                             "numbers 0-6 (Mon=0)")
    for field in ("date_from", "date_to"):
        if field in data:
            value = data.get(field)
            cleaned[field] = (None if value is None
                              else _parse_date(value, field).isoformat())
    if (cleaned.get("date_from") and cleaned.get("date_to")
            and cleaned["date_from"] > cleaned["date_to"]):
        raise ValueError("date_from must not be after date_to")
    if "overrides" in data:
        overrides = data.get("overrides")
        if overrides is None:
            overrides = []
        if not isinstance(overrides, list):
            raise ValueError("overrides must be a list")
        by_date = {}
        for i, o in enumerate(overrides):
            if not isinstance(o, dict):
                raise ValueError("overrides[%d] must be an object" % i)
            day = _parse_date(o.get("date"),
                              "overrides[%d].date" % i).isoformat()
            action = o.get("action")
            if action not in OVERRIDE_ACTIONS:
                raise ValueError(
                    "overrides[%d].action must be one of %s"
                    % (i, ", ".join(OVERRIDE_ACTIONS)))
            by_date[day] = action  # last override for a date wins
        cleaned["overrides"] = [{"date": d, "action": a}
                                for d, a in sorted(by_date.items())]
    if "blackout_dates" in data:
        blackout = data.get("blackout_dates")
        if blackout is None:
            blackout = []
        if not isinstance(blackout, list) or \
                any(not isinstance(v, str) for v in blackout):
            raise ValueError("blackout_dates must be a list of "
                             "YYYY-MM-DD strings")
        cleaned["blackout_dates"] = sorted(
            {_parse_date(v, "blackout_dates").isoformat()
             for v in blackout})
    if not partial:
        cleaned.setdefault("enabled", True)
        cleaned.setdefault("days", list(WEEKDAYS_ALL))
        cleaned.setdefault("date_from", None)
        cleaned.setdefault("date_to", None)
        cleaned.setdefault("overrides", [])
        cleaned.setdefault("blackout_dates", [])
    return cleaned


# ---------------------------------------------------------------------------
# entry windows
# ---------------------------------------------------------------------------

def _entry_runs_on_date(entry, local_date):
    """(runs, override_action) for one entry on one local date.

    Precedence: blackout beats everything, then the override for
    the date, then the date range, then the weekday rule.
    Overrides bypass the weekday rule only — the date range and
    blackout list still apply.
    """
    date_s = local_date.isoformat()
    if date_s in (entry.get("blackout_dates") or []):
        return False, None
    if entry.get("date_from") and date_s < entry["date_from"]:
        return False, None
    if entry.get("date_to") and date_s > entry["date_to"]:
        return False, None
    override = next((o for o in entry.get("overrides") or []
                     if o.get("date") == date_s), None)
    action = override.get("action") if override else None
    if action == "skip":
        return False, "skip"
    if action == "start":
        return True, "start"
    if action == "stop":
        return False, "stop"
    days = entry.get("days")
    if days == "all" or days is None:
        days = WEEKDAYS_ALL
    if local_date.weekday() not in days:
        return False, None
    return True, None


def _resolve_time_spec(spec, local_date, latitude, longitude, tz):
    """Aware datetime for one time spec on ``local_date``.

    Returns None when a sunset spec has no sunset that day (polar
    day/night).
    """
    if spec["type"] == "sunset":
        base = sun_time("sunset", local_date, latitude, longitude, tz)
        if base is None:
            return None
    else:
        hour, minute = _parse_hhmm(spec["time"], "time")
        base = datetime.datetime.combine(
            local_date, datetime.time(hour, minute), tzinfo=tz)
    return base + datetime.timedelta(minutes=spec.get("offset_min") or 0)


def entry_window(entry, local_date, latitude, longitude, tz):
    """(start, stop) aware datetimes for ``entry`` on ``local_date``.

    None when the entry does not run that date. A stop at or
    before its start rolls to the next day (overnight window).
    """
    runs, _action = _entry_runs_on_date(entry, local_date)
    if not runs:
        return None
    start = _resolve_time_spec(entry["start"], local_date,
                               latitude, longitude, tz)
    stop = _resolve_time_spec(entry["stop"], local_date,
                              latitude, longitude, tz)
    if start is None or stop is None:
        return None
    if stop <= start:
        stop += datetime.timedelta(days=1)
    return start, stop


def entry_stop_event(entry, local_date, latitude, longitude, tz):
    """Stop datetime for ``entry`` on ``local_date``, or None.

    Fires on dates the entry runs, and on dates with an override
    action of ``"stop"`` (stop without starting). Blackout, skip
    and out-of-range dates have no stop event.
    """
    runs, action = _entry_runs_on_date(entry, local_date)
    if not runs and action != "stop":
        return None
    start = _resolve_time_spec(entry["start"], local_date,
                               latitude, longitude, tz)
    stop = _resolve_time_spec(entry["stop"], local_date,
                              latitude, longitude, tz)
    if start is None or stop is None:
        return None
    if stop <= start:
        stop += datetime.timedelta(days=1)
    return stop


# ---------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------

class ScheduleStore:
    """Atomic JSON store for the schedule (``data/schedule.json``).

    Mirrors :class:`presets.PresetsStore` conventions: atomic
    tmp + ``os.replace`` saves, ``load_errors`` records a corrupt
    file instead of dropping the store silently. Validation errors
    from :func:`validate_entry` / :func:`validate_config` are
    returned as ``(None, error)`` tuples here; the module-level
    validators themselves raise ValueError.
    """

    def __init__(self, path):
        self.path = path
        # RLock, not Lock: save() is called with the lock held (create /
        # update / set_disarmed / set_manual_hold_until), and save()
        # calls to_dict() which calls list_entries() — both re-acquire.
        # A plain Lock deadlocks on the first write.
        self._lock = threading.RLock()
        self._entries = {}
        self._config = dict(DEFAULT_CONFIG)
        self._disarmed = False
        self._manual_hold_until = None
        self.load_errors = []
        self.load()

    def load(self):
        self._entries = {}
        self._config = dict(DEFAULT_CONFIG)
        self._disarmed = False
        self._manual_hold_until = None
        self.load_errors = []
        try:
            if os.path.exists(self.path):
                with open(self.path) as f:
                    data = json.load(f)
                if not isinstance(data, dict):
                    raise ValueError("schedule file is not an object")
                version = data.get("version", 0)
                if isinstance(version, int) and not isinstance(version, bool) \
                        and version > CURRENT_VERSION:
                    raise ValueError(
                        "unsupported schedule version %s" % (version,))
                try:
                    self._config = validate_config(
                        data.get("config") or {})
                except ValueError as e:
                    self.load_errors.append("config: %s" % e)
                    self._config = dict(DEFAULT_CONFIG)
                items = data.get("entries", [])
                if not isinstance(items, list):
                    raise ValueError("entries must be a list")
                for item in items:
                    if not isinstance(item, dict) or not item.get("id"):
                        self.load_errors.append(
                            "entry without id skipped: %r" % (item,))
                        continue
                    try:
                        cleaned = validate_entry(item)
                    except ValueError as e:
                        self.load_errors.append(
                            "entry %s: %s" % (item.get("id"), e))
                        continue
                    entry = dict(cleaned)
                    entry["id"] = item["id"]
                    entry["created"] = item.get("created") or _now_iso()
                    entry["updated"] = item.get("updated") or entry["created"]
                    self._entries[entry["id"]] = entry
                self._disarmed = bool(data.get("disarmed", False))
                hold = data.get("manual_hold_until")
                self._manual_hold_until = hold if isinstance(hold, str) \
                    else None
        except Exception as e:  # noqa: BLE001 - corrupt file: start empty
            self._entries = {}
            self._config = dict(DEFAULT_CONFIG)
            self._disarmed = False
            self._manual_hold_until = None
            self.load_errors.append("cannot load %s: %s" % (self.path, e))

    def save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.to_dict(), f, indent=2)
        os.replace(tmp, self.path)

    def to_dict(self):
        with self._lock:
            return {
                "version": CURRENT_VERSION,
                "config": dict(self._config),
                "disarmed": self._disarmed,
                "manual_hold_until": self._manual_hold_until,
                "entries": self.list_entries(),
            }

    # -- config / flags -------------------------------------------------
    @property
    def config(self):
        with self._lock:
            return dict(self._config)

    def update_config(self, config):
        """Merge ``config`` over the stored config (ValueError on bad)."""
        with self._lock:
            merged = dict(self._config)
            merged.update(config or {})
            self._config = validate_config(merged)
            self.save()
            return dict(self._config)

    @property
    def disarmed(self):
        with self._lock:
            return self._disarmed

    def set_disarmed(self, disarmed):
        with self._lock:
            disarmed = bool(disarmed)
            if disarmed == self._disarmed:
                return  # no change: no rewrite (stop routes call this often)
            self._disarmed = disarmed
            self.save()

    @property
    def manual_hold_until(self):
        with self._lock:
            return self._manual_hold_until

    def set_manual_hold_until(self, when):
        """Record the hold as an ISO datetime string (or None).

        ``when`` may be an aware/naive datetime (naive is read in
        the config timezone) or an ISO string.
        """
        with self._lock:
            if when is None:
                new = None
            elif isinstance(when, datetime.datetime):
                if when.tzinfo is None:
                    when = when.replace(
                        tzinfo=get_tzinfo(self._config.get("timezone")))
                new = when.isoformat()
            elif isinstance(when, str):
                new = when
            else:
                raise ValueError("manual_hold_until must be a datetime, "
                                 "an ISO string, or null")
            if new == self._manual_hold_until:
                return  # no change: no rewrite
            self._manual_hold_until = new
            self.save()

    def clear_hold(self):
        self.set_manual_hold_until(None)

    # -- entries ---------------------------------------------------------
    def list_entries(self):
        with self._lock:
            out = list(self._entries.values())
        out.sort(key=lambda e: (e.get("name") or "").lower())
        return out

    def get_entry(self, entry_id):
        with self._lock:
            entry = self._entries.get(entry_id)
            return dict(entry) if entry else None

    def create_entry(self, data):
        try:
            cleaned = validate_entry(data)
        except ValueError as e:
            return None, str(e)
        now = _now_iso()
        entry = {
            "id": "sched-" + uuid.uuid4().hex[:8],
            "name": cleaned["name"],
            "enabled": cleaned.get("enabled", True),
            "show_id": cleaned["show_id"],
            "start": cleaned["start"],
            "stop": cleaned["stop"],
            "days": cleaned.get("days", list(WEEKDAYS_ALL)),
            "date_from": cleaned.get("date_from"),
            "date_to": cleaned.get("date_to"),
            "overrides": cleaned.get("overrides", []),
            "blackout_dates": cleaned.get("blackout_dates", []),
            "created": now,
            "updated": now,
        }
        with self._lock:
            self._entries[entry["id"]] = entry
            self.save()
        return entry, None

    def update_entry(self, entry_id, data):
        try:
            cleaned = validate_entry(data, partial=True)
        except ValueError as e:
            return None, str(e)
        with self._lock:
            entry = self._entries.get(entry_id)
            if not entry:
                return None, "unknown entry"
            # Re-validate the merged document: a partial change
            # (a shorter stop, a new date range) must still leave a
            # runnable entry.
            merged = dict(entry)
            merged.update(cleaned)
            try:
                validate_entry(merged)
            except ValueError as e:
                return None, str(e)
            entry.update(cleaned)
            entry["updated"] = _now_iso()
            self.save()
            return dict(entry), None

    def delete_entry(self, entry_id):
        with self._lock:
            if entry_id not in self._entries:
                return False
            del self._entries[entry_id]
            self.save()
            return True


# ---------------------------------------------------------------------------
# scheduler
# ---------------------------------------------------------------------------

class Scheduler:
    """Evaluates schedule entries and starts/stops shows.

    ``start_show_fn(show_id)`` must return True when the show
    started (False when it could not — unknown show, engine
    error — so the tick does not retry it all window long).
    ``stop_show_fn()`` and ``is_show_running_fn()`` are best
    effort; a callback that raises is treated as "not running" /
    "stop failed" and never kills the tick thread.
    """

    def __init__(self, store, start_show_fn, stop_show_fn,
                 is_show_running_fn, now_fn=None):
        self._store = store
        self._start_show = start_show_fn
        self._stop_show = stop_show_fn
        self._is_running = is_show_running_fn
        self._now_fn = now_fn
        self._lock = threading.Lock()
        self._thread = None
        self._stop_evt = threading.Event()
        self._last_tick = None
        self._started = None  # {"entry_id", "window_start"} or None
        self._failed_starts = set()  # (entry_id, window_start_iso)

    # -- helpers ---------------------------------------------------------
    @property
    def store(self):
        return self._store

    def _tz(self):
        return get_tzinfo(self._store.config.get("timezone"))

    def _now(self, now=None):
        if now is None:
            now = self._now_fn() if self._now_fn else \
                datetime.datetime.now(self._tz())
        if now.tzinfo is None:
            now = now.replace(tzinfo=self._tz())
        return now.astimezone(self._tz())

    def _cfg(self):
        cfg = self._store.config
        return cfg["latitude"], cfg["longitude"], self._tz()

    def _enabled_entries(self):
        return [e for e in self._store.list_entries()
                if e.get("enabled", True)]

    def _current_window(self, entry, now):
        """The window containing ``now`` for ``entry``, or None.

        Checks today's and yesterday's dates so overnight windows
        (start yesterday, stop today) are found.
        """
        lat, lon, tz = self._cfg()
        for d in (now.date() - datetime.timedelta(days=1), now.date()):
            window = entry_window(entry, d, lat, lon, tz)
            if window and window[0] <= now < window[1]:
                return window
        return None

    # -- queries ---------------------------------------------------------
    def active_entry(self, now=None):
        """The enabled entry whose window contains ``now``, or None.

        First entry in list order wins when windows overlap.
        """
        now = self._now(now)
        for entry in self._enabled_entries():
            if self._current_window(entry, now) is not None:
                return entry
        return None

    def _scan_events(self, now, days_ahead=SCAN_DAYS_AHEAD):
        """(datetime, action, entry) events after ``now``, earliest first.

        Both start and stop events; a stop event also exists for an
        override-"stop" date (stop without a start).
        """
        lat, lon, tz = self._cfg()
        base_date = now.date()
        events = []
        for offset in range(days_ahead + 1):
            d = base_date + datetime.timedelta(days=offset)
            for entry in self._enabled_entries():
                window = entry_window(entry, d, lat, lon, tz)
                if window:
                    if window[0] > now:
                        events.append((window[0], "start", entry))
                    if window[1] > now:
                        events.append((window[1], "stop", entry))
                else:
                    stop = entry_stop_event(entry, d, lat, lon, tz)
                    if stop and stop > now:
                        events.append((stop, "stop", entry))
        events.sort(key=lambda e: e[0])
        return events

    def next_run(self, now=None):
        """Next scheduled event, or None when nothing is scheduled.

        ``{"entry_id", "entry_name", "show_id", "action":
        "start"|"stop", "at": ISO datetime}``.
        """
        now = self._now(now)
        events = self._scan_events(now)
        if not events:
            return None
        dt, action, entry = events[0]
        return {"entry_id": entry["id"],
                "entry_name": entry.get("name"),
                "show_id": entry.get("show_id"),
                "action": action,
                "at": dt.isoformat()}

    def next_start(self, now=None):
        """Next scheduled start event, or None."""
        now = self._now(now)
        for dt, action, entry in self._scan_events(now):
            if action == "start":
                return {"entry_id": entry["id"],
                        "entry_name": entry.get("name"),
                        "show_id": entry.get("show_id"),
                        "action": "start",
                        "at": dt.isoformat()}
        return None

    def next_stop(self, now=None):
        """Next scheduled stop event, or None."""
        now = self._now(now)
        for dt, action, entry in self._scan_events(now):
            if action == "stop":
                return {"entry_id": entry["id"],
                        "entry_name": entry.get("name"),
                        "show_id": entry.get("show_id"),
                        "action": "stop",
                        "at": dt.isoformat()}
        return None

    # -- flags -----------------------------------------------------------
    def set_disarmed(self, disarmed):
        self._store.set_disarmed(bool(disarmed))

    def enable(self):
        """Clear the emergency disarm AND any manual hold."""
        self._store.set_disarmed(False)
        self._store.clear_hold()

    def disable(self):
        """Disarm: suppress ALL scheduled starts until :meth:`enable`."""
        self._store.set_disarmed(True)

    def manual_stop(self, now=None):
        """Record a manual hold until the next scheduled start.

        Called by the bridge's stop routes after the show has been
        stopped. Returns the hold (ISO string) or None when no
        start is scheduled — with nothing scheduled there is
        nothing to suppress, so no hold is needed.
        """
        now = self._now(now)
        nxt = self.next_start(now)
        self._store.set_manual_hold_until(nxt["at"] if nxt else None)
        with self._lock:
            self._started = None
        return self._store.manual_hold_until

    # -- tick ------------------------------------------------------------
    def tick(self, now=None):
        """Evaluate entries due at ``now``; return actions taken.

        Each action is ``{"action": "start"|"stop", "entry_id",
        "show_id", ...}``. A disarmed scheduler takes no action.
        Never raises: a failing callback is treated as a failed
        start/stop and the tick carries on.
        """
        now = self._now(now)
        actions = []
        if self._store.disarmed:
            self._last_tick = now
            return actions
        # A hold expires the moment the next scheduled start arrives.
        hold = self._store.manual_hold_until
        if hold:
            try:
                hold_dt = datetime.datetime.fromisoformat(hold)
            except ValueError:
                hold_dt = None
            if hold_dt is not None:
                if hold_dt.tzinfo is None:
                    hold_dt = hold_dt.replace(tzinfo=self._tz())
                if now >= hold_dt:
                    self._store.clear_hold()
                    hold = None
        held = bool(self._store.manual_hold_until)
        lat, lon, tz = self._cfg()
        entries = self._enabled_entries()

        # Stop events in (last_tick, now]: a scheduled stop fires
        # even for a show started by hand. It does not fire while
        # another entry's window is still active.
        if self._last_tick is not None:
            stops = []
            seen = set()
            dates = {self._last_tick.date() - datetime.timedelta(days=1),
                     self._last_tick.date(), now.date()}
            for entry in entries:
                for d in dates:
                    stop = entry_stop_event(entry, d, lat, lon, tz)
                    if stop and self._last_tick < stop <= now \
                            and (entry["id"], stop) not in seen:
                        seen.add((entry["id"], stop))
                        stops.append((stop, entry))
            if stops and self.active_entry(now) is None:
                running = False
                try:
                    running = bool(self._is_running())
                except Exception:
                    running = False
                if running:
                    try:
                        self._stop_show()
                    except Exception:
                        pass
                    stops.sort(key=lambda s: s[0])
                    actions.append({"action": "stop",
                                    "entry_id": stops[0][1]["id"],
                                    "show_id": stops[0][1].get("show_id"),
                                    "at": now.isoformat()})
                with self._lock:
                    self._started = None

        # Start / catch-up: inside a window, not running, not held.
        entry = self.active_entry(now)
        if entry is not None and not held:
            running = False
            try:
                running = bool(self._is_running())
            except Exception:
                running = False
            if not running:
                window = self._current_window(entry, now)
                key = (entry["id"],
                       window[0].isoformat() if window else "")
                if key not in self._failed_starts:
                    ok = False
                    try:
                        ok = bool(self._start_show(entry["show_id"]))
                    except Exception:
                        ok = False
                    if ok:
                        self._failed_starts.discard(key)
                        with self._lock:
                            self._started = {
                                "entry_id": entry["id"],
                                "window_start": key[1],
                            }
                        actions.append({"action": "start",
                                        "entry_id": entry["id"],
                                        "show_id": entry.get("show_id"),
                                        "at": now.isoformat()})
                    else:
                        self._failed_starts.add(key)
        elif entry is None:
            # Catch-up stop: a scheduler-started show whose window
            # ended while ticks were missed (restart, long gap).
            with self._lock:
                started = self._started
            if started:
                running = False
                try:
                    running = bool(self._is_running())
                except Exception:
                    running = False
                if running:
                    try:
                        self._stop_show()
                    except Exception:
                        pass
                    actions.append({"action": "stop",
                                    "entry_id": started["entry_id"],
                                    "show_id": None,
                                    "at": now.isoformat(),
                                    "reason": "window ended"})
                with self._lock:
                    self._started = None
        # Prune failed-start records older than two days.
        cutoff = (now - datetime.timedelta(days=2)).isoformat()
        self._failed_starts = {(e, w) for (e, w) in self._failed_starts
                               if w >= cutoff}
        self._last_tick = now
        return actions

    # -- background thread ----------------------------------------------
    def start(self):
        """Start the background tick thread (30 s cadence).

        Ticks once immediately so a show due right now starts
        without waiting for the first interval. Returns False when
        already running.
        """
        with self._lock:
            if self._thread and self._thread.is_alive():
                return False
            self._stop_evt.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        try:
            self.tick()
        except Exception:
            pass
        return True

    def stop(self):
        """Stop the background tick thread. Idempotent."""
        self._stop_evt.set()
        t = self._thread
        if t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=5)
        self._thread = None

    def _loop(self):
        while not self._stop_evt.wait(TICK_INTERVAL_SECONDS):
            try:
                self.tick()
            except Exception:
                pass  # never kill the scheduler thread

    # -- status -----------------------------------------------------------
    def status(self, now=None):
        now = self._now(now)
        active = self.active_entry(now)
        entries = self._store.list_entries()
        return {
            "running": bool(self._thread and self._thread.is_alive()),
            "disarmed": bool(self._store.disarmed),
            "manual_hold_until": self._store.manual_hold_until,
            "entries": len(entries),
            "enabled_entries": len([e for e in entries
                                    if e.get("enabled", True)]),
            "active_entry": active["id"] if active else None,
            "next": self.next_run(now),
            "load_errors": list(self._store.load_errors),
        }
